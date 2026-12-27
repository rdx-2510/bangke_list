from collections import Counter
from concurrent.futures import ThreadPoolExecutor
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

# Ganti domain di sini saja jika subdomain angka ngefilm berubah (mis. new41.ngefilm.site)
SITE_HOME = "https://new40.ngefilm.site/"
SITE_HOST_KEYWORD = "ngefilm"

# Slug sudah diverifikasi HTTP 200 di new40.ngefilm.site
# (category/indonesia, country/uk, & category/western 404).
MAX_NEW_MOVIES_PER_RUN = 100
SOURCE_BUCKETS = [
    {
        "name": "indo",
        "quota": 35,
        "max_pages": 8,
        "min_year": 0,
        "urls": [
            f"{SITE_HOME}country/indonesia/",
        ],
    },
    {
        "name": "western",
        "quota": 45,
        "max_pages": 6,
        "min_year": 2025,
        "urls": [
            f"{SITE_HOME}country/usa/",
            f"{SITE_HOME}country/united-kingdom/",
        ],
    },
    {
        "name": "latest",
        "quota": 20,
        "max_pages": 2,
        "min_year": 2025,
        "urls": [
            SITE_HOME,
        ],
    },
    {
        "name": "general",
        "quota": None,  # habiskan sisa MAX_NEW_MOVIES_PER_RUN
        "max_pages": 4,
        "min_year": 0,
        "urls": [
            f"{SITE_HOME}country/korea/",
            f"{SITE_HOME}country/japan/",
            f"{SITE_HOME}country/china/",
            f"{SITE_HOME}country/thailand/",
            f"{SITE_HOME}category/action/",
            f"{SITE_HOME}category/horror/",
            f"{SITE_HOME}category/comedy/",
            f"{SITE_HOME}category/drama/",
            f"{SITE_HOME}category/thriller/",
            f"{SITE_HOME}category/adventure/",
            f"{SITE_HOME}category/crime/",
            f"{SITE_HOME}category/mystery/",
            f"{SITE_HOME}category/fantasy/",
            f"{SITE_HOME}category/science-fiction/",
            f"{SITE_HOME}category/animation/",
        ],
    },
]

# Jumlah maksimal film teratas (Barat + Indonesia) yang diberi label "Film Terbaru"
TOP_FILM_TERBARU_LIMIT = 60

START_PAGE = 1
MAX_RETRY_TMDB_PER_RUN = 50
MAX_WORKERS = 6
MAX_EMPTY_PAGES_STOP = 3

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
    "googletagmanager.com",
    "google-analytics.com",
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

# abyssplayer.com bikin blank hitam & nge-hang WebView; nuvorel.top mati DNS
BLOCKED_PLAYER_HOSTS = (
    "abyssplayer.com",
    "nuvorel.top",
    "googletagmanager.com",
    "youtube.com",
    "youtu.be",
)

PLAYER_RANK_MAP = (
    ("morencius.com", 0, "Morencius"),
    ("streamasia.live", 1, "StreamAsia"),
    ("hexload.com", 2, "Hexload"),
    ("voe.sx", 3, "Voe"),
    ("luluvido.com", 4, "LuluVideo"),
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
    "ngefilm",
    "ngefilm21",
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
    "dead_player": 0,
    "blocked_region": 0,
    "too_old_bucket": 0,
    "http_err": 0,
    "exc": 0,
}
_dead_cache: dict[str, int] = {}


def _inc_stat(key: str):
    with _stats_lock:
        _skip_stats[key] = _skip_stats.get(key, 0) + 1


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
    """Selang-seling 2 Film Barat Terbaru : 1 Film Indonesia."""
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


def _is_valid_tmdb_key() -> bool:
    return bool(
        TMDB_API_KEY
        and TMDB_API_KEY != "MASUKKAN_API_KEY_TMDB_KAMU_DISINI"
        and len(TMDB_API_KEY) >= 16
    )


def _is_ngefilm_url(url: str) -> bool:
    raw = str(url or "").strip().lower()
    if not raw.startswith("http"):
        return False
    host = urlparse(raw).netloc.lower()
    return SITE_HOST_KEYWORD in host


def _host_matches(host: str, domain: str) -> bool:
    h = host.lower().strip(".")
    d = domain.lower().strip(".")
    return h == d or h.endswith("." + d)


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
    for domain, rank, label in PLAYER_RANK_MAP:
        if _host_matches(host, domain):
            return rank, label
    return None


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
            continue
        rank, default_label = meta
        seen_urls.add(u)
        referer = raw_ref if raw_ref.startswith("http") else SITE_HOME
        filtered.append((rank, {"name": default_label, "url": u, "referer": referer}))
    filtered.sort(key=lambda pair: pair[0])
    return [pair[1] for pair in filtered]


def _pick_primary_embed_url(servers: list[dict], fallback_embed: str = "") -> str:
    safe_servers = _sort_servers_by_priority(servers)
    if safe_servers:
        return safe_servers[0]["url"]
    fb = _normalize_player_url(fallback_embed)
    if _get_player_meta(fb) is not None:
        return fb
    return ""


def _is_item_playable(item: dict) -> bool:
    if _sort_servers_by_priority(item.get("servers") or []):
        return True
    return _get_player_meta(item.get("embed_url", "")) is not None


def _check_player_alive(url: str) -> bool | None:
    """Cek ringan player hidup (buang 404/410 & DNS error). Return True/False/None."""
    sess = get_http_session()
    try:
        with sess.get(
            url,
            headers={"Referer": SITE_HOME},
            timeout=(6, 10),
            allow_redirects=True,
            stream=True,
        ) as res:
            if res.status_code in (404, 410):
                return False
            if res.status_code == 200:
                return True
            return None
    except requests.exceptions.ConnectionError:
        return False
    except Exception:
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
        chosen = existing
        if _is_item_playable(item) and not _is_item_playable(existing):
            chosen = item
        elif existing.get("rating") in ("", "0.0", "1.5", None) and item.get("rating") not in ("", "0.0", "1.5", None):
            chosen = item
        elif not existing.get("poster") and item.get("poster"):
            chosen = item
        dedup_map[key] = chosen
    return list(dedup_map.values())


def _extract_json_ld_objects(html_text: str) -> list[dict]:
    objs = []
    for raw in re.findall(
        r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    ):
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
                    objs.extend(sub for sub in node["@graph"] if isinstance(sub, dict))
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

    return ", ".join(display_labels[:2]), ", ".join(dict.fromkeys(check_parts))


def _extract_raw_genres(post_block: str, ld_objs: list[dict]) -> list[str]:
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


def _extract_site_rating(post_block: str, ld_objs: list[dict]) -> str:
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
        candidates.extend(re.findall(pat, post_block, flags=re.IGNORECASE | re.DOTALL))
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
        r"\s*[|\-–—]\s*(?:Ngefilm21|Ngefilm|KlikXXi|LK21|LayarKaca21).*$",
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
                time.sleep(1.5)
                continue
            if res.status_code == 200:
                return res.json()
            return None
        except Exception:
            if attempt == 0:
                time.sleep(0.5)
    return None


def _pick_best_tmdb_item(
    results: list[dict], target_title: str, target_year: str, is_tv: bool
) -> dict | None:
    if not results:
        return None
    norm_target = _normalize_compare_text(target_title)
    target_y = int(target_year) if target_year and target_year.isdigit() else 0
    best_item, best_score = None, -1

    for idx, item in enumerate(results[:8]):
        cand_titles = [
            item.get("title") if not is_tv else item.get("name"),
            item.get("original_title") if not is_tv else item.get("original_name"),
        ]
        cand_norms = [_normalize_compare_text(t) for t in cand_titles if t]
        date_str = str((item.get("release_date") if not is_tv else item.get("first_air_date")) or "")
        cand_y = int(date_str[:4]) if len(date_str) >= 4 and date_str[:4].isdigit() else 0

        score = max(0, 8 - idx)
        if norm_target and norm_target in cand_norms:
            score += 40
        elif norm_target and any(norm_target in cn or cn in norm_target for cn in cand_norms if cn):
            score += 18
        if target_y and cand_y:
            diff = abs(cand_y - target_y)
            score += 50 if diff == 0 else (25 if diff == 1 else -20)
        if item.get("poster_path"):
            score += 3
        if item.get("backdrop_path"):
            score += 2
        if score > best_score:
            best_score, best_item = score, item
    return best_item


def fetch_tmdb_details(
    title: str, year: str = "", is_tv: bool = False
) -> tuple[str, str, str, str, bool]:
    if not _is_valid_tmdb_key():
        return "", "", "", "", False
    clean_title = re.sub(r"(?i)\s*(?:Season|Episode)\s*\d+.*$", "", str(title or "")).strip()
    if not clean_title:
        return "", "", "", "", False

    sess = get_http_session()
    primary_type = "tv" if is_tv else "movie"

    def search_one(s_type: str, use_year: bool):
        params = (
            f"https://api.themoviedb.org/3/search/{s_type}"
            f"?api_key={TMDB_API_KEY}&query={requests.utils.quote(clean_title)}"
        )
        if use_year and year:
            yp = "first_air_date_year" if s_type == "tv" else "primary_release_year"
            params += f"&{yp}={year}"
        data = _tmdb_get_json(sess, params)
        return _pick_best_tmdb_item(data.get("results") or [], clean_title, year, s_type == "tv") if data else None

    matched = search_one(primary_type, True) if year else None
    if not matched:
        matched = search_one(primary_type, False)
    if not matched:
        return "", "", "", "", False

    poster_path = matched.get("poster_path")
    backdrop_path = matched.get("backdrop_path")
    overview = str(matched.get("overview") or "").strip()
    vote_avg = matched.get("vote_average")
    rating_str = f"{float(vote_avg):.1f}" if vote_avg and float(vote_avg) > 0 else ""
    return (
        f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else "",
        f"https://image.tmdb.org/t/p/w780{backdrop_path}" if backdrop_path else "",
        rating_str,
        overview,
        True,
    )


def _extract_servers_ngefilm(
    html_text: str, movie_url: str, site_origin: str
) -> tuple[list[dict], bool, bool]:
    pid_m = (
        re.search(r'id=["\']muvipro_player_content_id["\'][^>]*data-id=["\'](\d+)["\']', html_text, re.I)
        or re.search(r'data-id=["\'](\d+)["\'][^>]*id=["\']muvipro_player_content_id["\']', html_text, re.I)
        or re.search(r"\bpostid-(\d+)\b", html_text, re.I)
    )
    if not pid_m:
        return [], False, False

    post_id = pid_m.group(1)
    tab_block_m = re.search(r'<ul[^>]*id=["\']gmr-tab["\'][^>]*>(.*?)</ul>', html_text, re.I | re.S)
    tab_html = tab_block_m.group(1) if tab_block_m else html_text
    tabs = list(dict.fromkeys(t.lower() for t in re.findall(r'href=["\']#(p\d+)["\']', tab_html, re.I)))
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
    seen_urls = set()
    had_net_err = False

    for tab in tabs[:6]:
        try:
            res = sess.post(
                ajax_url,
                data={"action": "muvipro_player_content", "tab": tab, "post_id": post_id},
                headers=ajax_headers,
                timeout=(6, 10),
            )
            if res.status_code != 200 or not res.text:
                if res.status_code != 200:
                    had_net_err = True
                continue
            iframes = re.findall(
                r'<iframe[^>]+(?:src|data-src|data-lazy-src)=["\']([^"\']+)["\']',
                res.text,
                flags=re.IGNORECASE,
            )
            for raw_src in iframes:
                clean_url = _normalize_player_url(raw_src)
                if not clean_url or clean_url in seen_urls:
                    continue
                meta = _get_player_meta(clean_url)
                if meta is None:
                    continue
                rank, label = meta
                alive = _check_player_alive(clean_url)
                if alive is False:
                    _inc_stat("dead_player")
                    continue
                if alive is None:
                    had_net_err = True
                    continue
                seen_urls.add(clean_url)
                servers.append({"name": label, "url": clean_url, "referer": SITE_HOME})
        except Exception:
            had_net_err = True

        # Early stop jika Morencius sudah didapat
        if any(s["name"] == "Morencius" for s in servers):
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
        candidates.extend(re.findall(img_pat, post_block, flags=re.IGNORECASE))

    for c in candidates:
        u = _normalize_player_url(c)
        if u.startswith("/"):
            u = urljoin(site_origin + "/", u.lstrip("/"))
        low = u.lower()
        if u.startswith("http") and "logo" not in low and "favicon" not in low and not low.endswith(".svg"):
            return u
    return ""


def process_single_movie(
    movie_url: str, min_year: int = 0, allow_blocked: bool = False
) -> dict | None:
    if not movie_url or not str(movie_url).startswith("http"):
        return None
    sess = get_http_session()
    try:
        res = sess.get(movie_url, headers={"Referer": SITE_HOME}, timeout=(6, 12), allow_redirects=True)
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
        if SITE_HOST_KEYWORD not in parsed_final.netloc.lower() or "/tv/" in parsed_final.path.lower():
            _inc_stat("no_pid")
            return None

        html_text = res.text
        post_block = _extract_post_block(html_text)
        ld_objs = _extract_json_ld_objects(html_text)

        h1_m = re.search(r"<h1[^>]*>(.*?)</h1>", post_block, re.I | re.S) or re.search(
            r"<h1[^>]*>(.*?)</h1>", html_text, re.I | re.S
        )
        raw_title = _strip_tags(h1_m.group(1)) if h1_m else ""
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

        if min_year > 0 and year.isdigit() and int(year) < min_year:
            _inc_stat("too_old_bucket")
            return None

        servers, has_pid, had_net_err = _extract_servers_ngefilm(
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

        content_type = "movie"
        original_poster = _extract_poster(html_text, post_block, site_origin)
        tmdb_poster, tmdb_backdrop, tmdb_rating, tmdb_overview, tmdb_ok = fetch_tmdb_details(
            title, year, False
        )
        final_poster = tmdb_poster or original_poster
        final_backdrop = tmdb_backdrop or final_poster

        site_rating = _extract_site_rating(post_block, ld_objs)
        rating = tmdb_rating if tmdb_rating else (site_rating if site_rating != "0.0" else "0.0")
        rating_src = "TMDB" if tmdb_rating else ("Web" if site_rating != "0.0" else "-")

        genres = _clean_genres(raw_genres, fallback="")
        if (_country_tokens(all_countries_str) & INDO_COUNTRIES) and "Indonesia" not in genres:
            genres.append("Indonesia")
        if _detect_cam_quality(post_block, raw_title) and "CAM" not in genres:
            genres.insert(0, "CAM")
        if not genres:
            genres = ["Movie"]

        synopsis = ""
        syn_m = re.search(
            r'<div[^>]+class=["\'][^"\']*entry-content[^"\']*["\'][^>]*>(.*?)</div>',
            post_block,
            flags=re.IGNORECASE | re.DOTALL,
        )
        if syn_m:
            for p in re.findall(r"<p[^>]*>(.*?)</p>", syn_m.group(1), flags=re.I | re.S):
                pt = _strip_tags(p)
                if len(pt) >= 35 and not any(bad in pt.lower() for bad in ("download film", "link download", "ngefilm")):
                    synopsis = pt
                    break
        if not synopsis and tmdb_overview:
            synopsis = tmdb_overview

        cast, duration, director = "", "", ""
        for obj in ld_objs:
            if not duration and obj.get("duration"):
                duration = _extract_duration_from_iso(obj.get("duration"))
            if not director and isinstance(obj.get("director"), dict) and obj["director"].get("name"):
                director = _strip_tags(obj["director"]["name"])
            if not cast and isinstance(obj.get("actor"), list):
                cast = ", ".join(
                    _strip_tags(x["name"]) for x in obj["actor"][:6] if isinstance(x, dict) and x.get("name")
                )

        if not duration:
            dm = re.search(r'(\d+\s*min)\b|Durasi[:\s]+(\d+\s*jam\s*\d*\s*menit|\d+\s*menit)', post_block, re.I)
            if dm:
                duration = next((g.strip() for g in dm.groups() if g), "")

        top_srv = servers[0]["name"] if servers else "-"
        print(
            f"[OK] {title} ({year or '-'}) [{country or '-'}] | Rating: {rating} ({rating_src}) | "
            f"Utama: {top_srv} | Server: {len(servers)}",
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
            "tmdb_checked": bool(tmdb_ok and tmdb_poster and tmdb_rating),
            "server_checked": not had_net_err,
        }
    except Exception as e:
        _inc_stat("exc")
        print(f"[-] Gagal parse {movie_url}: {e}", flush=True)
        return None


def build_pagination_url(base: str, page: int) -> str:
    if page == 1:
        return base
    return f"{base.rstrip('/')}/page/{page}/"


def _extract_movie_links_from_listing(html_text: str, page_url: str) -> list[str]:
    parsed_page = urlparse(page_url)
    base_origin = f"{parsed_page.scheme}://{parsed_page.netloc}"
    base_host = parsed_page.netloc.lower().removeprefix("www.")

    candidates = re.findall(
        r'<h2[^>]*class=["\'][^"\']*entry-title[^"\']*["\'][^>]*>.*?<a[^>]+href=["\']([^"\']+)["\']',
        html_text,
        flags=re.IGNORECASE | re.DOTALL,
    )
    cleaned, seen_keys = [], set()
    for link in candidates:
        u = html.unescape(str(link or "")).strip()
        if u.startswith("//"):
            u = "https:" + u
        elif u.startswith("/"):
            u = urljoin(base_origin + "/", u.lstrip("/"))
        if not u.startswith("http") or _is_ad_url(u):
            continue
        parsed = urlparse(u)
        if parsed.netloc.lower().removeprefix("www.") != base_host:
            continue
        path_low = parsed.path.lower()
        if not path_low or path_low == "/" or any(p in path_low for p in NON_MOVIE_PATH_PARTS):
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


def scrape_ngefilm():
    start_ts = time.time()
    _dead_cache.clear()
    _dead_cache.update(_load_dead_cache())

    print(f"[i] Sumber utama: {SITE_HOME} | TMDB: {'AKTIF' if _is_valid_tmdb_key() else 'KOSONG'}", flush=True)
    print(f"[i] dead_cache aktif: {len(_dead_cache)} URL dilewati (TTL {DEAD_CACHE_TTL_DAYS} hari)", flush=True)

    # Seed hanya mempertahankan item dari domain ngefilm yang servernya lolos filter
    raw_seed = _load_json_list(OUTPUT_FILE)
    movies_data = []
    for m in raw_seed:
        if not _is_ngefilm_url(m.get("url", "")):
            continue
        sorted_srvs = _sort_servers_by_priority(m.get("servers") or [])
        if not sorted_srvs:
            continue
        m["servers"] = sorted_srvs
        m["embed_url"] = _pick_primary_embed_url(sorted_srvs, m.get("embed_url", ""))
        movies_data.append(m)

    if raw_seed:
        print(
            f"[i] Seed ngefilm valid: {len(movies_data)} item "
            f"(dibuang {len(raw_seed) - len(movies_data)} item non-ngefilm / AbyssPlayer)",
            flush=True,
        )

    movies_data = _deduplicate_movies(movies_data)
    movies_data = [m for m in movies_data if not _is_blocked_movie_item(m)]

    # Sinkron ulang TMDB untuk seed yang belum lengkap
    if _is_valid_tmdb_key():
        need_tmdb = [
            m
            for m in movies_data
            if m.get("title")
            and (
                not m.get("tmdb_checked")
                or m.get("rating") in ("", "0.0", "1.5", None)
                or "image.tmdb.org" not in m.get("poster", "")
            )
        ][:MAX_RETRY_TMDB_PER_RUN]
        if need_tmdb:
            def _refresh(item):
                p, b, r, ov, ok = fetch_tmdb_details(item.get("title", ""), item.get("year", ""), False)
                if r:
                    item["rating"] = r
                if p:
                    item["poster"] = p
                if b:
                    item["backdrop"] = b
                if not item.get("synopsis") and ov:
                    item["synopsis"] = ov
                item["tmdb_checked"] = bool(ok and p and r)
            with ThreadPoolExecutor(max_workers=6) as ex:
                list(ex.map(_refresh, need_tmdb))

    processed_keys = (
        {_canonical_movie_key(m.get("url")) for m in movies_data if m.get("url")}
        | set(_dead_cache.keys())
    )
    latest_keys_ordered = []
    new_added_total = 0
    sess = get_http_session()

    for bucket in SOURCE_BUCKETS:
        if new_added_total >= MAX_NEW_MOVIES_PER_RUN:
            break
        b_name = bucket["name"]
        b_quota = bucket["quota"]
        b_max_pages = bucket["max_pages"]
        b_min_year = bucket["min_year"]
        bucket_added = 0
        bucket_skipped = set()

        print(f"\n[bucket] {b_name} | target={b_quota if b_quota is not None else 'sisa'} | min_year={b_min_year or '-'}", flush=True)

        for base_url in bucket["urls"]:
            if new_added_total >= MAX_NEW_MOVIES_PER_RUN:
                break
            if b_quota is not None and bucket_added >= b_quota:
                break
            is_latest = base_url.rstrip("/") == SITE_HOME.rstrip("/")
            seen_in_cat = set()
            empty_pages = 0

            for page in range(START_PAGE, b_max_pages + 1):
                if new_added_total >= MAX_NEW_MOVIES_PER_RUN:
                    break
                if b_quota is not None and bucket_added >= b_quota:
                    break
                url = build_pagination_url(base_url, page)
                try:
                    res = sess.get(url, headers={"Referer": SITE_HOME}, timeout=(6, 12), allow_redirects=True)
                    links = _extract_movie_links_from_listing(res.text, res.url or url) if res.status_code == 200 else []
                    print(f"[dbg:{b_name}] p={page} status={res.status_code} links={len(links)} url={res.url}", flush=True)
                    if res.status_code == 404:
                        break
                    if res.status_code != 200:
                        continue
                    new_in_cat = [l for l in links if _canonical_movie_key(l) not in seen_in_cat]
                    if page > 1 and not new_in_cat:
                        break
                    seen_in_cat.update(_canonical_movie_key(l) for l in links)

                    if is_latest and page == 1:
                        for l in links:
                            k = _canonical_movie_key(l)
                            if k and k not in latest_keys_ordered:
                                latest_keys_ordered.append(k)

                    rem_global = MAX_NEW_MOVIES_PER_RUN - new_added_total
                    rem_bucket = rem_global if b_quota is None else min(rem_global, b_quota - bucket_added)
                    target_urls = [
                        l for l in links
                        if _canonical_movie_key(l) not in processed_keys
                        and _canonical_movie_key(l) not in bucket_skipped
                    ][:rem_bucket]

                    if not target_urls:
                        empty_pages += 1
                        if empty_pages >= MAX_EMPTY_PAGES_STOP:
                            break
                        continue

                    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
                        results = list(ex.map(lambda u: process_single_movie(u, min_year=b_min_year), target_urls))

                    added_here = 0
                    for req_url, item in zip(target_urls, results):
                        if not item:
                            bucket_skipped.add(_canonical_movie_key(req_url))
                            continue
                        k = _canonical_movie_key(item["url"])
                        if k in processed_keys:
                            continue
                        movies_data.insert(0, item)
                        processed_keys.add(k)
                        _dead_cache.pop(k, None)
                        new_added_total += 1
                        bucket_added += 1
                        added_here += 1

                    empty_pages = empty_pages + 1 if added_here == 0 else 0
                    if empty_pages >= MAX_EMPTY_PAGES_STOP:
                        break
                except Exception as e:
                    print(f"[-] Error halaman {page} ({url}): {e}", flush=True)
                time.sleep(random.uniform(0.3, 0.7))

        print(f"[bucket] {b_name} selesai -> baru: {bucket_added}", flush=True)

    movies_data = _deduplicate_movies(movies_data)
    if not movies_data:
        print("[!] Hasil kosong, pelem.json tidak ditimpa.", flush=True)
        return

    latest_set = set(latest_keys_ordered)
    playable_indo, playable_barat, playable_lain, playable_cam, unplayable = [], [], [], [], []

    for m in movies_data:
        genres = _clean_genres(m.get("genres") or [], fallback="Movie")
        if "Film Terbaru" in genres:
            genres.remove("Film Terbaru")
        if _is_indo_movie(m) and "Indonesia" not in genres:
            genres.append("Indonesia")
        m["genres"] = genres

        if not _is_item_playable(m):
            unplayable.append(m)
        elif "CAM" in genres:
            playable_cam.append(m)
        elif _is_indo_movie(m):
            playable_indo.append(m)
        elif _is_western_movie(m):
            playable_barat.append(m)
        else:
            playable_lain.append(m)

    def _sort_newest(items):
        return sorted(items, key=lambda x: (-_year_int(x), 0 if _canonical_movie_key(x.get("url")) in latest_set else 1))

    playable_indo = _sort_newest(playable_indo)
    playable_barat = _sort_newest(playable_barat)
    playable_lain = _sort_newest(playable_lain)
    playable_cam = _sort_newest(playable_cam)

    interleaved_top = _interleave_western_indo(playable_barat, playable_indo)
    for idx, m in enumerate(interleaved_top):
        if idx < TOP_FILM_TERBARU_LIMIT and (_year_int(m) == 0 or _year_int(m) >= 2024):
            if "Film Terbaru" not in m["genres"]:
                m["genres"].insert(0, "Film Terbaru")

    playable_movies = interleaved_top + playable_lain + playable_cam
    movies_data = playable_movies + unplayable

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(movies_data, f, ensure_ascii=False, separators=(",", ":"))
    with open(DEAD_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(_dead_cache, f, ensure_ascii=False, separators=(",", ":"))

    moren_c = sum(1 for m in playable_movies if (m.get("servers") or [{}])[0].get("name") == "Morencius")
    elapsed = time.time() - start_ts
    print(
        f"[i] Skip -> blokir India: {_skip_stats['blocked_region']} | "
        f"tahun<min: {_skip_stats['too_old_bucket']} | tanpa post_id: {_skip_stats['no_pid']} | "
        f"tanpa server: {_skip_stats['no_server']} | player mati: {_skip_stats['dead_player']} | "
        f"HTTP!=200: {_skip_stats['http_err']} | err: {_skip_stats['exc']}",
        flush=True,
    )
    print(
        f"\n[v] Selesai {elapsed:.1f}s | Baru: {new_added_total} | Total: {len(movies_data)} | "
        f"Siap Putar: {len(playable_movies)} (Indo: {len(playable_indo)}, Barat: {len(playable_barat)}, "
        f"Lain: {len(playable_lain)}, CAM: {len(playable_cam)}) | "
        f"Server Utama Morencius: {moren_c}",
        flush=True,
    )


if __name__ == "__main__":
    scrape_ngefilm()
