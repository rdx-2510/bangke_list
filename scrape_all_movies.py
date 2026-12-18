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

TMDB_API_KEY = os.getenv("TMDB_API_KEY")
OUTPUT_FILE = "pelem.json"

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
MAX_RESTORE_KOTAK_PER_RUN = 0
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
    r"streamtape|streamta\.pe|strtape|gdplayer|gdriveplayer|dood|voe|filemoon|mixdrop"
)

PROVIDER_PRIORITY = [
    "streamtape-1080",
    "streamtape-720",
    "streamtape-480",
    "gdriveplayer",
]

PROVIDER_LABELS = {
    "streamtape-1080": "Streamtape 1080p",
    "streamtape-720": "Streamtape 720p",
    "streamtape-480": "Streamtape 480p",
    "gdriveplayer": "GDPlayer",
}

_thread_local = threading.local()


def get_http_session() -> requests.Session:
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


def _is_vikingfile(srv: dict) -> bool:
    name = str(srv.get("name", "")).lower()
    url = str(srv.get("url", "")).lower()
    return "vikingfile" in url or "vikingfile" in name


def _is_gdplayer(srv: dict) -> bool:
    name = str(srv.get("name", "")).lower()
    url = str(srv.get("url", "")).lower()
    return "gdriveplayer" in url or "gdplayer" in url or name.startswith("gd")


def _is_streamtape(srv: dict) -> bool:
    name = str(srv.get("name", "")).lower()
    url = str(srv.get("url", "")).lower()
    return (
        "streamta.pe" in url
        or "streamtape" in url
        or "strtape" in url
        or "streamtape" in name
    )


def _is_hydrax_or_kotak(srv: dict) -> bool:
    name = str(srv.get("name", "")).lower()
    url = str(srv.get("url", "")).lower()
    return (
        "hydrax" in name
        or "kotakajaib" in name
        or "superplayer" in name
        or "kotakajaib" in url
        or "superplayer" in url
        or "hydrax" in url
        or bool(srv.get("from_kotakajaib"))
    )


def _is_valid_embed_url(url: str) -> bool:
    raw = str(url or "").strip()
    if not raw.startswith("http") or _is_ad_url(raw):
        return False
    low = raw.lower()
    if "vikingfile" in low or "pusatfilm21" in low:
        return False

    parsed = urlparse(raw)
    path = (parsed.path or "").strip("/").lower()
    query = (parsed.query or "").lower()

    if "streamta.pe" in low or "streamtape" in low or "strtape" in low:
        return "/e/" in path or "/v/" in path
    if "gdriveplayer" in low or "gdplayer" in low:
        return "embed" in path or "v=" in query or "id=" in query
    if "kotakajaib" in low or "superplayer" in low or "hydrax" in low:
        return "/embed/" in path or "v=" in query

    return bool(path)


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


def _sort_servers_by_priority(servers: list[dict]) -> list[dict]:
    filtered = [
        s for s in servers
        if not _is_vikingfile(s) and _is_valid_embed_url(s.get("url", ""))
    ]

    def rank_fn(srv):
        name = str(srv.get("name", "")).strip().lower()
        url = str(srv.get("url", "")).lower()

        if _is_streamtape(srv):
            if "1080" in name:
                return 0
            if "720" in name:
                return 1
            if "480" in name:
                return 2
            if "360" in name:
                return 3
            return 4

        if _is_gdplayer(srv):
            return 10

        if _is_hydrax_or_kotak(srv):
            return 90

        if "pusatfilm21.pw" in url:
            return 99

        return 50

    return sorted(filtered, key=rank_fn)


def _pick_primary_embed_url(servers: list[dict], fallback_embed: str = "") -> str:
    safe_servers = _sort_servers_by_priority(servers)
    for srv in safe_servers:
        u = str(srv.get("url", "")).strip()
        if _is_valid_embed_url(u):
            return u
    fb = _normalize_player_url(fallback_embed)
    return fb if _is_valid_embed_url(fb) else ""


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
    servers = _sort_servers_by_priority(item.get("servers") or [])
    if any(_is_streamtape(s) for s in servers):
        return 0
    if any(_is_gdplayer(s) for s in servers):
        return 1
    if servers:
        return 2
    return 9


def _deduplicate_movies(movies_data: list[dict]) -> list[dict]:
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
            elif new_rank == existing_rank and _is_valid_embed_url(item.get("embed_url", "")) and not _is_valid_embed_url(existing.get("embed_url", "")):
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
    if MAX_RESTORE_KOTAK_PER_RUN <= 0:
        return []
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
        raw_providers = [
            p for p in dict.fromkeys(re.findall(r'data-p="([^"]+)"', page_html))
            if p in PROVIDER_PRIORITY
        ]
        if not raw_providers:
            return []

        ordered_providers = [p for p in PROVIDER_PRIORITY if p in raw_providers]
        ajax_headers = {
            "Referer": clean_kotak_url,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        }

        resolved_servers = []
        seen_urls = set()

        for p in ordered_providers:
            api_url = f"https://kotakajaib.me/embed/{share}/source/{p}?t={quote(token)}"
            try:
                api_res = sess.get(api_url, headers=ajax_headers, timeout=8)
                if api_res.status_code == 200:
                    payload = api_res.json()
                    real_url = _normalize_player_url(payload.get("u", ""))
                    if _is_valid_embed_url(real_url) and real_url not in seen_urls:
                        seen_urls.add(real_url)
                        resolved_servers.append({
                            "name": PROVIDER_LABELS.get(p, p.replace("-", " ").title()),
                            "url": real_url,
                            "from_kotakajaib": True,
                        })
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
        poster_url = f"https://image.tmdb.org/t/p/w500{poster_path}" if poster_path else ""
        backdrop_path = result_item.get("backdrop_path")
        backdrop_url = f"https://image.tmdb.org/t/p/w780{backdrop_path}" if backdrop_path else ""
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
        if not _is_valid_embed_url(clean_url) or clean_url in seen_urls:
            continue
        seen_urls.add(clean_url)

        low_url = clean_url.lower()
        if "streamtape" in low_url or "streamta.pe" in low_url or "strtape" in low_url:
            servers.append({"name": "Streamtape", "url": clean_url})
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

        title_match = re.search(r'<meta property="og:title" content="([^"]+)"', res.text)
        if title_match:
            raw_title = title_match.group(1)
        else:
            h1_match = re.search(r"<h1[^>]*>(.+?)</h1>", decoded_text, re.DOTALL)
            raw_title = re.sub(r"<[^>]+>", "", h1_match.group(1)).strip() if h1_match else ""

        if not raw_title:
            slug_part = urlparse(final_movie_url).path.rstrip("/").split("/")[-1]
            slug_part = re.sub(r"-\d{4}$", "", slug_part)
            raw_title = slug_part.replace("-", " ").title() or "Unknown Title"

        year_match = re.search(r"\((\d{4})\)", raw_title)
        year = year_match.group(1) if year_match else ""
        if not year:
            slug_year = re.search(r"-(\d{4})(?:/|$)", urlparse(final_movie_url).path)
            if slug_year:
                year = slug_year.group(1)

        title = re.sub(
            r"(?i)(Nonton\s*Film|Nonton|Sub\s*Indo|Streaming|/.*PUSATFILM21|\(\d{4}\))",
            "",
            raw_title,
        ).strip()
        title = html.unescape(title)

        poster_match = re.search(r'<meta property="og:image" content="([^"]+)"', res.text)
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
            imdb_match = re.search(r"(?:imdb|IMDb)[^\d]{0,15}(\d+\.\d+)", decoded_text)
            if imdb_match and imdb_match.group(1) != "1.5":
                rating = imdb_match.group(1)

        genre_slugs = re.findall(
            r'href=[\'"](?:https?://[^\'"]+)?/genre/([a-zA-Z0-9-]+)/?[\'"]',
            decoded_text,
        )
        genres = [g.replace("-", " ").title() for g in set(genre_slugs)] if genre_slugs else ["Movie"]

        syn_match = re.search(
            r'<meta (?:property="og:description"|name="description") content="([^"]+)"',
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
            dir_match = re.search(r"disutradarai\s+(.+?)\s+dan\s+dibintangi", seo_text)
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


def _extract_movie_links_from_listing(html_text: str, page_url: str) -> list[str]:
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

        rel_links = re.findall(r"/(?:movie|tv|episode)/[a-zA-Z0-9._-]+/?", src_text)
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
        print(f"[✓] Membersihkan {before_dedup - len(movies_data)} entri duplikat lama.")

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
                            manual_category_by_key[m_key] = mm.get("category", "Film India Jadul")
                            manual_url_by_key[m_key] = m_url

                existing_keys = {_canonical_movie_key(m.get("url")) for m in movies_data}
                urls_to_scrape = [
                    manual_url_by_key[k]
                    for k in manual_category_by_key
                    if k not in existing_keys
                ]

                if urls_to_scrape:
                    with ThreadPoolExecutor(max_workers=6) as executor:
                        manual_results = list(executor.map(process_single_movie, urls_to_scrape))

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

    cleaned_count = 0
    for item in movies_data:
        raw_servers = item.get("servers") if isinstance(item.get("servers"), list) else []
        orig_len = len(raw_servers)
        cleaned_servers = []
        for s in raw_servers:
            s_url = _normalize_player_url(s.get("url", ""))
            if _is_valid_embed_url(s_url) and not _is_vikingfile(s):
                s = dict(s)
                s["url"] = s_url
                low_s = s_url.lower()
                if "streamtape" in low_s or "streamta.pe" in low_s:
                    if not str(s.get("name", "")).strip():
                        s["name"] = "Streamtape"
                cleaned_servers.append(s)
        sorted_servers = _sort_servers_by_priority(cleaned_servers)
        item["servers"] = sorted_servers
        if len(sorted_servers) != orig_len:
            cleaned_count += 1
        item["embed_url"] = _pick_primary_embed_url(sorted_servers, item.get("embed_url", ""))

    if cleaned_count > 0:
        print(f"[✓] Membersihkan/mengurutkan ulang server pada {cleaned_count} film lama.")

    for item in movies_data:
        current_poster = item.get("poster", "")
        if not current_poster or "pusatfilm21" in current_poster or "image.tmdb.org" not in current_poster:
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

    processed_keys = {_canonical_movie_key(item.get("url")) for item in movies_data if item.get("url")}
    latest_keys_ordered = []

    sess = get_http_session()

    for base_url in BASE_URLS:
        is_latest_source = "sort=latest" in base_url
        seen_in_category = set()
        consecutive_empty_pages = 0

        for page in range(START_PAGE, END_PAGE + 1):
            url = build_pagination_url(base_url, page)
            try:
                parsed_req = urlparse(url)
                ref_hdr = f"{parsed_req.scheme}://{parsed_req.netloc}/"
                res = sess.get(url, headers={"Referer": ref_hdr}, timeout=12, allow_redirects=True)
                if res.status_code == 404:
                    break
                if res.status_code != 200:
                    continue

                res.encoding = "utf-8"
                valid_links = _extract_movie_links_from_listing(res.text, res.url or url)
                new_links_in_cat = [l for l in valid_links if _canonical_movie_key(l) not in seen_in_category]
                if page > 1 and not new_links_in_cat:
                    break
                seen_in_category.update(_canonical_movie_key(l) for l in valid_links)

                if is_latest_source and page <= 2:
                    for l in valid_links:
                        l_key = _canonical_movie_key(l)
                        if l_key and l_key not in manual_category_by_key and l_key not in latest_keys_ordered:
                            latest_keys_ordered.append(l_key)

                target_urls = [l for l in valid_links if _canonical_movie_key(l) not in processed_keys]
                if not target_urls:
                    consecutive_empty_pages += 1
                    if not (is_latest_source and page < 2) and consecutive_empty_pages >= 1:
                        break
                else:
                    consecutive_empty_pages = 0
                    with ThreadPoolExecutor(max_workers=6) as executor:
                        results = list(executor.map(process_single_movie, target_urls))
                    for item in results:
                        if item:
                            item_key = _canonical_movie_key(item["url"])
                            if item_key in processed_keys:
                                continue
                            if item_key in manual_category_by_key:
                                cat = manual_category_by_key[item_key]
                                if cat not in item["genres"]:
                                    item["genres"].insert(0, cat)
                            elif is_latest_source and page <= 2 and "Film Terbaru" not in item["genres"]:
                                item["genres"].insert(0, "Film Terbaru")
                            movies_data.insert(0, item)
                            processed_keys.add(item_key)
            except Exception as e:
                print(f"[-] Error halaman {page}: {e}")
            time.sleep(random.uniform(0.6, 1.2))

    movies_data = _deduplicate_movies(movies_data)
    if not movies_data:
        print("[!] Hasil kosong, pelem.json tidak ditimpa.")
        return

    latest_key_set = set(latest_keys_ordered)
    movie_by_key = {_canonical_movie_key(m.get("url")): m for m in movies_data if m.get("url")}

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
    playable_movies = [m for m in movies_data if _is_valid_embed_url(m.get("embed_url", ""))]
    unplayable_movies = [m for m in movies_data if not _is_valid_embed_url(m.get("embed_url", ""))]
    movies_data = playable_movies + unplayable_movies

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(movies_data, f, ensure_ascii=False, separators=(",", ":"))

    elapsed = time.time() - start_ts
    print(
        f"\n[v] Selesai {elapsed:.1f}s | Total: {len(movies_data)} | "
        f"Siap Putar: {len(playable_movies)} | Kosong: {len(unplayable_movies)}"
    )


if __name__ == "__main__":
    scrape_pusatfilm()
