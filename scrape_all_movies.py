from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
import random
import re
import threading
import time
from urllib.parse import quote, urljoin, urlparse
import requests
from requests.adapters import HTTPAdapter

# === KONFIGURASI TMDB UNTUK POSTER, BACKDROP & RATING ASLI ===
TMDB_API_KEY = os.getenv("TMDB_API_KEY")
OUTPUT_FILE = "pelem.json"

# DAFTAR URL TARGET
BASE_URLS = [
    "https://new2.pusatfilm21info.com/movie?sort=latest",
    "https://new2.pusatfilm21info.com/movie?sort=latest&country=indonesia",
    "https://new2.pusatfilm21info.com/country/indonesia",
    "https://new2.pusatfilm21info.com/movie?sort=latest&genre=horror&country=indonesia",
    "https://new2.pusatfilm21info.com/movie",
    "https://new2.pusatfilm21info.com/series",
    "https://new2.pusatfilm21info.com/genre/action",
    "https://new2.pusatfilm21info.com/genre/horror",
    "https://new2.pusatfilm21info.com/genre/comedy",
    "https://new2.pusatfilm21info.com/network/netflix",
]

START_PAGE = 1
END_PAGE = 5
MAX_RESTORE_KOTAK_PER_RUN = 150
MAX_RETRY_TMDB_PER_RUN = 25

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
    "Referer": "https://new2.pusatfilm21info.com/",
}

AD_DOMAINS = [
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
]

PLAYER_DOMAINS_PATTERN = (
    r"kotakajaib|superplayer|streamtape|streamta\.pe|strtape|vikingfile|hydrax|gdplayer|gdriveplayer|dood|voe|filemoon|mixdrop"
)

# Urutan provider kotakajaib.me: Hydrax dulu, lalu Streamtape, lalu lainnya
PROVIDER_PRIORITY = [
    "hydrax",
    "superplayer",
    "streamtape-1080",
    "streamtape-720",
    "streamtape-480",
    "vikingfile-1080",
    "vikingfile-720",
    "vikingfile-480",
    "gdriveplayer",
]

PROVIDER_LABELS = {
    "streamtape-1080": "Streamtape 1080p",
    "streamtape-720": "Streamtape 720p",
    "streamtape-480": "Streamtape 480p",
    "hydrax": "Hydrax (SuperPlayer)",
    "superplayer": "Hydrax (SuperPlayer)",
    "vikingfile-1080": "VikingFile 1080p",
    "vikingfile-720": "VikingFile 720p",
    "vikingfile-480": "VikingFile 480p",
    "gdriveplayer": "GDPlayer",
}

_thread_local = threading.local()


def get_http_session() -> requests.Session:
    """Menggunakan Session per-thread dengan connection pooling (Keep-Alive)."""
    sess = getattr(_thread_local, "session", None)
    if sess is None:
        sess = requests.Session()
        adapter = HTTPAdapter(pool_connections=15, pool_maxsize=15, max_retries=1)
        sess.mount("http://", adapter)
        sess.mount("https://", adapter)
        sess.headers.update(HEADERS)
        _thread_local.session = sess
    return sess


def _canonical_movie_key(url: str) -> str:
    """Menghasilkan kunci unik berbasis path slug (/movie/judul-tahun) agar kebal rotasi domain."""
    raw = str(url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    path = re.sub(r"/+", "/", parsed.path).rstrip("/").lower()
    return path or raw.lower()


def _is_ad_url(url: str) -> bool:
    low = str(url or "").strip().lower()
    if not low.startswith("http"):
        return True
    return any(ad in low for ad in AD_DOMAINS)


def _normalize_player_url(raw_url: str) -> str:
    clean = str(raw_url or "").replace("\\/", "/").strip().rstrip("\\\"',;]}")
    if clean.startswith("//"):
        clean = "https:" + clean
    clean = re.sub(
        r"^https?://(?:www\.)?streamtape\.(?:net|com|to|xyz)/",
        "https://streamta.pe/",
        clean,
        flags=re.IGNORECASE,
    )
    return clean


def _is_hydrax_server(name: str, url: str) -> bool:
    n = str(name or "").lower()
    u = str(url or "").lower()
    return "hydrax" in n or "superplayer" in n or "hydrax" in u or "superplayer" in u


def _is_streamtape_server(name: str, url: str) -> bool:
    n = str(name or "").lower()
    u = str(url or "").lower()
    return (
        "streamta.pe" in u
        or "streamtape" in u
        or "strtape" in u
        or "streamtape" in n
    )


def _is_kotakajaib_server(name: str, url: str) -> bool:
    n = str(name or "").strip().lower()
    u = str(url or "").lower()
    return "kotakajaib.me" in u or "kotakajaib" in u or n == "kotakajaib"


def _sort_servers_by_priority(servers: list[dict]) -> list[dict]:
    """
    Urutan prioritas server:
    1. HYDRAX (termasuk yang di-resolve dari kotakajaib.me)
    2. STREAMTAPE (1080p -> 720p -> 480p -> lainnya)
    3. KOTAKAJAIB.ME
    4. Server cadangan lainnya
    """
    def rank_fn(srv):
        name = str(srv.get("name", "")).strip().lower()
        url = str(srv.get("url", "")).lower()

        if _is_hydrax_server(name, url):
            return 0

        if _is_streamtape_server(name, url):
            if "1080" in name:
                return 10
            if "720" in name:
                return 11
            if "480" in name:
                return 12
            return 13

        if _is_kotakajaib_server(name, url):
            return 20

        if "vikingfile" in url:
            return 30
        if "gdriveplayer" in url or "gdplayer" in url:
            return 99
        return 50

    return sorted(servers, key=rank_fn)


def _pick_primary_embed_url(servers: list[dict], fallback_embed: str = "") -> str:
    """Memilih embed_url utama: Hydrax -> Streamtape -> kotakajaib.me -> server pertama."""
    for srv in servers:
        u = str(srv.get("url", "")).strip()
        n = str(srv.get("name", "")).strip()
        if u.startswith("http") and _is_hydrax_server(n, u):
            return u
    for srv in servers:
        u = str(srv.get("url", "")).strip()
        n = str(srv.get("name", "")).strip()
        if u.startswith("http") and _is_streamtape_server(n, u):
            return u
    for srv in servers:
        u = str(srv.get("url", "")).strip()
        n = str(srv.get("name", "")).strip()
        if u.startswith("http") and _is_kotakajaib_server(n, u):
            return u
    if servers and str(servers[0].get("url", "")).startswith("http"):
        return str(servers[0]["url"]).strip()
    return _normalize_player_url(fallback_embed)


def _decode_script_payload(raw_text: str) -> str:
    text = str(raw_text or "")
    text = (
        text.replace("\\u0026", "&")
        .replace("\\u003d", "=")
        .replace("\\u002f", "/")
    )
    text = text.replace('\\"', '"').replace("\\/", "/")
    return html.unescape(text)


def _server_priority_rank(item: dict) -> int:
    embed = str(item.get("embed_url", "")).lower()
    servers = item.get("servers") or []
    all_blobs = [embed] + [
        f"{str(s.get('name', '')).lower()} {str(s.get('url', '')).lower()}"
        for s in servers
    ]
    joined = " ".join(all_blobs)
    if "hydrax" in joined or "superplayer" in joined:
        return 0
    if "streamtape" in joined or "streamta.pe" in joined or "strtape" in joined:
        return 1
    if "kotakajaib.me" in joined or "kotakajaib" in joined:
        return 2
    return 3


def _deduplicate_movies(movies_data: list[dict]) -> list[dict]:
    """Menghapus duplikat film berdasarkan canonical path URL sambil mempertahankan versi terbaik."""
    dedup_map = {}
    for item in movies_data:
        url = item.get("url", "")
        key = _canonical_movie_key(url)
        if not key:
            continue

        if key not in dedup_map:
            dedup_map[key] = item
        else:
            existing = dedup_map[key]
            existing_rank = _server_priority_rank(existing)
            new_rank = _server_priority_rank(item)

            has_india_jadul = "Film India Jadul" in existing.get(
                "genres", []
            ) or "Film India Jadul" in item.get("genres", [])

            chosen = existing
            if new_rank < existing_rank:
                chosen = item
            elif new_rank == existing_rank and bool(item.get("embed_url")) and not existing.get("embed_url"):
                chosen = item
            elif (
                new_rank == existing_rank
                and not existing.get("poster")
                and item.get("poster")
            ):
                chosen = item

            if has_india_jadul:
                genres = list(chosen.get("genres") or [])
                if "Film India Jadul" in genres:
                    genres.remove("Film India Jadul")
                genres.insert(0, "Film India Jadul")
                chosen["genres"] = genres

            dedup_map[key] = chosen

    return list(dedup_map.values())


def resolve_kotakajaib(
    kotak_url: str, referer: str = "https://new2.pusatfilm21info.com/"
) -> list[dict]:
    clean_kotak_url = _decode_script_payload(kotak_url).strip()
    if not clean_kotak_url.startswith("http"):
        return []

    sess = get_http_session()
    try:
        res = sess.get(clean_kotak_url, headers={"Referer": referer}, timeout=10)
        if res.status_code != 200:
            return []
        res.encoding = "utf-8"
        page_html = res.text

        share_m = re.search(r'data-share="([^"]+)"', page_html)
        token_m = re.search(r'data-token="([^"]+)"', page_html)
        if not share_m or not token_m:
            return []

        share = share_m.group(1)
        token = token_m.group(1)
        raw_providers = list(
            dict.fromkeys(re.findall(r'data-p="([^"]+)"', page_html))
        )
        if not raw_providers:
            return []

        ordered_providers = [p for p in PROVIDER_PRIORITY if p in raw_providers]
        for p in raw_providers:
            if p not in ordered_providers:
                ordered_providers.append(p)

        ajax_headers = {
            "Referer": clean_kotak_url,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        }

        resolved_servers = []
        seen_urls = set()

        for p in ordered_providers:
            api_url = (
                f"https://kotakajaib.me/embed/{share}/source/{p}?t={quote(token)}"
            )
            try:
                api_res = sess.get(api_url, headers=ajax_headers, timeout=8)
                if api_res.status_code == 200:
                    payload = api_res.json()
                    real_url = _normalize_player_url(payload.get("u", ""))
                    if (
                        real_url.startswith("http")
                        and not _is_ad_url(real_url)
                        and real_url not in seen_urls
                    ):
                        seen_urls.add(real_url)
                        label = PROVIDER_LABELS.get(p, p.replace("-", " ").title())
                        resolved_servers.append({"name": label, "url": real_url})
            except Exception:
                continue

        return resolved_servers
    except Exception:
        return []


def fetch_tmdb_details(title, year="", is_tv=False):
    if not TMDB_API_KEY or TMDB_API_KEY == "MASUKKAN_API_KEY_TMDB_KAMU_DISINI":
        return "", "", ""

    clean_title = re.sub(r"(?i)(Season \d+|Episode \d+)", "", title).strip()
    search_type = "tv" if is_tv else "movie"
    base_search_url = (
        f"https://api.themoviedb.org/3/search/{search_type}"
        f"?api_key={TMDB_API_KEY}&query={requests.utils.quote(clean_title)}"
    )

    url_with_year = base_search_url
    if year:
        year_param = "first_air_date_year" if is_tv else "primary_release_year"
        url_with_year += f"&{year_param}={year}"

    def extract_info(result_item):
        poster_path = result_item.get("poster_path")
        poster_url = (
            f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else ""
        )

        backdrop_path = result_item.get("backdrop_path")
        backdrop_url = (
            f"https://image.tmdb.org/t/p/w780{backdrop_path}"
            if backdrop_path
            else ""
        )

        vote_avg = result_item.get("vote_average")
        rating_str = ""
        try:
            if vote_avg is not None and float(vote_avg) > 0:
                rating_str = f"{float(vote_avg):.1f}"
        except Exception:
            pass
        return poster_url, backdrop_url, rating_str

    sess = get_http_session()
    try:
        res = sess.get(url_with_year, timeout=5)
        if res.status_code == 200:
            data = res.json()
            if data.get("results"):
                return extract_info(data["results"][0])

        if year:
            res_no_year = sess.get(base_search_url, timeout=5)
            if res_no_year.status_code == 200:
                data_no = res_no_year.json()
                if data_no.get("results"):
                    return extract_info(data_no["results"][0])

    except Exception:
        pass

    return "", "", ""


def _extract_servers_from_page(
    html_text: str, page_referer: str = "https://new2.pusatfilm21info.com/"
) -> list[dict]:
    decoded = _decode_script_payload(html_text)
    raw_candidates = []

    for src_text in (html_text, decoded):
        iframe_srcs = re.findall(
            r'<iframe[^>]+(?:src|data-src|data-lazy-src)=[\'"](https?://[^\'"]+)[\'"]',
            src_text,
            flags=re.IGNORECASE,
        )
        raw_candidates.extend(iframe_srcs)

    embed_matches = re.findall(
        rf'https?://[^\s\'"<>\\]*(?:{PLAYER_DOMAINS_PATTERN})[^\s\'"<>\\]*',
        decoded,
        flags=re.IGNORECASE,
    )
    raw_candidates.extend(embed_matches)

    servers = []
    seen_urls = set()

    for cand in raw_candidates:
        clean_url = _normalize_player_url(cand)
        if not clean_url.startswith("http") or _is_ad_url(clean_url):
            continue
        if clean_url in seen_urls:
            continue
        seen_urls.add(clean_url)

        low_url = clean_url.lower()
        if "kotakajaib" in low_url:
            servers.append({"name": "KotakAjaib", "url": clean_url})
            resolved = resolve_kotakajaib(clean_url, referer=page_referer)
            for srv in resolved:
                if srv["url"] not in seen_urls:
                    seen_urls.add(srv["url"])
                    servers.append(srv)
        elif "superplayer" in low_url or "hydrax" in low_url:
            servers.append({"name": "Hydrax (SuperPlayer)", "url": clean_url})
        elif "streamtape" in low_url or "streamta.pe" in low_url or "strtape" in low_url:
            servers.append({"name": "Streamtape", "url": clean_url})
        elif "vikingfile" in low_url:
            servers.append({"name": "VikingFile", "url": clean_url})
        elif "gdplayer" in low_url or "gdriveplayer" in low_url:
            servers.append({"name": "GDPlayer", "url": clean_url})
        else:
            servers.append({"name": f"Server {len(servers) + 1}", "url": clean_url})

    return _sort_servers_by_priority(servers)


def process_single_movie(movie_url):
    if not movie_url or not str(movie_url).startswith("http"):
        return None
    sess = get_http_session()
    try:
        parsed_init = urlparse(movie_url)
        ref_init = f"{parsed_init.scheme}://{parsed_init.netloc}/"

        res = sess.get(
            movie_url,
            headers={"Referer": ref_init},
            timeout=12,
            allow_redirects=True,
        )
        if res.status_code != 200:
            return None

        res.encoding = "utf-8"
        final_movie_url = res.url or movie_url
        parsed_final = urlparse(final_movie_url)
        site_origin = f"{parsed_final.scheme}://{parsed_final.netloc}/"

        decoded_text = _decode_script_payload(res.text)
        content_type = (
            "series"
            if "/tv/" in final_movie_url or "/episode/" in final_movie_url
            else "movie"
        )

        title_match = re.search(
            r'<meta property="og:title" content="([^"]+)"', res.text
        )
        if title_match:
            raw_title = title_match.group(1)
        else:
            h1_match = re.search(r"<h1[^>]*>(.+?)</h1>", decoded_text, re.DOTALL)
            raw_title = (
                re.sub(r"<[^>]+>", "", h1_match.group(1)).strip() if h1_match else ""
            )

        if not raw_title:
            slug_part = urlparse(final_movie_url).path.rstrip("/").split("/")[-1]
            slug_part = re.sub(r"-\d{4}$", "", slug_part)
            raw_title = slug_part.replace("-", " ").title() or "Unknown Title"

        year_match = re.search(r"\((\d{4})\)", raw_title)
        year = year_match.group(1) if year_match else ""
        if not year:
            slug_year = re.search(
                r"-(\d{4})(?:/|$)", urlparse(final_movie_url).path
            )
            if slug_year:
                year = slug_year.group(1)

        title = re.sub(
            r"(?i)(Nonton\s*Film|Nonton|Sub\s*Indo|Streaming|/.*PUSATFILM21|\(\d{4}\))",
            "",
            raw_title,
        ).strip()
        title = html.unescape(title)

        poster_match = re.search(
            r'<meta property="og:image" content="([^"]+)"', res.text
        )
        original_poster = poster_match.group(1) if poster_match else ""

        if not original_poster:
            tmdb_img_m = re.search(
                r'"posterUrl"\s*:\s*"(https://image\.tmdb\.org/[^"]+)"',
                decoded_text,
            )
            if tmdb_img_m:
                original_poster = tmdb_img_m.group(1)

        tmdb_poster, tmdb_backdrop, tmdb_rating = fetch_tmdb_details(
            title, year, content_type == "series"
        )
        final_poster = tmdb_poster if tmdb_poster else original_poster
        final_backdrop = tmdb_backdrop if tmdb_backdrop else final_poster

        rating = tmdb_rating if tmdb_rating else "0.0"
        if rating == "0.0":
            imdb_match = re.search(
                r"(?:imdb|IMDb)[^\d]{0,15}(\d+\.\d+)", decoded_text
            )
            if imdb_match and imdb_match.group(1) != "1.5":
                rating = imdb_match.group(1)

        genre_slugs = re.findall(
            r'href=[\'"](?:https?://[^\'"]+)?/genre/([a-zA-Z0-9-]+)/?[\'"]',
            decoded_text,
        )
        genres = (
            [g.replace("-", " ").title() for g in set(genre_slugs)]
            if genre_slugs
            else ["Movie"]
        )

        syn_match = re.search(
            r'<meta (?:property="og:description"|name="description")'
            r' content="([^"]+)"',
            res.text,
            re.IGNORECASE,
        )
        raw_synopsis = syn_match.group(1) if syn_match else ""
        synopsis = re.sub(
            r"(?i)Nonton\s+.*?(?:PUSATFILM21|subtitle Indonesia).*?(?:\.|$)",
            "",
            raw_synopsis,
        ).strip()
        synopsis = html.unescape(synopsis)

        country, cast, duration, director = "", "", "", ""
        seo_match = re.search(
            r"(Film\s+[^<]+?dari\s+[^<]+?disutradarai[^<]+)",
            decoded_text,
            re.IGNORECASE,
        )
        if seo_match:
            seo_text = seo_match.group(1)
            c_match = re.search(r"dari\s+([A-Z][a-zA-Z\s]+?)\s+ini", seo_text)
            if c_match:
                country = c_match.group(1).strip()
            dir_match = re.search(
                r"disutradarai\s+(.+?)\s+dan\s+dibintangi", seo_text
            )
            if dir_match:
                director = dir_match.group(1).strip()
            cast_match = re.search(r"dibintangi\s+(.+?)\.", seo_text)
            if cast_match:
                cast = cast_match.group(1).strip()

        dur_match = re.search(
            r"Durasi\s+(\d+\s*jam\s*\d*\s*menit|\d+\s*menit)",
            decoded_text,
            re.IGNORECASE,
        )
        if not dur_match:
            dur_match = re.search(r">\s*(\d+j\s*\d+m|\d+m)\s*<", decoded_text)
        if dur_match:
            duration = dur_match.group(1).strip()

        servers = _extract_servers_from_page(res.text, page_referer=site_origin)
        embed_url = _pick_primary_embed_url(servers)

        if servers or embed_url:
            status_poster = "TMDb" if tmdb_poster else "Web/Thumbnail"
            top_srv = servers[0]["name"] if servers else "-"
            print(
                f"[OK] Tersimpan: {title} | Utama: {top_srv} | Total Server:"
                f" {len(servers)} | Poster: {status_poster}"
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
                "tmdb_checked": True,
            }
    except Exception:
        pass
    return None


def build_pagination_url(base, page):
    if page == 1:
        return base
    if "?" in base:
        path, query = base.split("?", 1)
        return f"{path.rstrip('/')}/page/{page}/?{query}"
    return f"{base.rstrip('/')}/page/{page}/"


def _extract_movie_links_from_listing(
    html_text: str, page_url: str
) -> list[str]:
    decoded = _decode_script_payload(html_text)
    parsed_page = urlparse(page_url)
    base_origin = f"{parsed_page.scheme}://{parsed_page.netloc}"

    found_links = []
    for src_text in (html_text, decoded):
        abs_links = re.findall(
            r'https?://[^\s\'"<>\\]+/(?:movie|tv|episode)/[^\s\'"<>\\]+',
            src_text,
            flags=re.IGNORECASE,
        )
        found_links.extend(abs_links)

        rel_links = re.findall(
            r"/(?:movie|tv|episode)/[a-zA-Z0-9._-]+/?",
            src_text,
        )
        for rel in rel_links:
            found_links.append(urljoin(base_origin + "/", rel.lstrip("/")))

    cleaned = []
    seen_keys = set()
    for link in found_links:
        clean = str(link or "").strip().rstrip("\\\"',;]}")
        if not clean.startswith("http") or "/page/" in clean or _is_ad_url(clean):
            continue
        key = _canonical_movie_key(clean)
        if key and key not in seen_keys:
            seen_keys.add(key)
            cleaned.append(clean)
    return cleaned


def _restore_kotakajaib_fallback(movies_data: list[dict]) -> int:
    """
    Melengkapi link kotakajaib.me (dan provider di dalamnya seperti Hydrax/Streamtape)
    pada film-film lama yang belum memilikinya di pelem.json.
    """
    pending_items = []
    for item in movies_data:
        if not item.get("url") or item.get("kotak_no_embed"):
            continue
        has_kotak = "kotakajaib.me" in str(item.get("embed_url", "")).lower() or any(
            "kotakajaib.me" in str(s.get("url", "")).lower()
            for s in item.get("servers", [])
        )
        if not has_kotak:
            pending_items.append(item)

    targets = pending_items[:MAX_RESTORE_KOTAK_PER_RUN]
    if not targets:
        return 0

    print(
        f"[*] Melengkapi fallback KotakAjaib untuk {len(targets)}/{len(pending_items)} film..."
    )

    def restore_one(item):
        sess = get_http_session()
        m_url = item.get("url", "")
        try:
            parsed = urlparse(m_url)
            ref = f"{parsed.scheme}://{parsed.netloc}/"
            res = sess.get(
                m_url, headers={"Referer": ref}, timeout=12, allow_redirects=True
            )
            if res.status_code != 200:
                return False
            res.encoding = "utf-8"
            decoded = _decode_script_payload(res.text)
            m_kotak = re.search(
                r'https?://[^\s\'"<>\\]*kotakajaib\.me/embed/[^\s\'"<>\\]+',
                decoded,
                flags=re.IGNORECASE,
            )
            if m_kotak:
                kotak_url = _normalize_player_url(m_kotak.group(0))
                existing_servers = [
                    s
                    for s in item.get("servers", [])
                    if "kotakajaib.me" not in str(s.get("url", "")).lower()
                ]
                resolved_kotak = resolve_kotakajaib(kotak_url, referer=ref)
                new_servers = existing_servers + [{"name": "KotakAjaib", "url": kotak_url}] + resolved_kotak
                item["servers"] = _sort_servers_by_priority(new_servers)
                item["embed_url"] = _pick_primary_embed_url(
                    item["servers"], item.get("embed_url", "")
                )
                item.pop("kotak_checked", None)
                return True
            else:
                item["kotak_no_embed"] = True
        except Exception:
            pass
        return False

    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(restore_one, targets))

    restored = sum(1 for r in results if r)
    print(
        f"[✓] Berhasil melengkapi fallback KotakAjaib pada {restored}/{len(targets)} film!"
    )
    return restored


def scrape_pusatfilm():
    start_ts = time.time()
    movies_data = []
    if os.path.exists(OUTPUT_FILE):
        with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
            try:
                movies_data = json.load(f)
            except Exception:
                movies_data = []

    if not movies_data and os.path.exists("movies.json"):
        with open("movies.json", "r", encoding="utf-8") as f:
            try:
                movies_data = json.load(f)
            except Exception:
                movies_data = []

    movies_data = [m for m in movies_data if m.get("url")]

    before_dedup = len(movies_data)
    movies_data = _deduplicate_movies(movies_data)
    if len(movies_data) < before_dedup:
        print(
            f"[✓] Membersihkan {before_dedup - len(movies_data)} entri duplikat"
            f" lama (sisa {len(movies_data)} film unik)."
        )

    # === PROSES & SUNTIKKAN MANUAL DARI manual_movies.json ===
    manual_category_by_key = {}
    if os.path.exists("manual_movies.json"):
        try:
            with open("manual_movies.json", "r", encoding="utf-8") as mf:
                manual_movies = json.load(mf)
                manual_url_by_key = {}
                for mm in manual_movies:
                    m_url = (mm.get("url") or mm.get("stream_url") or "").strip()
                    if m_url.startswith("http") and not _is_ad_url(m_url):
                        m_key = _canonical_movie_key(m_url)
                        if m_key and m_key not in manual_category_by_key:
                            manual_category_by_key[m_key] = mm.get(
                                "category", "Film India Jadul"
                            )
                            manual_url_by_key[m_key] = m_url

                existing_keys = {_canonical_movie_key(m.get("url")) for m in movies_data}
                urls_to_scrape = [
                    manual_url_by_key[k]
                    for k in manual_category_by_key
                    if k not in existing_keys
                ]

                if urls_to_scrape:
                    print(
                        "[*] Mengambil poster TMDb & link player untuk"
                        f" {len(urls_to_scrape)} film dari manual_movies.json..."
                    )
                    with ThreadPoolExecutor(max_workers=6) as executor:
                        manual_results = list(
                            executor.map(process_single_movie, urls_to_scrape)
                        )

                    injected_count = 0
                    for item in manual_results:
                        if item:
                            m_key = _canonical_movie_key(item["url"])
                            if m_key in existing_keys:
                                continue
                            cat = manual_category_by_key.get(m_key, "Film India Jadul")
                            if cat not in item["genres"]:
                                item["genres"].insert(0, cat)
                            movies_data.append(item)
                            existing_keys.add(m_key)
                            injected_count += 1
                    print(
                        f"[✓] Berhasil menyuntikkan {injected_count} film lengkap dengan"
                        " poster & server dari manual_movies.json!"
                    )

                for m in movies_data:
                    m_key = _canonical_movie_key(m.get("url"))
                    if m_key in manual_category_by_key:
                        cat = manual_category_by_key[m_key]
                        if "genres" not in m or not isinstance(m["genres"], list):
                            m["genres"] = [cat]
                        elif cat not in m["genres"]:
                            m["genres"].insert(0, cat)
        except Exception as e:
            print(f"[!] Gagal memproses manual_movies.json: {e}")

    # === BERSIHKAN IKLAN & URUTKAN HYDRAX -> STREAMTAPE -> KOTAKAJAIB ===
    cleaned_count = 0
    for item in movies_data:
        if "servers" in item and isinstance(item["servers"], list):
            orig_len = len(item["servers"])
            cleaned_servers = []
            for s in item["servers"]:
                s_url = s.get("url", "")
                if not _is_ad_url(s_url):
                    s["url"] = _normalize_player_url(s_url)
                    low_s = s["url"].lower()
                    if "kotakajaib.me" in low_s:
                        s["name"] = "KotakAjaib"
                    elif "hydrax" in low_s or "superplayer" in low_s:
                        if not str(s.get("name", "")).strip():
                            s["name"] = "Hydrax (SuperPlayer)"
                    elif "streamtape" in low_s or "streamta.pe" in low_s:
                        if not str(s.get("name", "")).strip():
                            s["name"] = "Streamtape"
                    cleaned_servers.append(s)
            cleaned_servers = _sort_servers_by_priority(cleaned_servers)
            item["servers"] = cleaned_servers
            if len(item["servers"]) < orig_len:
                cleaned_count += 1
            item["embed_url"] = _pick_primary_embed_url(
                item["servers"], item.get("embed_url", "")
            )
        else:
            item["embed_url"] = _normalize_player_url(item.get("embed_url", ""))

    if cleaned_count > 0:
        print(f"[✓] Berhasil menyapu server iklan dari {cleaned_count} film lama!")

    # === LENGKAPI FALLBACK KOTAKAJAIB UNTUK FILM LAMA ===
    _restore_kotakajaib_fallback(movies_data)

    # === REFRESH TMDB HANYA UNTUK ITEM YANG BELUM PERNAH DICEK ===
    for item in movies_data:
        current_poster = item.get("poster", "")
        if (
            not current_poster
            or "pusatfilm21" in current_poster
            or "image.tmdb.org" not in current_poster
        ):
            item["poster"] = ""

    items_need_tmdb = [
        item
        for item in movies_data
        if item.get("title")
        and not item.get("tmdb_checked")
        and (
            not item.get("poster")
            or item.get("rating") in ("", "0.0", "1.5", None)
            or not item.get("backdrop")
            or "image.tmdb.org" not in item.get("backdrop", "")
        )
    ][:MAX_RETRY_TMDB_PER_RUN]

    if items_need_tmdb:
        print(
            f"[*] Memperbarui metadata TMDb untuk {len(items_need_tmdb)} film lama..."
        )

        def refresh_tmdb_item(item):
            poster, backdrop, rating = fetch_tmdb_details(
                item.get("title", ""),
                item.get("year", ""),
                item.get("type") == "series",
            )
            item["tmdb_checked"] = True
            if rating:
                item["rating"] = rating
            elif item.get("rating") == "1.5":
                item["rating"] = "0.0"
            if poster and not item.get("poster"):
                item["poster"] = poster
            if backdrop:
                item["backdrop"] = backdrop
            elif not item.get("backdrop"):
                item["backdrop"] = item.get("poster", "")

        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(refresh_tmdb_item, items_need_tmdb))

    processed_keys = {
        _canonical_movie_key(item.get("url"))
        for item in movies_data
        if item.get("url")
    }
    latest_keys_ordered = []

    print(
        f"\n[+] Memulai Scraping Cepat Multi-Kategori (Maks {END_PAGE}"
        " Halaman, Auto-Skip jika tidak ada film baru)..."
    )

    sess = get_http_session()

    for base_url in BASE_URLS:
        is_latest_source = "sort=latest" in base_url
        seen_in_category = set()
        consecutive_empty_pages = 0
        print("\n==================================================")
        print(f"[>] MEMASUKI KATEGORI: {base_url}")
        print("==================================================")

        for page in range(START_PAGE, END_PAGE + 1):
            url = build_pagination_url(base_url, page)
            print(f"[->] Memindai Halaman {page}: {url}")

            try:
                parsed_req = urlparse(url)
                ref_hdr = f"{parsed_req.scheme}://{parsed_req.netloc}/"
                res = sess.get(
                    url,
                    headers={"Referer": ref_hdr},
                    timeout=12,
                    allow_redirects=True,
                )

                if res.status_code == 404:
                    print(f"[!] Halaman {page} (404). Lanjut kategori berikutnya.")
                    break

                if res.status_code != 200:
                    print(f"[!] Status {res.status_code}. Lanjut...")
                    continue

                res.encoding = "utf-8"
                effective_url = res.url or url

                valid_links = _extract_movie_links_from_listing(res.text, effective_url)

                new_links_in_cat = [
                    l
                    for l in valid_links
                    if _canonical_movie_key(l) not in seen_in_category
                ]
                if page > 1 and not new_links_in_cat:
                    print(f"[*] Halaman {page} duplikat/habis. Lanjut kategori lain.")
                    break
                seen_in_category.update(_canonical_movie_key(l) for l in valid_links)

                if is_latest_source and page <= 2:
                    for l in valid_links:
                        l_key = _canonical_movie_key(l)
                        if (
                            l_key
                            and l_key not in manual_category_by_key
                            and l_key not in latest_keys_ordered
                        ):
                            latest_keys_ordered.append(l_key)

                target_urls = [
                    l
                    for l in valid_links
                    if _canonical_movie_key(l) not in processed_keys
                ]

                if not target_urls:
                    consecutive_empty_pages += 1
                    print(f"[*] Halaman {page} sudah ada semua di database.")
                    if not (is_latest_source and page < 2) and consecutive_empty_pages >= 1:
                        print("[*] Tidak ada judul baru lagi di kategori ini. Skip sisa halaman.")
                        break
                else:
                    consecutive_empty_pages = 0
                    print(f"[*] Memproses {len(target_urls)} film baru...")

                    with ThreadPoolExecutor(max_workers=6) as executor:
                        results = list(executor.map(process_single_movie, target_urls))

                    added = 0
                    for item in results:
                        if item:
                            item_key = _canonical_movie_key(item["url"])
                            if item_key in processed_keys:
                                continue
                            if item_key in manual_category_by_key:
                                cat = manual_category_by_key[item_key]
                                if cat not in item["genres"]:
                                    item["genres"].insert(0, cat)
                            elif is_latest_source and page <= 2:
                                if "Film Terbaru" not in item["genres"]:
                                    item["genres"].insert(0, "Film Terbaru")

                            movies_data.insert(0, item)
                            processed_keys.add(item_key)
                            added += 1

                    print(f"[+] Halaman {page} selesai (+{added} film baru).")

            except Exception as e:
                print(f"[-] Error halaman {page}: {e}")

            time.sleep(random.uniform(0.6, 1.2))

    # =========================================================================
    # PENGURUTAN TAMPILAN KATEGORI BANGKETV
    # =========================================================================
    movies_data = _deduplicate_movies(movies_data)
    latest_key_set = set(latest_keys_ordered)
    movie_by_key = {
        _canonical_movie_key(m.get("url")): m for m in movies_data if m.get("url")
    }

    film_terbaru = []
    seen_terbaru = set()

    for k in latest_keys_ordered:
        if k in movie_by_key and k not in manual_category_by_key:
            m = movie_by_key[k]
            genres = m.get("genres", [])
            if "Film Terbaru" in genres:
                genres.remove("Film Terbaru")
            genres.insert(0, "Film Terbaru")
            m["genres"] = genres
            film_terbaru.append(m)
            seen_terbaru.add(k)

    film_reguler = []
    film_india_jadul = []

    for m in movies_data:
        k = _canonical_movie_key(m.get("url"))
        if k in seen_terbaru:
            continue

        genres = m.get("genres", [])
        if "Film India Jadul" in genres or k in manual_category_by_key:
            if "Film India Jadul" in genres:
                genres.remove("Film India Jadul")
            genres.insert(0, "Film India Jadul")
            m["genres"] = genres
            film_india_jadul.append(m)
        else:
            if "Film Terbaru" in genres and k not in latest_key_set:
                genres.remove("Film Terbaru")
                if not genres:
                    genres = ["Movie"]
                m["genres"] = genres
            film_reguler.append(m)

    movies_data = film_terbaru + film_reguler + film_india_jadul

    playable_movies = [
        m for m in movies_data if str(m.get("embed_url", "")).startswith("http")
    ]
    unplayable_movies = [
        m
        for m in movies_data
        if not str(m.get("embed_url", "")).startswith("http")
    ]
    movies_data = playable_movies + unplayable_movies

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(movies_data, f, ensure_ascii=False, separators=(",", ":"))

    elapsed = time.time() - start_ts
    print(
        f"\n[v] MISI SELESAI dalam {elapsed:.1f} detik! Total: {len(movies_data)} film "
        f"(Siap Putar: {len(playable_movies)} | Kosong: {len(unplayable_movies)} | "
        f"Film Terbaru: {len(film_terbaru)} | Reguler: {len(film_reguler)} | "
        f"Film India Jadul: {len(film_india_jadul)})"
    )


if __name__ == "__main__":
    scrape_pusatfilm()
