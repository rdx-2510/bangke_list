from concurrent.futures import ThreadPoolExecutor
import html
import json
import os
import random
import re
import time
from urllib.parse import quote, urljoin, urlparse
import requests

# === KONFIGURASI TMDB UNTUK POSTER, BACKDROP & RATING ASLI ===
TMDB_API_KEY = os.getenv("TMDB_API_KEY")
OUTPUT_FILE = "pelem.json"

# DAFTAR URL TARGET
BASE_URLS = [
    "https://new1.pusatfilm21info.com/movie?sort=latest",
    "https://new1.pusatfilm21info.com/movie?sort=latest&country=indonesia",
    "https://new1.pusatfilm21info.com/movie?sort=latest&genre=horror&country=indonesia",
    "https://new1.pusatfilm21info.com/movie",
    "https://new1.pusatfilm21info.com/series",
    "https://new1.pusatfilm21info.com/genre/action",
    "https://new1.pusatfilm21info.com/genre/horror",
    "https://new1.pusatfilm21info.com/genre/comedy",
    "https://new1.pusatfilm21info.com/network/netflix",
]

START_PAGE = 1
END_PAGE = 10

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like"
        " Gecko) Chrome/122.0.0.0 Mobile Safari/537.36"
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

# Urutan prioritas server agar WebView langsung memuat player tercepat & bebas blokir
PROVIDER_PRIORITY = [
    "hydrax",
    "streamtape-720",
    "streamtape-1080",
    "streamtape-480",
    "gdriveplayer",
    "vikingfile-720",
    "vikingfile-1080",
    "vikingfile-480",
]

PROVIDER_LABELS = {
    "hydrax": "Hydrax (SuperPlayer)",
    "streamtape-1080": "Streamtape 1080p",
    "streamtape-720": "Streamtape 720p",
    "streamtape-480": "Streamtape 480p",
    "gdriveplayer": "GDPlayer",
    "vikingfile-1080": "VikingFile 1080p",
    "vikingfile-720": "VikingFile 720p",
    "vikingfile-480": "VikingFile 480p",
}


def _is_ad_url(url: str) -> bool:
    low = str(url or "").strip().lower()
    if not low.startswith("http"):
        return True
    return any(ad in low for ad in AD_DOMAINS)


def _normalize_player_url(raw_url: str) -> str:
    clean = str(raw_url or "").replace("\\/", "/").strip().rstrip("\\\"',;]}")
    if clean.startswith("//"):
        clean = "https:" + clean
    # Ganti domain streamtape utama ke mirror anti-blokir DNS Indonesia
    clean = re.sub(
        r"^https?://(?:www\.)?streamtape\.(?:net|com|to|xyz)/",
        "https://streamta.pe/",
        clean,
        flags=re.IGNORECASE,
    )
    return clean


def _decode_script_payload(raw_text: str) -> str:
    """Menormalkan escape JSON/React/Next payload agar URL embed & atribut terbaca bersih."""
    text = str(raw_text or "")
    text = (
        text.replace("\\u0026", "&")
        .replace("\\u003d", "=")
        .replace("\\u002f", "/")
    )
    text = text.replace('\\"', '"').replace("\\/", "/")
    return html.unescape(text)


def resolve_kotakajaib(
    kotak_url: str, referer: str = "https://new2.pusatfilm21info.com/"
) -> list[dict]:
    """
    Membongkar halaman embed kotakajaib.me untuk mengambil daftar URL mirror asli
    (SuperPlayer/Hydrax, Streamtape via streamta.pe, GDPlayer, VikingFile).
    """
    clean_kotak_url = _decode_script_payload(kotak_url).strip()
    if not clean_kotak_url.startswith("http"):
        return []

    sess = requests.Session()
    sess.headers.update({
        "User-Agent": HEADERS["User-Agent"],
        "Accept": (
            "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"
        ),
        "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
        "Referer": referer,
    })

    try:
        res = sess.get(clean_kotak_url, timeout=15)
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

        # Urutkan provider sesuai prioritas
        ordered_providers = [p for p in PROVIDER_PRIORITY if p in raw_providers]
        for p in raw_providers:
            if p not in ordered_providers:
                ordered_providers.append(p)

        sess.headers.update({
            "Referer": clean_kotak_url,
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/json, text/javascript, */*; q=0.01",
        })

        resolved_servers = []
        seen_urls = set()

        for p in ordered_providers:
            api_url = (
                f"https://kotakajaib.me/embed/{share}/source/{p}?t={quote(token)}"
            )
            try:
                api_res = sess.get(api_url, timeout=10)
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
    """
    Mencari poster (portrait), backdrop (landscape 16:9), & rating asli dari TMDb.
    Mengembalikan tuple: (poster_url, backdrop_url, rating_str)
    """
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

    try:
        res = requests.get(url_with_year, timeout=5)
        if res.status_code == 200:
            data = res.json()
            if data.get("results"):
                return extract_info(data["results"][0])

        if year:
            res_no_year = requests.get(base_search_url, timeout=5)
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
    """Mengekstrak URL embed/iframe dan otomatis membongkar kotakajaib.me menjadi server langsung."""
    decoded = _decode_script_payload(html_text)
    raw_candidates = []

    # 1. Tag <iframe src="..."> pada HTML maupun string yang sudah didekode
    for src_text in (html_text, decoded):
        iframe_srcs = re.findall(
            r'<iframe[^>]+(?:src|data-src|data-lazy-src)=[\'"](https?://[^\'"]+)[\'"]',
            src_text,
            flags=re.IGNORECASE,
        )
        raw_candidates.extend(iframe_srcs)

    # 2. URL embed langsung dari domain player yang dikenal (termasuk di dalam payload Next.js)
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
            # Bongkar seluruh server asli di balik kotakajaib.me
            resolved = resolve_kotakajaib(clean_url, referer=page_referer)
            if resolved:
                for srv in resolved:
                    if srv["url"] not in seen_urls:
                        seen_urls.add(srv["url"])
                        servers.append(srv)
            else:
                # Cadangan jika sementara gagal di-resolve
                servers.append({"name": "KotakAjaib", "url": clean_url})
        elif "superplayer" in low_url or "hydrax" in low_url:
            servers.append({"name": "Hydrax (SuperPlayer)", "url": clean_url})
        elif "streamtape" in low_url or "streamta.pe" in low_url:
            servers.append({"name": "Streamtape", "url": clean_url})
        elif "vikingfile" in low_url:
            servers.append({"name": "VikingFile", "url": clean_url})
        elif "gdplayer" in low_url or "gdriveplayer" in low_url:
            servers.append({"name": "GDPlayer", "url": clean_url})
        else:
            servers.append({"name": f"Server {len(servers) + 1}", "url": clean_url})

    return servers


def process_single_movie(movie_url):
    if not movie_url or not str(movie_url).startswith("http"):
        return None
    try:
        parsed_init = urlparse(movie_url)
        dyn_headers = dict(HEADERS)
        dyn_headers["Referer"] = f"{parsed_init.scheme}://{parsed_init.netloc}/"

        res = requests.get(
            movie_url, headers=dyn_headers, timeout=15, allow_redirects=True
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

        # Cek apakah poster dari payload Next.js memakai TMDB langsung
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

        # Prioritaskan rating dari TMDb; fallback ke IMDb di halaman web (abaikan rating widget 1.5)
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
        embed_url = servers[0]["url"] if servers else ""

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
            }
    except Exception:
        pass
    return None


def build_pagination_url(base, page):
    """
    Format pagination: menyisipkan /page/{page}/ sebelum query string (?)
    Contoh: .../movie?sort=latest -> .../movie/page/2/?sort=latest
    """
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
            r'https?://[^\s\'"<>\\]+pusatfilm21[^\s\'"<>\\]*/(?:movie|tv|episode)/[^\s\'"<>\\]+',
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
    seen = set()
    for link in found_links:
        clean = str(link or "").strip().rstrip("\\\"',;]}")
        if not clean.startswith("http") or "/page/" in clean or _is_ad_url(clean):
            continue
        if clean not in seen:
            seen.add(clean)
            cleaned.append(clean)
    return cleaned


def _migrate_old_kotakajaib_items(movies_data: list[dict]) -> int:
    """
    Memperbarui otomatis film-film lama di pelem.json yang masih memakai
    link kotakajaib.me agar langsung mendapat URL player aktif.
    """
    items_to_fix = [
        item
        for item in movies_data
        if "kotakajaib" in str(item.get("embed_url", "")).lower()
    ]
    if not items_to_fix:
        return 0

    print(
        f"[*] Membongkar ulang {len(items_to_fix)} film lama yang masih memakai"
        " kotakajaib.me..."
    )

    def fix_single_item(item):
        old_embed = item.get("embed_url", "")
        m_url = item.get("url", "")
        parsed = urlparse(m_url)
        ref = (
            f"{parsed.scheme}://{parsed.netloc}/"
            if parsed.scheme
            else "https://new2.pusatfilm21info.com/"
        )
        resolved = resolve_kotakajaib(old_embed, referer=ref)
        if resolved:
            item["servers"] = resolved
            item["embed_url"] = resolved[0]["url"]
            return True
        return False

    with ThreadPoolExecutor(max_workers=5) as executor:
        results = list(executor.map(fix_single_item, items_to_fix))

    fixed_count = sum(1 for r in results if r)
    print(
        f"[✓] Berhasil memperbarui {fixed_count}/{len(items_to_fix)} film lama ke"
        " server player aktif!"
    )
    return fixed_count


def scrape_pusatfilm():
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

    # === PROSES & SUNTIKKAN MANUAL DARI manual_movies.json ===
    manual_category_map = {}
    if os.path.exists("manual_movies.json"):
        try:
            with open("manual_movies.json", "r", encoding="utf-8") as mf:
                manual_movies = json.load(mf)
                for mm in manual_movies:
                    m_url = (mm.get("url") or mm.get("stream_url") or "").strip()
                    if m_url.startswith("http") and not _is_ad_url(m_url):
                        manual_category_map[m_url] = mm.get("category", "Film India Jadul")

                existing_urls = {m.get("url") for m in movies_data}
                urls_to_scrape = [
                    u for u in manual_category_map if u not in existing_urls
                ]

                if urls_to_scrape:
                    print(
                        "[*] Mengambil poster TMDb & link player untuk"
                        f" {len(urls_to_scrape)} film dari manual_movies.json..."
                    )
                    with ThreadPoolExecutor(max_workers=5) as executor:
                        manual_results = list(
                            executor.map(process_single_movie, urls_to_scrape)
                        )

                    injected_count = 0
                    for item in manual_results:
                        if item:
                            cat = manual_category_map.get(item["url"], "Film India Jadul")
                            if cat not in item["genres"]:
                                item["genres"].insert(0, cat)
                            movies_data.append(item)
                            injected_count += 1
                    print(
                        f"[✓] Berhasil menyuntikkan {injected_count} film lengkap dengan"
                        " poster & server dari manual_movies.json!"
                    )

                for m in movies_data:
                    u = m.get("url")
                    if u in manual_category_map:
                        cat = manual_category_map[u]
                        if "genres" not in m or not isinstance(m["genres"], list):
                            m["genres"] = [cat]
                        elif cat not in m["genres"]:
                            m["genres"].insert(0, cat)
        except Exception as e:
            print(f"[!] Gagal memproses manual_movies.json: {e}")

    print("[*] Memeriksa & membersihkan server iklan dari data lama...")
    cleaned_count = 0
    for item in movies_data:
        if "servers" in item and isinstance(item["servers"], list):
            orig_len = len(item["servers"])
            cleaned_servers = []
            for s in item["servers"]:
                s_url = s.get("url", "")
                if not _is_ad_url(s_url):
                    s["url"] = _normalize_player_url(s_url)
                    cleaned_servers.append(s)
            item["servers"] = cleaned_servers
            if len(item["servers"]) < orig_len:
                cleaned_count += 1
            if item["servers"]:
                item["embed_url"] = item["servers"][0]["url"]
            else:
                item["embed_url"] = _normalize_player_url(item.get("embed_url", ""))

    if cleaned_count > 0:
        print(f"[✓] Berhasil menyapu server iklan dari {cleaned_count} film lama!")

    # === PERBAIKI FILM LAMA YANG MASIH MENGGUNAKAN KOTAKAJAIB.ME ===
    migrated_count = _migrate_old_kotakajaib_items(movies_data)
    if migrated_count > 0:
        with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
            json.dump(movies_data, f, ensure_ascii=False, separators=(",", ":"))

    print(
        "[*] Memeriksa & mereset poster lama agar diperbarui otomatis ke TMDb..."
    )
    for item in movies_data:
        current_poster = item.get("poster", "")
        if (
            not current_poster
            or "pusatfilm21" in current_poster
            or "image.tmdb.org" not in current_poster
        ):
            item["poster"] = ""

    # Perbarui rating, poster, & backdrop film lama lewat TMDb API
    items_need_tmdb = [
        item
        for item in movies_data
        if item.get("title")
        and (
            item.get("rating") in ("", "0.0", "1.5", None)
            or not item.get("backdrop")
            or "image.tmdb.org" not in item.get("backdrop", "")
        )
    ]
    if items_need_tmdb:
        print(
            f"[*] Memperbarui rating & backdrop TMDb untuk {len(items_need_tmdb)}"
            " film lama..."
        )

        def refresh_tmdb_item(item):
            poster, backdrop, rating = fetch_tmdb_details(
                item.get("title", ""),
                item.get("year", ""),
                item.get("type") == "series",
            )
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
        print("[✓] Pembaruan rating & backdrop film lama selesai.")

    processed_urls = {item.get("url") for item in movies_data if item.get("url")}
    latest_urls_ordered = []

    force_check_urls = [
        item["url"]
        for item in movies_data
        if item.get("url") and not item.get("poster")
    ]
    if force_check_urls:
        print(
            f"[*] Mencoba memperbarui {len(force_check_urls)} poster yang masih"
            " kosong..."
        )
        with ThreadPoolExecutor(max_workers=5) as executor:
            poster_results = list(executor.map(process_single_movie, force_check_urls))
        updated_posters = 0
        for item in poster_results:
            if item and item.get("poster"):
                existing_idx = next(
                    (
                        i
                        for i, m in enumerate(movies_data)
                        if m.get("url") == item["url"]
                    ),
                    -1,
                )
                if existing_idx != -1:
                    movies_data[existing_idx] = item
                    updated_posters += 1
        print(
            f"[✓] Pembaruan poster selesai ({updated_posters} poster diperbarui)."
        )

    print(
        f"\n[+] Memulai Scraping Multi-Kategori (Maks {END_PAGE}"
        " Halaman/Kategori)..."
    )

    for base_url in BASE_URLS:
        is_latest_source = "sort=latest" in base_url
        seen_in_category = set()
        print("\n==================================================")
        print(f"[>] MEMASUKI KATEGORI: {base_url}")
        print("==================================================")

        for page in range(START_PAGE, END_PAGE + 1):
            url = build_pagination_url(base_url, page)
            print(f"\n[->] Memindai Halaman {page}: {url}")

            try:
                parsed_req = urlparse(url)
                step_headers = dict(HEADERS)
                step_headers["Referer"] = f"{parsed_req.scheme}://{parsed_req.netloc}/"
                res = requests.get(
                    url, headers=step_headers, timeout=15, allow_redirects=True
                )

                if res.status_code == 404:
                    print(
                        f"[!] Halaman {page} tidak ditemukan (404). Kategori ini sudah"
                        " habis ditelusuri."
                    )
                    break

                if res.status_code != 200:
                    print(
                        f"[!] Gagal dimuat (Status: {res.status_code}). Lanjut halaman"
                        " berikutnya..."
                    )
                    continue

                res.encoding = "utf-8"
                effective_url = res.url or url
                if effective_url != url:
                    print(f"  [i] Redirect ke: {effective_url}")

                valid_links = _extract_movie_links_from_listing(res.text, effective_url)

                new_links_in_cat = [
                    l for l in valid_links if l not in seen_in_category
                ]
                if page > 1 and not new_links_in_cat:
                    print(
                        f"[*] Halaman {page} tidak memuat judul baru (batas"
                        " halaman/infinite scroll). Lanjut kategori berikutnya."
                    )
                    break
                seen_in_category.update(valid_links)

                if is_latest_source and page <= 3:
                    for l in valid_links:
                        if l not in manual_category_map and l not in latest_urls_ordered:
                            latest_urls_ordered.append(l)

                target_urls = [l for l in valid_links if l not in processed_urls]

                if not target_urls:
                    print(f"[*] Semua film di halaman {page} sudah ada di database.")
                else:
                    print(f"[*] Memproses {len(target_urls)} film baru...")

                    with ThreadPoolExecutor(max_workers=5) as executor:
                        results = list(executor.map(process_single_movie, target_urls))

                    added = 0
                    for item in results:
                        if item:
                            if item["url"] in manual_category_map:
                                cat = manual_category_map[item["url"]]
                                if cat not in item["genres"]:
                                    item["genres"].insert(0, cat)
                            elif is_latest_source and page <= 3:
                                if "Film Terbaru" not in item["genres"]:
                                    item["genres"].insert(0, "Film Terbaru")

                            movies_data.insert(0, item)
                            processed_urls.add(item["url"])
                            added += 1

                    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                        json.dump(
                            movies_data,
                            f,
                            ensure_ascii=False,
                            separators=(",", ":"),
                        )

                    print(f"[+] Halaman {page} selesai. Menambahkan {added} film baru.")

            except Exception as e:
                print(f"[-] Error saat memproses halaman {page}: {e}")

            delay = random.uniform(1.5, 3.0)
            print(f"[*] Jeda aman {delay:.2f} detik agar tidak diblokir...")
            time.sleep(delay)

    # =========================================================================
    # PENGURUTAN TAMPILAN KATEGORI BANGKETV
    # =========================================================================
    print(
        "\n[*] Mengatur urutan tampilan: Film Terbaru di atas, Film India Jadul di"
        " bawah..."
    )
    latest_url_set = set(latest_urls_ordered)
    movie_by_url = {m.get("url"): m for m in movies_data if m.get("url")}

    film_terbaru = []
    seen_terbaru = set()

    for u in latest_urls_ordered:
        if u in movie_by_url and u not in manual_category_map:
            m = movie_by_url[u]
            genres = m.get("genres", [])
            if "Film Terbaru" in genres:
                genres.remove("Film Terbaru")
            genres.insert(0, "Film Terbaru")
            m["genres"] = genres
            film_terbaru.append(m)
            seen_terbaru.add(u)

    film_reguler = []
    film_india_jadul = []

    for m in movies_data:
        u = m.get("url")
        if u in seen_terbaru:
            continue

        genres = m.get("genres", [])
        if "Film India Jadul" in genres or u in manual_category_map:
            if "Film India Jadul" in genres:
                genres.remove("Film India Jadul")
            genres.insert(0, "Film India Jadul")
            m["genres"] = genres
            film_india_jadul.append(m)
        else:
            if "Film Terbaru" in genres and u not in latest_url_set:
                genres.remove("Film Terbaru")
                if not genres:
                    genres = ["Movie"]
                m["genres"] = genres
            film_reguler.append(m)

    movies_data = film_terbaru + film_reguler + film_india_jadul

    # Geser film yang belum punya mirror aktif (masih kotakajaib.me atau kosong) ke paling bawah
    playable_movies = [
        m
        for m in movies_data
        if m.get("embed_url")
        and "kotakajaib.me" not in m.get("embed_url", "").lower()
    ]
    unplayable_movies = [
        m
        for m in movies_data
        if not m.get("embed_url")
        or "kotakajaib.me" in m.get("embed_url", "").lower()
    ]
    movies_data = playable_movies + unplayable_movies

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(movies_data, f, ensure_ascii=False, separators=(",", ":"))

    print(
        f"\n[v] MISI SELESAI! Total: {len(movies_data)} film "
        f"(Siap Putar: {len(playable_movies)} | Belum Ada Mirror: {len(unplayable_movies)} | "
        f"Film Terbaru: {len(film_terbaru)} | Reguler: {len(film_reguler)} | "
        f"Film India Jadul: {len(film_india_jadul)})"
    )


if __name__ == "__main__":
    scrape_pusatfilm()
