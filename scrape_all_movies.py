from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import html
import json
import os
import random
import re
import threading
import time
from urllib.parse import urljoin, urlparse
import requests
from requests.adapters import HTTPAdapter

TMDB_API_KEY = os.getenv("TMDB_API_KEY", "").strip()
OUTPUT_FILE = "pelem.json"
BACKUP_FILE = "pelem.json.bak"
DEAD_CACHE_FILE = "dead_cache.json"
DEAD_CACHE_TTL_DAYS = 7

SITE_HOME = "https://klikxxi.app/"

# Slug sudah diverifikasi HTTP 200 di klikxxi.app (category/indonesia & country/uk 404).
# Jika suatu bucket tidak mencapai kuota (mis. sudah banyak di seed), sisanya mengalir ke bucket berikutnya.
MAX_NEW_MOVIES_PER_RUN = 100
SOURCE_BUCKETS = [
    {
        "name": "western",
        "quota": 65,
        "max_pages": 6,
        "min_year": 2025,
        "urls": [
            "https://klikxxi.app/category/western/",
            "https://klikxxi.app/country/usa/",
            "https://klikxxi.app/country/united-kingdom/",
            "https://klikxxi.app/category/europa/",
        ],
    },
    {
        "name": "latest",
        "quota": 20,
        "max_pages": 2,
        "min_year": 2025,
        "urls": [
            "https://klikxxi.app/",
        ],
    },
    {
        "name": "cam",
        "quota": 15,
        "max_pages": 3,
        "min_year": 2025,
        "urls": [
            "https://klikxxi.app/quality/cam/",
            "https://klikxxi.app/quality/hdcam/",
            "https://klikxxi.app/quality/hdts/",
        ],
    },
    {
        "name": "general",
        "quota": None,  # habiskan sisa MAX_NEW_MOVIES_PER_RUN
        "max_pages": 5,
        "min_year": 0,
        "urls": [
            "https://klikxxi.app/category/action/",
            "https://klikxxi.app/category/horror/",
            "https://klikxxi.app/category/comedy/",
            "https://klikxxi.app/category/drama/",
            "https://klikxxi.app/category/thriller/",
            "https://klikxxi.app/category/adventure/",
            "https://klikxxi.app/category/crime/",
            "https://klikxxi.app/category/mystery/",
            "https://klikxxi.app/category/fantasy/",
            "https://klikxxi.app/category/science-fiction/",
            "https://klikxxi.app/category/family/",
            "https://klikxxi.app/category/cartoon/",
            "https://klikxxi.app/category/animation/",
            "https://klikxxi.app/category/anime/",
            "https://klikxxi.app/category/romance/",
            "https://klikxxi.app/category/war/",
            "https://klikxxi.app/category/history/",
            "https://klikxxi.app/category/biography/",
            "https://klikxxi.app/category/music/",
            "https://klikxxi.app/category/sport/",
            "https://klikxxi.app/category/documentary/",
            "https://klikxxi.app/category/asia/",
            "https://klikxxi.app/category/korea/",
            "https://klikxxi.app/category/japan/",
            "https://klikxxi.app/category/china/",
            "https://klikxxi.app/category/thailand/",
            "https://klikxxi.app/quality/hd/",
            "https://klikxxi.app/quality/bluray/",
            "https://klikxxi.app/quality/web-dl/",
        ],
    },
]

# Jumlah maksimal film teratas (Barat + Indonesia jika ada dari seed/manual) yang diberi label "Film Terbaru"
TOP_FILM_TERBARU_LIMIT = 60

CAM_URL_MARKERS = (
    "/quality/cam",
    "/quality/hdcam",
    "/quality/camrip",
    "/quality/hdts",
    "/category/cam",
)

START_PAGE = 1
MAX_REPAIR_SEED_PER_RUN = 100
MAX_RETRY_TMDB_PER_RUN = 50
MAX_WORKERS = 6
MAX_EMPTY_PAGES_STOP = 3

# Circuit breaker Voe saat kena blokir 403 DDoS-Guard di runner GitHub Actions
VOE_403_BREAKER_THRESHOLD = 5
VOE_MIN_HTML_BYTES = 5000
LULUVIDO_MIN_HTML_BYTES = 20000

# Ubah ke True kalau hanya mau menyisakan server StreamAsia saja
ONLY_STREAMASIA = False
# False = pelem.json murni klikxxi.app (data lama pusatfilm21 tetap aman di pelem.json.bak)
KEEP_LEGACY_PUSATFILM = False

# Filter blokir film India & Asia Selatan (aman untuk "Indonesia" & "Indiana")
BLOCK_COUNTRIES = {
    "india",
    "in",
    "pakistan",
    "pk",
    "bangladesh",
    "bd",
    "nepal",
    "np",
    "sri lanka",
    "srilanka",
    "lk",
}
BLOCK_COUNTRY_GENRE_RE = re.compile(
    r"\b(india|indian|film\s+india|india\s+series|bollywood|hindi|tamil|telugu|"
    r"malayalam|kannada|punjabi|bhojpuri|marathi|gujarati|bengali|pakistan|"
    r"pakistani|bangladesh|bangladeshi|nepal|nepali|sri\s*lanka|srilanka)\b",
    re.IGNORECASE,
)
BLOCK_TITLE_RE = re.compile(
    r"\b(film\s+india|bollywood|hindi|tamil|telugu|malayalam|kannada|"
    r"punjabi|bhojpuri|marathi|gujarati)\b",
    re.IGNORECASE,
)

INDO_COUNTRIES = {"indonesia", "id"}
WESTERN_COUNTRIES = {
    "usa",
    "us",
    "united states",
    "united states of america",
    "uk",
    "gb",
    "united kingdom",
    "england",
    "scotland",
    "wales",
    "canada",
    "australia",
    "new zealand",
    "france",
    "germany",
    "spain",
    "italy",
    "ireland",
    "sweden",
    "norway",
    "denmark",
    "netherlands",
    "belgium",
    "austria",
    "switzerland",
    "poland",
    "portugal",
    "finland",
    "greece",
    "czech",
    "czechia",
    "czech republic",
    "romania",
    "hungary",
    "iceland",
    "ukraine",
    "europe",
    "europa",
}

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
        " like Gecko) Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept": (
        "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,"
        "image/webp,image/apng,*/*;q=0.8"
    ),
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
    "Referer": SITE_HOME,
}

AD_DOMAINS = (
    "decafeligiblyhad",
    "adsterra",
    "popads",
    "histats",
    "bet365",
    "slot",
    "gacor",
    "doubleclick",
    "analytics",
    "greentrafsa",
    "smartpop",
    "trafsa",
    "clickadu",
    "propellerads",
    "exoclick",
    "cutt.ly",
    "bit.ly",
    "tinyurl.com",
    "ouo.io",
    "shrinkearn",
    "emas188win",
    "floytdimmit",
    "infoxnet.org",
)

# StreamAsia (#1), Hexload (#2), Voe mirror (#3), LuluVideo (#4)
BLOCKED_PLAYER_HOSTS = (
    "luplaylu.com",
    "hgcloud.to",
    "emas188win.online",
    "vikingfile",
    "kotakajaib",
    "superplayer",
    "hydrax",
    "gdriveplayer",
    "gdplayer",
)

PLAYER_RANK_MAP = (
    ("streamasia.live", 0, "StreamAsia"),
    ("hexload.com", 1, "Hexload"),
    ("voe.sx", 2, "Voe"),
    ("allisonargueworker.com", 2, "Voe"),
    ("luluvido.com", 3, "LuluVideo"),
)

NON_MOVIE_PATH_PARTS = (
    "/page/",
    "/tv/",
    "/category/",
    "/genre/",
    "/tag/",
    "/country/",
    "/year/",
    "/director/",
    "/cast/",
    "/actor/",
    "/network/",
    "/quality/",
    "/resolution/",
    "/wp-content/",
    "/wp-admin/",
    "/wp-includes/",
    "/wp-json/",
    "/feed/",
    "/author/",
    "/comments/",
    "/privacy",
    "/dmca",
    "/contact",
    "/about",
    "/disclaimer",
    "/sitemap",
    "/index",
)

IGNORED_GENRES = {
    "film",
    "movie",
    "movies",
    "nonton",
    "streaming",
    "terbaru",
    "uncategorized",
    "featured",
    "box office",
    "lk21",
    "layarkaca21",
    "klikxxi",
    "india",
    "india series",
    "film india",
    "film india jadul",
}

_thread_local = threading.local()
_stats_lock = threading.Lock()
_skip_stats = {
    "no_pid": 0,
    "no_server": 0,
    "dead_hexload": 0,
    "dead_voe": 0,
    "dead_luluvido": 0,
    "blocked_region": 0,
    "too_old_bucket": 0,
    "http_err": 0,
    "exc": 0,
}
_repair_err_reasons = Counter()
_repair_err_samples = []
_repair_removed_samples = []
_dead_cache: dict[str, int] = {}

_voe_breaker_lock = threading.Lock()
_voe_403_streak = 0
_voe_breaker_tripped = False
_voe_breaker_logged = False


def _reset_voe_breaker():
    global _voe_403_streak, _voe_breaker_tripped, _voe_breaker_logged
    with _voe_breaker_lock:
        _voe_403_streak = 0
        _voe_breaker_tripped = False
        _voe_breaker_logged = False


def _is_voe_breaker_tripped() -> bool:
    with _voe_breaker_lock:
        return _voe_breaker_tripped


def _record_voe_outcome(status_code: int | None, url: str) -> bool:
    """Catat hasil Voe. Return True jika breaker baru saja trip."""
    global _voe_403_streak, _voe_breaker_tripped, _voe_breaker_logged
    with _voe_breaker_lock:
        if status_code == 403:
            _voe_403_streak += 1
            if _voe_403_streak >= VOE_403_BREAKER_THRESHOLD and not _voe_breaker_tripped:
                _voe_breaker_tripped = True
                _voe_breaker_logged = True
                print(
                    f"[breaker] Voe 403 berturut-turut ({_voe_403_streak}x) -> "
                    f"skip cek Voe untuk sisa run ini ({url})",
                    flush=True,
                )
                return True
        elif status_code == 200:
            _voe_403_streak = 0
    return False


def _inc_stat(key: str):
    with _stats_lock:
        _skip_stats[key] = _skip_stats.get(key, 0) + 1


def _log_err(reason: str, detail: str = ""):
    with _stats_lock:
        _repair_err_reasons[reason] += 1
        if detail and len(_repair_err_samples) < 10:
            _repair_err_samples.append(f"{reason}: {detail}")


def _log_removed_sample(entry: str):
    with _stats_lock:
        if len(_repair_removed_samples) < 6:
            _repair_removed_samples.append(entry)


def _canonical_movie_key(url: str) -> str:
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    host = parsed.netloc.lower().removeprefix("www.")
    path = re.sub(r"/+", "/", parsed.path).rstrip("/").lower()
    return f"{host}{path}" if host else path


def _load_dead_cache() -> dict[str, int]:
    if not os.path.exists(DEAD_CACHE_FILE):
        return {}
    try:
        with open(DEAD_CACHE_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if not isinstance(raw, dict):
            return {}
        now = int(time.time())
        ttl = DEAD_CACHE_TTL_DAYS * 86400
        return {
            str(k): int(v)
            for k, v in raw.items()
            if k and isinstance(v, (int, float)) and (now - int(v)) < ttl
        }
    except Exception:
        return {}


def _mark_dead_cache(*urls: str):
    now = int(time.time())
    with _stats_lock:
        for u in urls:
            key = _canonical_movie_key(u)
            if key:
                _dead_cache[key] = now


def _country_tokens(country: str) -> set[str]:
    parts = re.split(r"[,/;|]+", str(country or ""))
    return {" ".join(p.strip().lower().split()) for p in parts if p.strip()}


def _year_int(item: dict) -> int:
    m = re.search(r"((?:19|20)\d{2})", str(item.get("year") or ""))
    return int(m.group(1)) if m else 0


def _is_blocked_region(
    country: str = "",
    raw_genres: list[str] | None = None,
    title: str = "",
    slug: str = "",
) -> bool:
    tokens = _country_tokens(country)
    if tokens & BLOCK_COUNTRIES:
        return True
    meta_text = " ".join([str(country or "")] + [str(g) for g in (raw_genres or [])])
    if BLOCK_COUNTRY_GENRE_RE.search(meta_text):
        return True
    title_slug = f"{title or ''} {str(slug or '').replace('-', ' ')}"
    return bool(BLOCK_TITLE_RE.search(title_slug))


def _is_blocked_movie_item(item: dict) -> bool:
    return _is_blocked_region(
        country=str(item.get("country") or ""),
        raw_genres=item.get("genres") or [],
        title=str(item.get("title") or ""),
        slug=urlparse(str(item.get("url") or "")).path,
    )


def _is_indo_movie(item: dict) -> bool:
    if _country_tokens(str(item.get("country") or "")) & INDO_COUNTRIES:
        return True
    genres_low = {str(g or "").strip().lower() for g in (item.get("genres") or [])}
    return "indonesia" in genres_low


def _is_western_movie(item: dict) -> bool:
    if _is_indo_movie(item):
        return False
    if _country_tokens(str(item.get("country") or "")) & WESTERN_COUNTRIES:
        return True
    genres_low = {str(g or "").strip().lower() for g in (item.get("genres") or [])}
    return bool(genres_low & {"western", "europe", "europa"})


def _interleave_western_indo(western: list[dict], indo: list[dict]) -> list[dict]:
    """Selang-seling 2 Film Barat Terbaru : 1 Film Indonesia (jika ada)."""
    if not indo:
        return list(western)
    merged = []
    wi = ii = 0
    while wi < len(western) or ii < len(indo):
        for _ in range(2):
            if wi < len(western):
                merged.append(western[wi])
                wi += 1
        if ii < len(indo):
            merged.append(indo[ii])
            ii += 1
    return merged


def get_http_session() -> requests.Session:
    sess = getattr(_thread_local, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=12, pool_maxsize=12, max_retries=0)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        sess.headers.update(HEADERS)
        _thread_local.session = sess
    return sess


def _read_limited(
    sess: requests.Session,
    url: str,
    headers: dict,
    max_bytes: int = 262_144,
    timeout: tuple[int, int] = (6, 10),
) -> tuple[int, str, str]:
    with sess.get(
        url,
        headers=headers,
        timeout=timeout,
        allow_redirects=True,
        stream=True,
    ) as res:
        if res.status_code != 200:
            return res.status_code, res.url or url, ""
        chunks = []
        total = 0
        for chunk in res.iter_content(chunk_size=16384):
            if not chunk:
                continue
            chunks.append(chunk)
            total += len(chunk)
            if total >= max_bytes:
                break
        return (
            res.status_code,
            res.url or url,
            b"".join(chunks).decode("utf-8", errors="ignore"),
        )


def _is_valid_tmdb_key() -> bool:
    return bool(
        TMDB_API_KEY
        and TMDB_API_KEY != "MASUKKAN_API_KEY_TMDB_KAMU_DISINI"
        and len(TMDB_API_KEY) >= 16
    )


def _is_klikxxi_url(url: str) -> bool:
    raw = str(url or "").strip().lower()
    if not raw.startswith("http"):
        return False
    host = urlparse(raw).netloc.lower()
    return "klikxxi" in host


def _host_matches(host: str, domain: str) -> bool:
    h = host.lower().strip(".")
    d = domain.lower().strip(".")
    return h == d or h.endswith("." + d) or (d in h if "." not in d else False)


def _is_ad_url(url: str) -> bool:
    low = str(url or "").strip().lower()
    if not low.startswith("http"):
        return True
    return any(ad in low for ad in AD_DOMAINS)


def _normalize_player_url(raw_url: str) -> str:
    clean = html.unescape(str(raw_url or "")).replace("\\/", "/").strip()
    clean = clean.rstrip("\\\"',;]}")
    if clean.startswith("//"):
        clean = "https:" + clean
    return clean


def _default_referer_for_player(rank: int, url: str = "") -> str:
    if rank == 2 or "voe.sx" in url.lower() or "allisonargueworker.com" in url.lower():
        return "https://voe.sx/"
    return SITE_HOME


def _get_player_meta(url: str, name_hint: str = "") -> tuple[int, str] | None:
    clean = _normalize_player_url(url)
    if not clean.startswith("http") or _is_ad_url(clean):
        return None
    parsed = urlparse(clean)
    host = parsed.netloc.lower()
    path = (parsed.path or "").strip("/")
    if not path:
        return None
    if any(_host_matches(host, b) for b in BLOCKED_PLAYER_HOSTS):
        return None
    if ONLY_STREAMASIA:
        if _host_matches(host, "streamasia.live"):
            return 0, "StreamAsia"
        return None
    for domain, rank, label in PLAYER_RANK_MAP:
        if _host_matches(host, domain):
            return rank, label
    hint_low = str(name_hint or "").strip().lower()
    if hint_low == "voe":
        return 2, "Voe"
    if hint_low == "luluvido":
        return 3, "LuluVideo"
    return None


def _is_allowed_player_url(url: str, name_hint: str = "") -> bool:
    return _get_player_meta(url, name_hint) is not None


def _is_streamasia_url(url: str) -> bool:
    low = str(url or "").strip().lower()
    if not low.startswith("http"):
        return False
    return _host_matches(urlparse(low).netloc, "streamasia.live")


def _sort_servers_by_priority(servers: list[dict]) -> list[dict]:
    filtered = []
    seen_urls = set()
    for s in servers or []:
        u = _normalize_player_url(s.get("url", ""))
        if not u or u in seen_urls:
            continue
        raw_name = str(s.get("name") or "").strip()
        raw_ref = str(s.get("referer") or "").strip()
        meta = _get_player_meta(u, raw_name)
        if meta is None:
            if KEEP_LEGACY_PUSATFILM and ("streamta.pe" in u.lower() or "streamtape" in u.lower()):
                seen_urls.add(u)
                filtered.append(
                    (20, {"name": raw_name or "Streamtape", "url": u, "referer": raw_ref or SITE_HOME})
                )
            continue
        rank, default_label = meta
        seen_urls.add(u)
        if rank == 0:
            name = "StreamAsia"
        elif rank == 1:
            name = "Hexload"
        elif rank == 2:
            name = "Voe"
        elif rank == 3:
            name = "LuluVideo"
        else:
            name = raw_name or default_label
        referer = raw_ref if raw_ref.startswith("http") else _default_referer_for_player(rank, u)
        filtered.append((rank, {"name": name, "url": u, "referer": referer}))

    filtered.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in filtered]


def _pick_primary_embed_url(servers: list[dict], fallback_embed: str = "") -> str:
    safe_servers = _sort_servers_by_priority(servers)
    if safe_servers:
        return safe_servers[0]["url"]
    fb = _normalize_player_url(fallback_embed)
    if _is_allowed_player_url(fb):
        return fb
    return ""


def _is_item_playable(item: dict) -> bool:
    if _sort_servers_by_priority(item.get("servers") or []):
        return True
    return _is_allowed_player_url(item.get("embed_url", ""))


def _server_priority_rank(item: dict) -> int:
    servers = _sort_servers_by_priority(item.get("servers") or [])
    if any(_is_streamasia_url(s.get("url", "")) for s in servers):
        return 0
    if any(s.get("name") == "Hexload" for s in servers):
        return 1
    if any(s.get("name") == "Voe" for s in servers):
        return 2
    if any(s.get("name") == "LuluVideo" for s in servers):
        return 3
    if servers:
        return 4
    return 9


def _check_hexload_alive(url: str) -> bool | None:
    """Return True jika hidup, False jika pasti mati/deleted, None jika error jaringan."""
    sess = get_http_session()
    try:
        status, _, txt = _read_limited(
            sess,
            url,
            headers={"Referer": SITE_HOME},
            max_bytes=65_536,
            timeout=(6, 10),
        )
        if status in (404, 410):
            return False
        if status != 200:
            _log_err(f"hex_http_{status}", url)
            return None
        txt = (txt or "").strip()
        low = txt.lower()
        if len(txt) < 80:
            return False
        if len(txt) < 200 and any(k in low for k in ("deleted", "not found", "removed", "error")):
            return False
        if len(txt) < 20000 and any(
            k in low
            for k in (
                "file was deleted",
                "video was deleted",
                "file has been deleted",
                "no such file",
            )
        ):
            return False
        return True
    except Exception as e:
        _log_err(f"hex_{type(e).__name__}", f"{url} -> {str(e)[:120]}")
        return None


def _check_luluvido_alive(url: str) -> bool | None:
    """Validasi LuluVideo: buang halaman kosong/stub (mis. len=945) & 404."""
    sess = get_http_session()
    try:
        status, _, txt = _read_limited(
            sess,
            url,
            headers={"Referer": SITE_HOME},
            max_bytes=131_072,
            timeout=(6, 10),
        )
        if status in (404, 410):
            return False
        if status != 200:
            _log_err(f"lulu_http_{status}", url)
            return None
        low = (txt or "").lower()
        if len(txt or "") < LULUVIDO_MIN_HTML_BYTES:
            return False
        if any(
            k in low
            for k in (
                "file was deleted",
                "video was deleted",
                "404 - not found",
                "just a moment",
                "ddos-guard",
            )
        ):
            return False
        return any(k in low for k in ("jwplayer", "plyr", ".mp4", ".m3u8", "<video", "hls"))
    except Exception as e:
        _log_err(f"lulu_{type(e).__name__}", f"{url} -> {str(e)[:120]}")
        return None


def _resolve_voe_mirror(raw_url: str) -> str | None:
    """Resolve redirect JS voe.sx ke URL mirror. Return URL hidup, '' jika pasti mati, None jika error/breaker."""
    if _is_voe_breaker_tripped():
        _log_err("voe_breaker_skip", raw_url)
        return None

    sess = get_http_session()

    def _validate_mirror_html(text: str) -> bool:
        if len(text) < VOE_MIN_HTML_BYTES:
            return False
        low = text.lower()
        title_m = re.search(r"<title[^>]*>(.*?)</title>", text, flags=re.IGNORECASE | re.DOTALL)
        title_low = title_m.group(1).lower() if title_m else ""
        if any(
            k in title_low
            for k in (
                "404",
                "not found",
                "deleted",
                "just a moment",
                "attention required",
                "redirecting",
            )
        ):
            return False
        if any(
            k in low
            for k in (
                "file was deleted",
                "video was deleted",
                "this video has been deleted",
                "this video does not exist",
                "cf-chl",
            )
        ):
            return False
        return any(k in low for k in ("jwplayer", "plyr", ".m3u8", ".mp4", "<video", "hls"))

    try:
        status, fin_url, body = _read_limited(
            sess,
            raw_url,
            headers={"Referer": SITE_HOME},
            max_bytes=262_144,
            timeout=(6, 10),
        )
        if status in (404, 410):
            _record_voe_outcome(200, raw_url)
            return ""
        if status != 200:
            _log_err(f"voe_http_{status}", raw_url)
            _record_voe_outcome(status, raw_url)
            return None

        _record_voe_outcome(200, raw_url)
        redirects = re.findall(
            r"(?:window\.)?location\.(?:href\s*=\s*|(?:replace|assign)\s*\(\s*)['\"](https?://[^'\"]+)['\"]",
            body,
            flags=re.IGNORECASE,
        )
        if redirects:
            mirror_url = _normalize_player_url(redirects[0])
            if not mirror_url or _is_ad_url(mirror_url):
                return ""
            mstatus, mfinal, mbody = _read_limited(
                sess,
                mirror_url,
                headers={"Referer": "https://voe.sx/"},
                max_bytes=327_680,
                timeout=(6, 10),
            )
            if mstatus in (404, 410):
                _record_voe_outcome(200, mirror_url)
                return ""
            if mstatus != 200:
                _log_err(f"voe_mir_http_{mstatus}", mirror_url)
                _record_voe_outcome(mstatus, mirror_url)
                return None
            _record_voe_outcome(200, mirror_url)
            final_mirror = _normalize_player_url(mfinal or mirror_url)
            if _is_ad_url(final_mirror):
                return ""
            return final_mirror if _validate_mirror_html(mbody) else ""

        if _validate_mirror_html(body):
            return _normalize_player_url(fin_url or raw_url)
        return ""
    except Exception as e:
        _log_err(f"voe_{type(e).__name__}", f"{raw_url} -> {str(e)[:120]}")
        return None


def _strip_tags(text: str) -> str:
    cleaned = re.sub(r"<[^>]+>", " ", str(text or ""))
    return " ".join(html.unescape(cleaned).split()).strip()


def _is_removed_genre(name: str) -> bool:
    low = " ".join(str(name or "").strip().lower().split())
    return not low or low in IGNORED_GENRES


def _clean_genres(genres: list[str], fallback: str = "Movie") -> list[str]:
    cleaned: list[str] = []
    for g in genres or []:
        gs = _strip_tags(g)
        if not _is_removed_genre(gs) and gs not in cleaned:
            cleaned.append(gs)
    if not cleaned and fallback:
        cleaned.append(fallback)
    return cleaned


def _detect_cam_quality(post_block: str, raw_title: str) -> bool:
    if re.search(
        r"/quality/(?:cam|hdcam|camrip|hdts|cam-rip|hd-cam)(?:/|[\"'])",
        post_block,
        flags=re.IGNORECASE,
    ):
        return True
    if re.search(
        r'class=["\'][^"\']*quality[^"\']*["\'][^>]*>\s*(?:<a[^>]*>)?\s*'
        r"(?:hd[\s\-]?cam|cam[\s\-]?rip|cam|hd[\s\-]?ts)\s*(?:</a>)?\s*<",
        post_block,
        flags=re.IGNORECASE,
    ):
        return True
    if re.search(
        r"\b(?:hd[\s\-]?cam|cam[\s\-]?rip|hd[\s\-]?ts|ts[\s\-]?rip)\b",
        raw_title or "",
        flags=re.IGNORECASE,
    ):
        return True
    return False


def _deduplicate_movies(movies_data: list[dict]) -> list[dict]:
    dedup_map = {}
    for item in movies_data:
        url = item.get("url", "")
        key = _canonical_movie_key(url)
        if not key:
            continue

        if key not in dedup_map:
            dedup_map[key] = item
            continue

        existing = dedup_map[key]
        existing_rank = _server_priority_rank(existing)
        new_rank = _server_priority_rank(item)

        has_cam = "CAM" in (existing.get("genres") or []) or "CAM" in (
            item.get("genres") or []
        )

        chosen = existing
        if new_rank < existing_rank:
            chosen = item
        elif (
            new_rank == existing_rank
            and _is_item_playable(item)
            and not _is_item_playable(existing)
        ):
            chosen = item
        elif (
            new_rank == existing_rank
            and existing.get("rating") in ("", "0.0", "1.5", None)
            and item.get("rating") not in ("", "0.0", "1.5", None)
        ):
            chosen = item
        elif (
            new_rank == existing_rank
            and not existing.get("poster")
            and item.get("poster")
        ):
            chosen = item

        fallback = "Series" if chosen.get("type") == "series" else "Movie"
        genres = _clean_genres(chosen.get("genres") or [], fallback=fallback)
        if has_cam and "CAM" not in genres:
            genres.insert(0, "CAM")
        chosen["genres"] = genres

        dedup_map[key] = chosen

    return list(dedup_map.values())


def _extract_json_ld_objects(html_text: str) -> list[dict]:
    objs = []
    scripts = re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    for raw in scripts:
        raw_clean = raw.strip()
        if not raw_clean:
            continue
        try:
            data = json.loads(raw_clean)
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        for node in stack:
            if isinstance(node, dict):
                if isinstance(node.get("@graph"), list):
                    for sub in node["@graph"]:
                        if isinstance(sub, dict):
                            objs.append(sub)
                else:
                    objs.append(node)
    return objs


def _extract_post_block(html_text: str) -> str:
    start_m = re.search(
        r'<main\b|id=["\']main["\']|class=["\'][^"\']*\bgmr-movie-data\b',
        html_text,
        flags=re.IGNORECASE,
    )
    sub = html_text[start_m.start():] if start_m else html_text

    end_markers = []
    for pat in (
        r'id=["\']secondary["\']',
        r"<aside\b",
        r'class=["\'][^"\']*\b(?:gmr-related|related-posts|comments-area)\b',
        r"<footer\b",
    ):
        em = re.search(pat, sub[200:], flags=re.IGNORECASE)
        if em:
            end_markers.append(em.start() + 200)
    if end_markers:
        sub = sub[:min(end_markers)]
    return sub


def _extract_countries(post_block: str, ld_objs: list[dict]) -> tuple[str, str]:
    """Return (display_country max 2 negara, all_countries_str untuk filter blokir)."""
    c_links = re.findall(
        r'href=["\'](?:https?://[^"\']+)?/country/([a-zA-Z0-9-]+)/?["\'][^>]*>([^<]+)</a>',
        post_block,
        flags=re.IGNORECASE,
    )
    display_labels = list(dict.fromkeys(_strip_tags(lbl) for _, lbl in c_links if _strip_tags(lbl)))
    check_parts = list(display_labels) + [slug.replace("-", " ") for slug, _ in c_links]

    for obj in ld_objs:
        origin = obj.get("countryOfOrigin")
        if isinstance(origin, dict) and origin.get("name"):
            name = _strip_tags(origin["name"])
            if name:
                check_parts.append(name)
                if name not in display_labels:
                    display_labels.append(name)
        elif isinstance(origin, list):
            for entry in origin:
                name = (
                    _strip_tags(entry["name"])
                    if isinstance(entry, dict) and entry.get("name")
                    else _strip_tags(entry)
                )
                if name:
                    check_parts.append(name)
                    if name not in display_labels:
                        display_labels.append(name)
        elif isinstance(origin, str) and origin.strip():
            name = _strip_tags(origin)
            check_parts.append(name)
            if name not in display_labels:
                display_labels.append(name)

    display_country = ", ".join(display_labels[:2])
    all_countries_str = ", ".join(dict.fromkeys(check_parts))
    return display_country, all_countries_str


def _extract_raw_genres(post_block: str, ld_objs: list[dict]) -> list[str]:
    """Ambil genre mentah sebelum dibersihkan (dipakai juga untuk deteksi film India)."""
    raw_genres: list[str] = []
    for obj in ld_objs:
        g_val = obj.get("genre")
        if isinstance(g_val, list):
            for g in g_val:
                gs = _strip_tags(g)
                if gs and gs not in raw_genres:
                    raw_genres.append(gs)
        elif isinstance(g_val, str) and g_val.strip():
            gs = _strip_tags(g_val)
            if gs and gs not in raw_genres:
                raw_genres.append(gs)

    for gs in re.findall(
        r'href=["\'](?:https?://[^"\']+)?/(?:genre|category)/([a-zA-Z0-9-]+)/?["\']',
        post_block,
        flags=re.IGNORECASE,
    ):
        label = gs.replace("-", " ").title()
        if label and label not in raw_genres:
            raw_genres.append(label)

    return raw_genres


def _extract_duration_from_iso(iso_val: str) -> str:
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", str(iso_val or "").strip(), re.I)
    if not m:
        return ""
    h = int(m.group(1) or 0)
    mins = int(m.group(2) or 0)
    if h and mins:
        return f"{h}j {mins}m"
    if h:
        return f"{h}j"
    if mins:
        return f"{mins}m"
    return ""


def _extract_site_rating(html_text: str, post_block: str, ld_objs: list[dict]) -> str:
    candidates = []
    for obj in ld_objs:
        agg = obj.get("aggregateRating")
        if isinstance(agg, dict) and agg.get("ratingValue") is not None:
            candidates.append(str(agg.get("ratingValue")))

    for pat in (
        r'itemprop=["\']ratingValue["\'][^>]*content=["\'](\d+(?:\.\d+)?)["\']',
        r"gmr-rating-item[^>]*>.*?(\d+\.\d+)",
        r"(?:imdb|IMDb)[^\d]{0,15}(\d+(?:\.\d+)?)",
    ):
        for m in re.findall(pat, post_block, flags=re.IGNORECASE | re.DOTALL):
            candidates.append(m)

    for c in candidates:
        try:
            val = float(str(c).replace(",", "."))
            if 0.0 < val <= 10.0 and round(val, 1) != 1.5:
                return f"{val:.1f}"
        except Exception:
            continue
    return "0.0"


def _normalize_compare_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").lower()).strip()


def _clean_title_and_year(
    raw_title: str, movie_url: str, html_text: str, ld_objs: list[dict]
) -> tuple[str, str]:
    title = html.unescape(str(raw_title or "")).strip()

    title = re.sub(
        r"\s*[|\-–—]\s*(?:KlikXXi|LK21|LayarKaca21|PusatFilm21).*$",
        "",
        title,
        flags=re.IGNORECASE,
    )
    title = re.sub(
        r"(?i)^(?:nonton\s*film|nonton\s*series|nonton|streaming|download)\s+",
        "",
        title,
    ).strip()
    title = re.sub(
        r"(?i)\s+(?:sub(?:title)?\s*indo(?:nesia)?|full\s*movie|bluray|web-?dl|hdrip|hdcam|camrip|hdts|1080p|720p|480p|4k).*$",
        "",
        title,
    ).strip()

    year = ""
    ym = re.search(r"\(((?:19|20)\d{2})\)", title)
    if ym:
        year = ym.group(1)
    if not year:
        ym = re.search(r"(?<!\d)((?:19|20)\d{2})(?!\d)\s*$", title)
        if ym:
            year = ym.group(1)
    if not year:
        slug_m = re.search(r"-((?:19|20)\d{2})(?:-\d{1,2})?/?$", urlparse(movie_url).path)
        if slug_m:
            year = slug_m.group(1)
    if not year:
        for obj in ld_objs:
            dp = str(obj.get("datePublished") or obj.get("releaseDate") or "")
            dm = re.search(r"((?:19|20)\d{2})", dp)
            if dm:
                year = dm.group(1)
                break
    if not year:
        ym_tag = re.search(r"/year/((?:19|20)\d{2})/?", html_text, re.I)
        if ym_tag:
            year = ym_tag.group(1)

    title = re.sub(r"\(\s*(?:19|20)\d{2}\s*\)", "", title).strip()
    if year:
        title = re.sub(rf"(?<!\d){re.escape(year)}(?!\d)\s*$", "", title).strip()
    title = re.sub(r"\s*[\(\[]\s*[\)\]]\s*$", "", title).strip()
    title = re.sub(r"[\s\-–—|:]+$", "", title).strip()
    title = re.sub(r"\s{2,}", " ", title).strip()

    if not title:
        slug_part = urlparse(movie_url).path.rstrip("/").split("/")[-1]
        slug_part = re.sub(r"-(?:19|20)\d{2}(?:-\d{1,2})?$", "", slug_part)
        title = slug_part.replace("-", " ").title() or "Unknown Title"

    return title, year


def _tmdb_get_json(sess: requests.Session, url: str) -> dict | None:
    for attempt in range(2):
        try:
            res = sess.get(url, timeout=(5, 8))
            if res.status_code == 429:
                ra = res.headers.get("Retry-After", "")
                wait_s = 1.5
                try:
                    wait_s = min(max(float(ra), 0.5), 3.0)
                except Exception:
                    pass
                time.sleep(wait_s)
                continue
            if res.status_code == 200:
                return res.json()
            return None
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
    return None


def _pick_best_tmdb_item(
    results: list[dict],
    target_title: str,
    target_year: str,
    is_tv: bool,
    require_year_match: bool = False,
) -> dict | None:
    if not results:
        return None
    norm_target = _normalize_compare_text(target_title)
    target_y = int(target_year) if target_year and target_year.isdigit() else 0

    best_item = None
    best_score = -1

    for idx, item in enumerate(results[:8]):
        cand_titles = [
            item.get("title") if not is_tv else item.get("name"),
            item.get("original_title") if not is_tv else item.get("original_name"),
        ]
        cand_norms = [_normalize_compare_text(t) for t in cand_titles if t]
        date_str = str(
            (item.get("release_date") if not is_tv else item.get("first_air_date")) or ""
        )
        cand_y = int(date_str[:4]) if len(date_str) >= 4 and date_str[:4].isdigit() else 0

        if require_year_match and target_y and (not cand_y or abs(cand_y - target_y) > 1):
            continue

        score = max(0, 8 - idx)
        if norm_target and norm_target in cand_norms:
            score += 40
        elif norm_target and any(norm_target in cn or cn in norm_target for cn in cand_norms if cn):
            score += 18

        if target_y and cand_y:
            diff = abs(cand_y - target_y)
            if diff == 0:
                score += 50
            elif diff == 1:
                score += 25
            else:
                score -= 20

        vote_avg = item.get("vote_average")
        try:
            if vote_avg is not None and float(vote_avg) > 0:
                score += 5
        except Exception:
            pass
        if item.get("poster_path"):
            score += 3
        if item.get("backdrop_path"):
            score += 2

        if score > best_score:
            best_score = score
            best_item = item

    return best_item


def fetch_tmdb_details(
    title: str, year: str = "", is_tv: bool = False
) -> tuple[str, str, str, str, bool]:
    if not _is_valid_tmdb_key():
        return "", "", "", "", False

    clean_title = re.sub(r"(?i)\s*(?:Season|Episode)\s*\d+.*$", "", str(title or "")).strip()
    if not clean_title:
        return "", "", "", "", False

    raw_queries = [(clean_title, False)]
    spaced_variant = re.sub(r"\s*[–—\-]\s*", " ", clean_title).strip()
    if spaced_variant and spaced_variant != clean_title:
        raw_queries.append((spaced_variant, False))
    colon_variant = re.sub(r"\s*[–—]\s*", ": ", clean_title).strip()
    if colon_variant and colon_variant != clean_title:
        raw_queries.append((colon_variant, False))
    for sep in (" – ", " — ", " - ", ": "):
        if sep in clean_title:
            prefix = clean_title.split(sep, 1)[0].strip()
            if len(prefix) >= 3:
                raw_queries.append((prefix, True))
                break

    seen_q = set()
    queries = []
    for q, strict_y in raw_queries:
        ql = q.lower()
        if ql not in seen_q:
            seen_q.add(ql)
            queries.append((q, strict_y))

    sess = get_http_session()

    def search_one(s_type: str, q_text: str, use_year: bool, strict_y: bool):
        params = (
            f"https://api.themoviedb.org/3/search/{s_type}"
            f"?api_key={TMDB_API_KEY}&query={requests.utils.quote(q_text)}"
        )
        if use_year and year:
            yp = "first_air_date_year" if s_type == "tv" else "primary_release_year"
            params += f"&{yp}={year}"
        data = _tmdb_get_json(sess, params)
        if not data:
            return None
        return _pick_best_tmdb_item(
            data.get("results") or [],
            q_text,
            year,
            is_tv=(s_type == "tv"),
            require_year_match=(strict_y or (not use_year and bool(year) and strict_y)),
        )

    primary_type = "tv" if is_tv else "movie"
    alt_type = "movie" if is_tv else "tv"

    matched = None
    for q_text, strict_y in queries:
        if year:
            matched = search_one(primary_type, q_text, True, strict_y)
            if matched:
                break
        matched = search_one(primary_type, q_text, False, strict_y)
        if matched:
            break

    if not matched and year:
        for q_text, _ in queries[:2]:
            matched = search_one(alt_type, q_text, True, True)
            if matched:
                break

    if not matched:
        return "", "", "", "", False

    poster_path = matched.get("poster_path")
    poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else ""
    backdrop_path = matched.get("backdrop_path")
    backdrop_url = f"https://image.tmdb.org/t/p/w780{backdrop_path}" if backdrop_path else ""
    overview = str(matched.get("overview") or "").strip()

    vote_avg = matched.get("vote_average")
    rating_str = ""
    try:
        if vote_avg is not None and float(vote_avg) > 0:
            rating_str = f"{float(vote_avg):.1f}"
    except Exception:
        pass

    return poster_url, backdrop_url, rating_str, overview, True


def _extract_servers_klikxxi(
    html_text: str,
    movie_url: str,
    site_origin: str,
    trace: list[str] | None = None,
) -> tuple[list[dict], bool, bool]:
    pid_m = re.search(
        r'id=["\']muvipro_player_content_id["\'][^>]*data-id=["\'](\d+)["\']',
        html_text,
        flags=re.IGNORECASE,
    )
    if not pid_m:
        pid_m = re.search(
            r'data-id=["\'](\d+)["\'][^>]*id=["\']muvipro_player_content_id["\']',
            html_text,
            flags=re.IGNORECASE,
        )
    if not pid_m:
        pid_m = re.search(r"\bpostid-(\d+)\b", html_text, flags=re.IGNORECASE)
    if not pid_m:
        return [], False, False

    post_id = pid_m.group(1)

    tab_block_m = re.search(
        r'<ul[^>]*id=["\']gmr-tab["\'][^>]*>(.*?)</ul>',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    tab_html = tab_block_m.group(1) if tab_block_m else html_text
    raw_tabs = re.findall(r'href=["\']#(p\d+)["\']', tab_html, flags=re.IGNORECASE)
    tabs = list(dict.fromkeys(t.lower() for t in raw_tabs))
    if not tabs:
        tabs = ["p1", "p2", "p3", "p4", "p5"]

    ajax_url = urljoin(site_origin + "/", "wp-admin/admin-ajax.php")
    ajax_headers = {
        "Referer": movie_url,
        "Origin": site_origin,
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
        "Accept": "text/html, */*; q=0.01",
    }

    sess = get_http_session()
    servers = []
    seen_raw = set()
    seen_urls = set()
    found_ranks = set()
    had_net_err = False

    for tab in tabs[:8]:
        try:
            res = sess.post(
                ajax_url,
                data={
                    "action": "muvipro_player_content",
                    "tab": tab,
                    "post_id": post_id,
                },
                headers=ajax_headers,
                timeout=(6, 10),
            )
            if res.status_code == 200 and res.text:
                res.encoding = "utf-8"
                iframes = re.findall(
                    r'<iframe[^>]+(?:src|data-src|data-lazy-src)=["\']([^"\']+)["\']',
                    res.text,
                    flags=re.IGNORECASE,
                )
                for raw_src in iframes:
                    clean_url = _normalize_player_url(raw_src)
                    if not clean_url or clean_url in seen_raw:
                        continue
                    seen_raw.add(clean_url)
                    meta = _get_player_meta(clean_url)
                    if meta is None:
                        if trace is not None:
                            trace.append(f"{tab}:{urlparse(clean_url).netloc}")
                        continue
                    rank, label = meta
                    final_url = clean_url

                    if rank == 1:  # Hexload: wajib cek hidup (buang File was deleted)
                        alive = _check_hexload_alive(clean_url)
                        if alive is False:
                            _inc_stat("dead_hexload")
                            if trace is not None:
                                trace.append(f"{tab}:hex(DEAD)")
                            continue
                        if alive is None:
                            had_net_err = True
                            if trace is not None:
                                trace.append(f"{tab}:hex(ERR)")
                            continue
                    elif rank == 2:  # Voe: resolve redirect ke mirror hidup (dengan breaker 403)
                        resolved = _resolve_voe_mirror(clean_url)
                        if resolved == "":
                            _inc_stat("dead_voe")
                            if trace is not None:
                                trace.append(f"{tab}:voe(DEAD)")
                            continue
                        if resolved is None:
                            had_net_err = True
                            if trace is not None:
                                trace.append(f"{tab}:voe(SKIP/ERR)")
                            continue
                        final_url = resolved
                    elif rank == 3:  # LuluVideo: wajib lolos validasi ukuran & player
                        alive = _check_luluvido_alive(clean_url)
                        if alive is False:
                            _inc_stat("dead_luluvido")
                            if trace is not None:
                                trace.append(f"{tab}:lulu(DEAD)")
                            continue
                        if alive is None:
                            had_net_err = True
                            if trace is not None:
                                trace.append(f"{tab}:lulu(ERR)")
                            continue

                    if final_url in seen_urls:
                        continue
                    found_ranks.add(rank)
                    seen_urls.add(final_url)
                    servers.append(
                        {
                            "name": label,
                            "url": final_url,
                            "referer": _default_referer_for_player(rank, final_url),
                        }
                    )
                    if trace is not None:
                        trace.append(f"{tab}:{label}(OK)")
            elif res.status_code != 200:
                _log_err(f"ajax_http_{res.status_code}", f"{movie_url} [{tab}]")
                had_net_err = True
        except Exception as e:
            _log_err(f"ajax_{type(e).__name__}", f"{movie_url} [{tab}] -> {str(e)[:120]}")
            had_net_err = True

        # Early stop: cukup StreamAsia + minimal 1 cadangan hidup (Hexload, Voe, atau LuluVideo)
        if (ONLY_STREAMASIA and 0 in found_ranks) or (
            not ONLY_STREAMASIA
            and 0 in found_ranks
            and (1 in found_ranks or 2 in found_ranks or 3 in found_ranks)
        ):
            break
        time.sleep(0.05)

    return _sort_servers_by_priority(servers), True, had_net_err


def _extract_poster(html_text: str, post_block: str, site_origin: str) -> str:
    candidates = []
    og_m = re.search(
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
        html_text,
        flags=re.IGNORECASE,
    )
    if og_m:
        candidates.append(og_m.group(1))

    for img_pat in (
        r'<img[^>]+class=["\'][^"\']*wp-post-image[^"\']*["\'][^>]+(?:data-src|data-lazy-src|src)=["\']([^"\']+)["\']',
        r'<img[^>]+(?:data-src|data-lazy-src|src)=["\']([^"\']+)["\'][^>]+class=["\'][^"\']*wp-post-image[^"\']*["\']',
    ):
        for m in re.findall(img_pat, post_block, flags=re.IGNORECASE):
            candidates.append(m)

    for c in candidates:
        u = _normalize_player_url(c)
        if u.startswith("/"):
            u = urljoin(site_origin + "/", u.lstrip("/"))
        low = u.lower()
        if (
            u.startswith("http")
            and "logo" not in low
            and "favicon" not in low
            and not low.endswith(".svg")
            and "data:image" not in low
        ):
            return u
    return ""


def process_single_movie(
    movie_url: str,
    min_year: int = 0,
    allow_blocked: bool = False,
) -> dict | None:
    if not movie_url or not str(movie_url).startswith("http"):
        return None
    sess = get_http_session()
    try:
        parsed_init = urlparse(movie_url)
        ref_init = f"{parsed_init.scheme}://{parsed_init.netloc}/"

        res = sess.get(
            movie_url,
            headers={"Referer": ref_init},
            timeout=(6, 12),
            allow_redirects=True,
        )
        if res.status_code in (404, 410):
            _inc_stat("http_err")
            _mark_dead_cache(movie_url, res.url or "")
            return None
        if res.status_code != 200:
            _inc_stat("http_err")
            return None

        res.encoding = "utf-8"
        final_movie_url = res.url or movie_url
        parsed_final = urlparse(final_movie_url)
        site_origin = f"{parsed_final.scheme}://{parsed_final.netloc}"

        if "klikxxi" not in parsed_final.netloc.lower() or "/tv/" in parsed_final.path.lower():
            _inc_stat("no_pid")
            return None

        html_text = res.text
        post_block = _extract_post_block(html_text)
        ld_objs = _extract_json_ld_objects(html_text)

        # Ekstrak judul, tahun, negara & genre mentah DULU sebelum cek server/TMDB
        h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", post_block, flags=re.IGNORECASE | re.DOTALL)
        if not h1_m:
            h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", html_text, flags=re.IGNORECASE | re.DOTALL)
        raw_title = _strip_tags(h1_m.group(1)) if h1_m else ""

        if not raw_title:
            og_t = re.search(
                r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
                html_text,
                flags=re.IGNORECASE,
            )
            if og_t and "streaming film terbaru" not in og_t.group(1).lower():
                raw_title = _strip_tags(og_t.group(1))

        title, year = _clean_title_and_year(raw_title, final_movie_url, html_text, ld_objs)
        country, all_countries_str = _extract_countries(post_block, ld_objs)
        raw_genres = _extract_raw_genres(post_block, ld_objs)

        if not allow_blocked and _is_blocked_region(
            country=all_countries_str,
            raw_genres=raw_genres,
            title=raw_title,
            slug=parsed_final.path,
        ):
            _inc_stat("blocked_region")
            _mark_dead_cache(movie_url, final_movie_url)
            print(f"[skip] Blokir region ({country or '-'}): {title} ({year or '-'})", flush=True)
            return None

        # Tidak masuk dead_cache agar tetap bisa diambil bucket lain jika min_year=0
        if min_year > 0 and year.isdigit() and int(year) < min_year:
            _inc_stat("too_old_bucket")
            return None

        servers, has_pid, had_net_err = _extract_servers_klikxxi(
            html_text, final_movie_url, site_origin
        )
        if not has_pid:
            _inc_stat("no_pid")
            return None

        embed_url = _pick_primary_embed_url(servers)
        if not servers and not embed_url:
            _inc_stat("no_server")
            if not had_net_err:
                _mark_dead_cache(movie_url, final_movie_url)
            return None

        is_tv_ld = any(str(o.get("@type", "")).lower() in ("tvseries", "tvepisode") for o in ld_objs)
        content_type = (
            "series"
            if (
                is_tv_ld
                or any(p in final_movie_url.lower() for p in ("/tv/", "/series/", "/episode/"))
                or re.search(r"(?i)\b(?:season|episode)\s*\d+\b", title)
            )
            else "movie"
        )

        original_poster = _extract_poster(html_text, post_block, site_origin)

        tmdb_poster, tmdb_backdrop, tmdb_rating, tmdb_overview, tmdb_ok = fetch_tmdb_details(
            title, year, content_type == "series"
        )
        final_poster = tmdb_poster if tmdb_poster else original_poster
        final_backdrop = tmdb_backdrop if tmdb_backdrop else final_poster

        site_rating = _extract_site_rating(html_text, post_block, ld_objs)
        if tmdb_rating:
            rating = tmdb_rating
            rating_src = "TMDB"
        elif site_rating != "0.0":
            rating = site_rating
            rating_src = "Web"
        else:
            rating = "0.0"
            rating_src = "-"

        genres = _clean_genres(raw_genres, fallback="")
        if (_country_tokens(all_countries_str) & INDO_COUNTRIES) and "Indonesia" not in genres:
            genres.append("Indonesia")
        if _detect_cam_quality(post_block, raw_title) and "CAM" not in genres:
            genres.insert(0, "CAM")
        if not genres:
            genres = ["Series" if content_type == "series" else "Movie"]

        synopsis = ""
        syn_m = re.search(
            r'<div[^>]+class=["\'][^"\']*entry-content[^"\']*["\'][^>]*>(.*?)</div>',
            post_block,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if syn_m:
            ps = re.findall(r"<p[^>]*>(.*?)</p>", syn_m.group(1), flags=re.I | re.S)
            good_ps = []
            for p in ps:
                pt = _strip_tags(p)
                if len(pt) >= 35 and not any(
                    bad in pt.lower()
                    for bad in ("download film", "link download", "server 1", "klikxxi.app")
                ):
                    good_ps.append(pt)
            if good_ps:
                synopsis = good_ps[0]

        if not synopsis:
            meta_syn = re.search(
                r'<meta[^>]+(?:property=["\']og:description["\']|name=["\']description["\'])[^>]+content=["\']([^"\']+)["\']',
                html_text,
                flags=re.IGNORECASE,
            )
            if meta_syn:
                raw_s = _strip_tags(meta_syn.group(1))
                raw_s = re.sub(
                    r"(?i)nonton\s+.*?(?:klikxxi|subtitle indonesia).*?(?:\.|$)",
                    "",
                    raw_s,
                ).strip()
                if len(raw_s) >= 25:
                    synopsis = raw_s

        if not synopsis and tmdb_overview:
            synopsis = tmdb_overview

        cast, duration, director = "", "", ""
        for obj in ld_objs:
            if not duration and obj.get("duration"):
                duration = _extract_duration_from_iso(obj.get("duration"))
            if not director and obj.get("director"):
                d_val = obj["director"]
                if isinstance(d_val, dict) and d_val.get("name"):
                    director = _strip_tags(d_val["name"])
                elif isinstance(d_val, list):
                    d_names = [
                        _strip_tags(x["name"])
                        for x in d_val
                        if isinstance(x, dict) and x.get("name")
                    ]
                    director = ", ".join(d_names[:3])
            if not cast and obj.get("actor"):
                a_val = obj["actor"]
                if isinstance(a_val, list):
                    a_names = [
                        _strip_tags(x["name"])
                        for x in a_val
                        if isinstance(x, dict) and x.get("name")
                    ]
                    cast = ", ".join(a_names[:6])

        if not duration:
            dm = re.search(
                r'itemprop=["\']duration["\'][^>]*>([^<]+)<|(\d+\s*min)\b|Durasi[:\s]+(\d+\s*jam\s*\d*\s*menit|\d+\s*menit)',
                post_block,
                flags=re.IGNORECASE,
            )
            if dm:
                duration = next((g.strip() for g in dm.groups() if g), "")

        if not director:
            d_links = re.findall(
                r'href=["\'](?:https?://[^"\']+)?/director/[^"\']+["\'][^>]*>([^<]+)</a>',
                post_block,
                flags=re.IGNORECASE,
            )
            if d_links:
                director = ", ".join(dict.fromkeys(_strip_tags(x) for x in d_links[:3]))

        if not cast:
            a_links = re.findall(
                r'href=["\'](?:https?://[^"\']+)?/(?:cast|actor)/[^"\']+["\'][^>]*>([^<]+)</a>',
                post_block,
                flags=re.IGNORECASE,
            )
            if a_links:
                cast = ", ".join(dict.fromkeys(_strip_tags(x) for x in a_links[:6]))

        tmdb_done = bool(tmdb_ok and tmdb_poster and tmdb_rating)
        status_poster = "TMDB" if tmdb_poster else ("Web" if original_poster else "-")
        top_srv = servers[0]["name"] if servers else "-"
        print(
            f"[OK] {title} ({year or '-'}) [{country or '-'}] | Rating: {rating} ({rating_src}) | "
            f"Utama: {top_srv} | Server: {len(servers)} | Poster: {status_poster}",
            flush=True,
        )

        return {
            "title": title,
            "type": content_type,
            "year": year,
            "rating": rating,
            "duration": duration,
            "country": country,
            "director": director,
            "cast": cast,
            "synopsis": synopsis,
            "genres": genres,
            "poster": final_poster,
            "backdrop": final_backdrop,
            "url": final_movie_url,
            "embed_url": embed_url,
            "servers": servers,
            "tmdb_checked": tmdb_done,
            "server_checked": not had_net_err,
        }
    except Exception as e:
        _inc_stat("exc")
        print(f"[-] Gagal parse {movie_url}: {e}", flush=True)
        return None


def _repair_seed_item(item: dict) -> str:
    """Cek ulang server film seed: buang Hexload mati & ganti/tambah Voe/LuluVideo."""
    movie_url = item.get("url", "")
    if not _is_klikxxi_url(movie_url):
        return "skip"
    sess = get_http_session()
    try:
        parsed_init = urlparse(movie_url)
        ref_init = f"{parsed_init.scheme}://{parsed_init.netloc}/"
        res = sess.get(
            movie_url,
            headers={"Referer": ref_init},
            timeout=(6, 12),
            allow_redirects=True,
        )
        if res.status_code in (404, 410):
            item["servers"] = []
            item["embed_url"] = ""
            item["server_checked"] = True
            _mark_dead_cache(movie_url, res.url or "")
            slug = parsed_init.path.rstrip("/").split("/")[-1]
            _log_removed_sample(f"{slug} -> page_http_{res.status_code}")
            return "removed"
        if res.status_code != 200:
            _log_err(f"page_http_{res.status_code}", movie_url)
            return "net_err"
        res.encoding = "utf-8"
        final_url = res.url or movie_url
        parsed_final = urlparse(final_url)
        site_origin = f"{parsed_final.scheme}://{parsed_final.netloc}"

        trace: list[str] = []
        new_servers, has_pid, had_net_err = _extract_servers_klikxxi(
            res.text, final_url, site_origin, trace=trace
        )
        if not has_pid:
            _log_err("no_pid", movie_url)
            return "net_err"

        had_streamasia = any(_is_streamasia_url(s.get("url", "")) for s in item.get("servers") or [])
        had_voe = any(s.get("name") == "Voe" for s in item.get("servers") or [])
        now_voe = any(s.get("name") == "Voe" for s in new_servers)
        now_hex = any(s.get("name") == "Hexload" for s in new_servers)

        if new_servers:
            item["servers"] = new_servers
            item["embed_url"] = _pick_primary_embed_url(new_servers)
            item["server_checked"] = not had_net_err
            if not had_streamasia and not now_hex and now_voe:
                return "saved_voe"
            if not had_voe and now_voe:
                return "added_voe"
            if not had_streamasia and now_hex:
                return "hex_kept"
            return "ok"

        if had_net_err:
            return "net_err"

        item["servers"] = []
        item["embed_url"] = ""
        item["server_checked"] = True
        _mark_dead_cache(movie_url, final_url)
        slug = parsed_final.path.rstrip("/").split("/")[-1]
        _log_removed_sample(f"{slug} -> {', '.join(trace) if trace else 'no_iframe'}")
        return "removed"
    except Exception as e:
        _log_err(f"repair_{type(e).__name__}", f"{movie_url} -> {str(e)[:120]}")
        return "net_err"


def build_pagination_url(base: str, page: int) -> str:
    if page == 1:
        return base
    if "?" in base:
        path, query = base.split("?", 1)
        return f"{path.rstrip('/')}/page/{page}/?{query}"
    return f"{base.rstrip('/')}/page/{page}/"


def _extract_movie_links_from_listing(html_text: str, page_url: str) -> list[str]:
    parsed_page = urlparse(page_url)
    base_origin = f"{parsed_page.scheme}://{parsed_page.netloc}"
    base_host = parsed_page.netloc.lower().removeprefix("www.")

    candidates = []
    for m in re.findall(
        r'<h2[^>]*class=["\'][^"\']*entry-title[^"\']*["\'][^>]*>.*?<a[^>]+href=["\']([^"\']+)["\']',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    ):
        candidates.append(m)

    for m in re.findall(
        r'href=["\'](https?://[^"\']*[a-z0-9-]+-(?:19|20)\d{2}(?:-\d{1,2})?/)["\']',
        html_text,
        flags=re.IGNORECASE,
    ):
        candidates.append(m)

    cleaned = []
    seen_keys = set()
    for link in candidates:
        u = html.unescape(str(link or "")).strip()
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("/"):
            u = urljoin(base_origin + "/", u.lstrip("/"))
        if not u.startswith("http") or _is_ad_url(u):
            continue
        parsed = urlparse(u)
        host = parsed.netloc.lower().removeprefix("www.")
        if host != base_host:
            continue
        path_low = parsed.path.lower()
        if not path_low or path_low == "/":
            continue
        if any(part in path_low for part in NON_MOVIE_PATH_PARTS):
            continue
        if path_low.rstrip("/") in ("/tv", "/movie", "/movies", "/series", "/populer", "/popular"):
            continue

        key = _canonical_movie_key(u)
        if key and key not in seen_keys:
            seen_keys.add(key)
            cleaned.append(u)
    return cleaned


def _load_json_list(path: str) -> list[dict]:
    if not path or not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []


def scrape_klikxxi():
    start_ts = time.time()
    _reset_voe_breaker()
    _dead_cache.clear()
    _dead_cache.update(_load_dead_cache())

    print(f"[i] TMDB_API_KEY: {'AKTIF' if _is_valid_tmdb_key() else 'KOSONG / TIDAK VALID'}", flush=True)
    print(
        f"[i] Mode: {'Hanya StreamAsia' if ONLY_STREAMASIA else 'StreamAsia + Hexload + Voe (breaker 403) + LuluVideo'}",
        flush=True,
    )
    print(
        f"[i] dead_cache aktif: {len(_dead_cache)} URL dilewati (TTL {DEAD_CACHE_TTL_DAYS} hari)",
        flush=True,
    )

    movies_data = _load_json_list(OUTPUT_FILE)
    seed_source = OUTPUT_FILE if movies_data else ""

    if not movies_data:
        movies_data = _load_json_list(BACKUP_FILE)
        if movies_data:
            seed_source = BACKUP_FILE

    if not movies_data:
        movies_data = _load_json_list("movies.json")
        if movies_data:
            seed_source = "movies.json"

    if seed_source:
        raw_count = len(movies_data)
        if KEEP_LEGACY_PUSATFILM:
            movies_data = [m for m in movies_data if m.get("url")]
            print(f"[i] Seed dimuat dari {seed_source} ({len(movies_data)} item, legacy dipertahankan)", flush=True)
        else:
            movies_data = [m for m in movies_data if _is_klikxxi_url(m.get("url", ""))]
            skipped_legacy = raw_count - len(movies_data)
            print(
                f"[i] Seed klikxxi dari {seed_source}: {len(movies_data)} item "
                f"(melewati {skipped_legacy} item lama non-klikxxi)",
                flush=True,
            )

    before_dedup = len(movies_data)
    movies_data = _deduplicate_movies(movies_data)
    if len(movies_data) < before_dedup:
        print(f"[v] Membersihkan {before_dedup - len(movies_data)} entri duplikat.", flush=True)

    # Baca manual_movies.json lebih awal agar film manual tidak ikut terhapus filter region
    manual_category_by_key = {}
    manual_url_by_key = {}
    if os.path.exists("manual_movies.json"):
        try:
            with open("manual_movies.json", "r", encoding="utf-8") as mf:
                manual_movies = json.load(mf)
                skipped_manual = 0
                for mm in manual_movies:
                    m_url = (mm.get("url") or mm.get("stream_url") or "").strip()
                    if not m_url.startswith("http") or _is_ad_url(m_url):
                        continue
                    if not _is_klikxxi_url(m_url) and not KEEP_LEGACY_PUSATFILM:
                        skipped_manual += 1
                        continue
                    m_key = _canonical_movie_key(m_url)
                    raw_cat = str(mm.get("category") or "").strip()
                    if _is_removed_genre(raw_cat):
                        raw_cat = ""
                    if m_key and m_key not in manual_category_by_key:
                        manual_category_by_key[m_key] = raw_cat
                        manual_url_by_key[m_key] = m_url
                if skipped_manual:
                    print(f"[i] Melewati {skipped_manual} URL manual lama non-klikxxi.", flush=True)
        except Exception as e:
            print(f"[!] Gagal membaca manual_movies.json: {e}", flush=True)

    # Bersihkan film India/Asia Selatan yang sudah terlanjur ada di seed pelem.json
    clean_seed = []
    removed_blocked_seed = 0
    for item in movies_data:
        m_key = _canonical_movie_key(item.get("url", ""))
        if m_key not in manual_category_by_key and _is_blocked_movie_item(item):
            _mark_dead_cache(item.get("url", ""))
            removed_blocked_seed += 1
            continue
        clean_seed.append(item)
    movies_data = clean_seed
    if removed_blocked_seed:
        print(
            f"[v] Menghapus {removed_blocked_seed} film India/Asia Selatan lama dari seed.",
            flush=True,
        )

    # Ambil URL manual yang belum ada di seed
    if manual_url_by_key:
        existing_keys = {_canonical_movie_key(m.get("url")) for m in movies_data}
        urls_to_scrape = [
            manual_url_by_key[k]
            for k in manual_category_by_key
            if k not in existing_keys and _is_klikxxi_url(manual_url_by_key[k])
        ]
        if urls_to_scrape:
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                manual_results = list(
                    executor.map(
                        lambda u: process_single_movie(u, min_year=0, allow_blocked=True),
                        urls_to_scrape,
                    )
                )
            for item in manual_results:
                if not item:
                    continue
                m_key = _canonical_movie_key(item["url"])
                if m_key in existing_keys:
                    continue
                cat = manual_category_by_key.get(m_key, "")
                if cat and not _is_removed_genre(cat) and cat not in item["genres"]:
                    item["genres"].insert(0, cat)
                movies_data.append(item)
                existing_keys.add(m_key)

    # Bersihkan genre lama, pastikan label "Indonesia" ada, & rapikan urutan server seed
    for item in movies_data:
        fallback = "Series" if item.get("type") == "series" else "Movie"
        genres = _clean_genres(item.get("genres") or [], fallback=fallback)
        if _is_indo_movie(item) and "Indonesia" not in genres:
            genres.append("Indonesia")
        item["genres"] = genres
        raw_servers = item.get("servers") if isinstance(item.get("servers"), list) else []
        sorted_servers = _sort_servers_by_priority(raw_servers)
        item["servers"] = sorted_servers
        item["embed_url"] = _pick_primary_embed_url(sorted_servers, item.get("embed_url", ""))
        key = _canonical_movie_key(item.get("url", ""))
        if key and _is_item_playable(item):
            _dead_cache.pop(key, None)

    # Repair seed lama: utamakan Hexload-only dulu, lalu non-StreamAsia lain, baru StreamAsia
    dead_keys_this_run = set()
    if MAX_REPAIR_SEED_PER_RUN > 0 and movies_data:
        hex_only = [
            m
            for m in movies_data
            if _is_klikxxi_url(m.get("url", ""))
            and not m.get("server_checked")
            and not any(_is_streamasia_url(s.get("url", "")) for s in m.get("servers") or [])
            and len(m.get("servers") or []) == 1
            and (m.get("servers") or [{}])[0].get("name") == "Hexload"
        ]
        hex_only_ids = {id(m) for m in hex_only}
        other_no_sa = [
            m
            for m in movies_data
            if id(m) not in hex_only_ids
            and _is_klikxxi_url(m.get("url", ""))
            and not m.get("server_checked")
            and not any(_is_streamasia_url(s.get("url", "")) for s in m.get("servers") or [])
        ]
        with_sa = [
            m
            for m in movies_data
            if _is_klikxxi_url(m.get("url", ""))
            and not m.get("server_checked")
            and any(_is_streamasia_url(s.get("url", "")) for s in m.get("servers") or [])
        ]
        items_to_repair = (hex_only + other_no_sa + with_sa)[:MAX_REPAIR_SEED_PER_RUN]
        if items_to_repair:
            print(
                f"[i] Repair server seed: {len(items_to_repair)} film "
                f"(Hexload-only antre: {len(hex_only)}, non-SA lain: {len(other_no_sa)}, StreamAsia: {len(with_sa)})...",
                flush=True,
            )
            r_statuses = []
            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                futures = [executor.submit(_repair_seed_item, m) for m in items_to_repair]
                for idx, fut in enumerate(as_completed(futures), 1):
                    r_statuses.append(fut.result())
                    if idx % 20 == 0 or idx == len(items_to_repair):
                        print(f"[repair] {idx}/{len(items_to_repair)} selesai...", flush=True)

            saved_voe = r_statuses.count("saved_voe")
            added_voe = r_statuses.count("added_voe")
            hex_kept = r_statuses.count("hex_kept")
            removed_dead = r_statuses.count("removed")
            net_errs = r_statuses.count("net_err")

            alive_seed = []
            for m in movies_data:
                if m.get("server_checked") and not _is_item_playable(m):
                    dead_keys_this_run.add(_canonical_movie_key(m.get("url", "")))
                else:
                    alive_seed.append(m)
            if alive_seed:
                movies_data = alive_seed

            rem_unchecked = sum(
                1
                for m in movies_data
                if _is_klikxxi_url(m.get("url", "")) and not m.get("server_checked")
            )
            print(
                f"[v] Repair selesai -> ganti/selamat dgn Voe: {saved_voe} | "
                f"tambah backup Voe: {added_voe} | Hexload masih hidup: {hex_kept} | "
                f"hapus mati: {removed_dead} | retry nanti (net err): {net_errs} | "
                f"sisa belum dicek: {rem_unchecked}",
                flush=True,
            )
            if _repair_removed_samples:
                print("[removed-sample] Contoh film terhapus:", flush=True)
                for rs in _repair_removed_samples:
                    print(f"  - {rs}", flush=True)
            if _repair_err_reasons:
                print(
                    "[dbg-err] Penyebab:",
                    dict(_repair_err_reasons.most_common(10)),
                    flush=True,
                )
                for s in _repair_err_samples:
                    print(f"  - {s}", flush=True)
        else:
            print("[v] Seluruh seed sudah berstatus server_checked.", flush=True)

    # Sinkron ulang rating & poster TMDB untuk item seed yang belum lengkap
    if _is_valid_tmdb_key():
        items_need_tmdb = [
            item
            for item in movies_data
            if item.get("title")
            and (
                not item.get("tmdb_checked")
                or item.get("rating") in ("", "0.0", "1.5", None)
                or not item.get("poster")
                or "image.tmdb.org" not in item.get("poster", "")
                or not item.get("backdrop")
                or "image.tmdb.org" not in item.get("backdrop", "")
            )
        ][:MAX_RETRY_TMDB_PER_RUN]

        if items_need_tmdb:
            print(f"[i] Sinkron ulang TMDB untuk {len(items_need_tmdb)} item seed...", flush=True)

            def refresh_tmdb_item(item):
                poster, backdrop, rating, overview, ok = fetch_tmdb_details(
                    item.get("title", ""),
                    item.get("year", ""),
                    item.get("type") == "series",
                )
                if rating:
                    item["rating"] = rating
                elif item.get("rating") == "1.5":
                    item["rating"] = "0.0"
                if poster:
                    item["poster"] = poster
                if backdrop:
                    item["backdrop"] = backdrop
                elif not item.get("backdrop") and item.get("poster"):
                    item["backdrop"] = item["poster"]
                if not item.get("synopsis") and overview:
                    item["synopsis"] = overview
                item["tmdb_checked"] = bool(ok and poster and rating)

            with ThreadPoolExecutor(max_workers=6) as executor:
                list(executor.map(refresh_tmdb_item, items_need_tmdb))

    processed_keys = (
        {_canonical_movie_key(item.get("url")) for item in movies_data if item.get("url")}
        | dead_keys_this_run
        | set(_dead_cache.keys())
    )
    latest_keys_ordered = []
    cam_keys_set = set()
    new_added_total = 0

    sess = get_http_session()

    for bucket in SOURCE_BUCKETS:
        if new_added_total >= MAX_NEW_MOVIES_PER_RUN:
            print(f"[i] Batas MAX_NEW_MOVIES_PER_RUN ({MAX_NEW_MOVIES_PER_RUN}) tercapai.", flush=True)
            break

        b_name = bucket["name"]
        b_quota = bucket["quota"]
        b_max_pages = bucket["max_pages"]
        b_min_year = bucket["min_year"]
        bucket_added = 0
        bucket_skipped_keys = set()

        print(
            f"\n[bucket] {b_name} | target={b_quota if b_quota is not None else 'sisa'} | "
            f"min_year={b_min_year or '-'} | max_pages={b_max_pages}",
            flush=True,
        )

        for base_url in bucket["urls"]:
            if new_added_total >= MAX_NEW_MOVIES_PER_RUN:
                break
            if b_quota is not None and bucket_added >= b_quota:
                break

            is_latest_source = base_url.rstrip("/") == SITE_HOME.rstrip("/")
            is_cam_source = any(marker in base_url.lower() for marker in CAM_URL_MARKERS)
            seen_in_category = set()
            consecutive_empty_pages = 0

            for page in range(START_PAGE, b_max_pages + 1):
                if new_added_total >= MAX_NEW_MOVIES_PER_RUN:
                    break
                if b_quota is not None and bucket_added >= b_quota:
                    break

                url = build_pagination_url(base_url, page)
                try:
                    parsed_req = urlparse(url)
                    ref_hdr = f"{parsed_req.scheme}://{parsed_req.netloc}/"
                    res = sess.get(
                        url,
                        headers={"Referer": ref_hdr},
                        timeout=(6, 12),
                        allow_redirects=True,
                    )
                    valid_links = (
                        _extract_movie_links_from_listing(res.text, res.url or url)
                        if res.status_code == 200
                        else []
                    )
                    print(
                        f"[dbg:{b_name}] p={page} status={res.status_code} len={len(res.text)} "
                        f"links={len(valid_links)} url={res.url}",
                        flush=True,
                    )

                    if res.status_code == 404:
                        break
                    if res.status_code != 200:
                        continue

                    res.encoding = "utf-8"
                    new_links_in_cat = [
                        l for l in valid_links if _canonical_movie_key(l) not in seen_in_category
                    ]
                    if page > 1 and not new_links_in_cat:
                        break
                    seen_in_category.update(_canonical_movie_key(l) for l in valid_links)

                    if is_cam_source:
                        for l in valid_links:
                            l_key = _canonical_movie_key(l)
                            if l_key:
                                cam_keys_set.add(l_key)

                    if is_latest_source and page == 1:
                        for l in valid_links:
                            l_key = _canonical_movie_key(l)
                            if (
                                l_key
                                and not manual_category_by_key.get(l_key)
                                and l_key not in latest_keys_ordered
                            ):
                                latest_keys_ordered.append(l_key)

                    target_urls = [
                        l
                        for l in valid_links
                        if _canonical_movie_key(l) not in processed_keys
                        and _canonical_movie_key(l) not in bucket_skipped_keys
                    ]
                    remaining_global = MAX_NEW_MOVIES_PER_RUN - new_added_total
                    remaining_bucket = (
                        remaining_global
                        if b_quota is None
                        else min(remaining_global, b_quota - bucket_added)
                    )
                    target_urls = target_urls[:remaining_bucket]

                    if not target_urls:
                        consecutive_empty_pages += 1
                        if consecutive_empty_pages >= MAX_EMPTY_PAGES_STOP:
                            break
                    else:
                        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                            results = list(
                                executor.map(
                                    lambda u: process_single_movie(u, min_year=b_min_year),
                                    target_urls,
                                )
                            )

                        added_this_page = 0
                        for req_url, item in zip(target_urls, results):
                            req_key = _canonical_movie_key(req_url)
                            if not item:
                                if req_key:
                                    bucket_skipped_keys.add(req_key)
                                continue
                            item_key = _canonical_movie_key(item["url"])
                            if item_key in processed_keys:
                                continue
                            cat = manual_category_by_key.get(item_key, "")
                            if cat and not _is_removed_genre(cat) and cat not in item["genres"]:
                                item["genres"].insert(0, cat)
                            if is_cam_source and "CAM" not in item["genres"]:
                                item["genres"].insert(0, "CAM")
                            movies_data.insert(0, item)
                            processed_keys.add(item_key)
                            _dead_cache.pop(item_key, None)
                            new_added_total += 1
                            bucket_added += 1
                            added_this_page += 1

                        if added_this_page == 0:
                            consecutive_empty_pages += 1
                            if consecutive_empty_pages >= MAX_EMPTY_PAGES_STOP:
                                break
                        else:
                            consecutive_empty_pages = 0
                except Exception as e:
                    print(f"[-] Error halaman {page} ({url}): {e}", flush=True)

                time.sleep(random.uniform(0.4, 0.8))

        print(f"[bucket] {b_name} selesai -> baru: {bucket_added}", flush=True)

    movies_data = _deduplicate_movies(movies_data)
    if not movies_data:
        print("[!] Hasil kosong, pelem.json tidak ditimpa.", flush=True)
        return

    # Pastikan tidak ada film India/Asia Selatan yang menyelinap
    movies_data = [
        m
        for m in movies_data
        if _canonical_movie_key(m.get("url", "")) in manual_category_by_key
        or not _is_blocked_movie_item(m)
    ]

    latest_key_set = set(latest_keys_ordered)

    playable_indo = []
    playable_barat = []
    playable_lain = []
    playable_cam = []
    unplayable_movies = []

    for m in movies_data:
        k = _canonical_movie_key(m.get("url"))
        fallback = "Series" if m.get("type") == "series" else "Movie"
        genres = _clean_genres(m.get("genres") or [], fallback=fallback)
        if "Film Terbaru" in genres:
            genres.remove("Film Terbaru")
        if _is_indo_movie(m) and "Indonesia" not in genres:
            genres.append("Indonesia")
        if k in cam_keys_set and "CAM" not in genres:
            genres.insert(0, "CAM")
        cat = manual_category_by_key.get(k, "")
        if cat and not _is_removed_genre(cat) and cat not in genres:
            genres.insert(0, cat)
        if not genres:
            genres = [fallback]
        m["genres"] = genres

        if not _is_item_playable(m):
            unplayable_movies.append(m)
        elif "CAM" in genres:
            playable_cam.append(m)
        elif _is_indo_movie(m):
            playable_indo.append(m)
        elif _is_western_movie(m):
            playable_barat.append(m)
        else:
            playable_lain.append(m)

    def _sort_newest(items: list[dict]) -> list[dict]:
        return sorted(
            items,
            key=lambda m: (
                -_year_int(m),
                0 if _canonical_movie_key(m.get("url")) in latest_key_set else 1,
            ),
        )

    playable_indo = _sort_newest(playable_indo)
    playable_barat = _sort_newest(playable_barat)
    playable_lain = _sort_newest(playable_lain)
    playable_cam = _sort_newest(playable_cam)

    interleaved_top = _interleave_western_indo(playable_barat, playable_indo)

    terbaru_assigned = 0
    for m in interleaved_top:
        k = _canonical_movie_key(m.get("url"))
        if manual_category_by_key.get(k):
            continue
        yr = _year_int(m)
        if terbaru_assigned < TOP_FILM_TERBARU_LIMIT and (yr == 0 or yr >= 2024):
            if "Film Terbaru" not in m["genres"]:
                m["genres"].insert(0, "Film Terbaru")
            terbaru_assigned += 1

    for m in playable_lain + playable_cam:
        k = _canonical_movie_key(m.get("url"))
        if k in latest_key_set and not manual_category_by_key.get(k):
            if "Film Terbaru" not in m["genres"]:
                m["genres"].insert(0, "Film Terbaru")

    playable_movies = interleaved_top + playable_lain + playable_cam
    movies_data = playable_movies + unplayable_movies

    def _top_name(m: dict) -> str:
        srvs = m.get("servers") or []
        return srvs[0].get("name", "") if srvs else ""

    streamasia_count = sum(1 for m in playable_movies if _top_name(m) == "StreamAsia")
    hexload_count = sum(1 for m in playable_movies if _top_name(m) == "Hexload")
    voe_count = sum(1 for m in playable_movies if _top_name(m) == "Voe")
    lulu_count = sum(1 for m in playable_movies if _top_name(m) == "LuluVideo")
    cam_count = len(playable_cam)
    tmdb_rated_count = sum(
        1 for m in movies_data if m.get("rating") not in ("", "0.0", "1.5", None)
    )

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(movies_data, f, ensure_ascii=False, separators=(",", ":"))
    with open(DEAD_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(_dead_cache, f, ensure_ascii=False, separators=(",", ":"))

    elapsed = time.time() - start_ts
    print(
        f"[i] Skip -> blokir India/Asia Sel.: {_skip_stats['blocked_region']} | "
        f"tahun<min_year: {_skip_stats['too_old_bucket']} | "
        f"tanpa post_id: {_skip_stats['no_pid']} | "
        f"tanpa server valid: {_skip_stats['no_server']} | "
        f"Hexload mati: {_skip_stats['dead_hexload']} | "
        f"Voe mati: {_skip_stats['dead_voe']} | "
        f"LuluVideo mati: {_skip_stats['dead_luluvido']} | "
        f"HTTP!=200: {_skip_stats['http_err']} | err: {_skip_stats['exc']}",
        flush=True,
    )
    print(
        f"\n[v] Selesai {elapsed:.1f}s | Baru: {new_added_total} | "
        f"Total: {len(movies_data)} | Siap Putar: {len(playable_movies)} "
        f"(Indo: {len(playable_indo)}, Barat: {len(playable_barat)}, "
        f"Lain: {len(playable_lain)}, CAM: {cam_count}) | "
        f"Server (StreamAsia: {streamasia_count}, Hexload: {hexload_count}, "
        f"Voe: {voe_count}, LuluVideo: {lulu_count}) | "
        f"Kosong: {len(unplayable_movies)} | Punya Rating: {tmdb_rated_count} | "
        f"Cache mati: {len(_dead_cache)} URL",
        flush=True,
    )


if __name__ == "__main__":
    scrape_klikxxi()
