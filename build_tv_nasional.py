from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
import requests

SOURCES = [
    (
        "yositapjani",
        "https://raw.githubusercontent.com/yositapjani/iptv-indonesia/"
        "refs/heads/main/indonesia.m3u",
    ),
    (
        "iptv_org_id",
        "https://raw.githubusercontent.com/iptv-org/iptv/"
        "refs/heads/master/streams/id.m3u",
    ),
    (
        "iptv_org_denstv",
        "https://raw.githubusercontent.com/iptv-org/iptv/"
        "refs/heads/master/streams/id_denstv.m3u",
    ),
]

# URL raw playlist .m3u tambahan
EXTRA_M3U_SOURCES: list[tuple[str, str]] = [
    (
        "lokal_campur",
        "https://raw.githubusercontent.com/dhasap/dhanytv/main/dhanytv.m3u",
    ),
    (
        "lokal_ott",
        "https://raw.githubusercontent.com/dhasap/dhanytv/refs/heads/main/"
        "dhanytv-ott.m3u",
    ),
    (
        "iptv_putra",
        "https://raw.githubusercontent.com/rdx-2510/bangke_list/refs/heads/main/"
        "IPTV-PUTRA%20(SFILE.MOBI).m3u",
    ),
    (
        "iptv_indo_terbaru",
        "https://raw.githubusercontent.com/rdx-2510/bangke_list/refs/heads/main/"
        "IPTV%20INDO%20TERBARU%20(SFILE.MOBI).m3u",
    ),
    (
        "indihometv",
        "https://github.com/apistech/project/raw/refs/heads/main/IndihomeTV.m3u",
    ),
    (
        "rctiplus",
        "https://raw.githubusercontent.com/apistech/project/"
        "4179c7f84bb422c341def79579bd78b7646721d4/playlists/rctiplus.m3u",
    ),
]

# Opsional: tambahkan URL stream cadangan per slug jika sumber publik sedang kosong/mati
EXTRA_BACKUP_SERVERS: dict[str, list[dict]] = {
    # "transtv": [],
    # "trans7": [],
    # "sctv": [],
    # "rcti": [],
    # "mnctv": [],
    # "antv": [],
    # "indosiar": [],
    # "inews": [],
    # "bein_sports_1": [],
    # "bein_sports_2": [],
    # "bein_sports_3": [],
    # "spotv": [],
    # "soccer": [],
}

# Slug yang kandidat link-nya tetap diikutkan ke daftar server meski check_url dari runner gagal/tidak playable
FORCE_INCLUDE_SLUGS: set[str] = {
    "transtv",
    "trans7",
    "sctv",
    "indosiar",
    "bein_sports_1",
    "bein_sports_2",
    "bein_sports_3",
}

BLOCKED_URL_PATTERNS = [
    "renotv.my.id",
    "/db/block/",
    "pishow.tv",
    "karaa.web.id",
    "warningfm",
]

IPTV_ORG_CHANNELS_URL = "https://iptv-org.github.io/api/channels.json"
IPTV_ORG_LOGOS_URL = "https://iptv-org.github.io/api/logos.json"

TARGET_CHANNELS = [
    ("TRANSTV", "transtv", ["trans tv", "transtv"]),
    ("TRANS7", "trans7", ["trans7", "trans 7"]),
    ("TVONE", "tvone", ["tvone", "tv one"]),
    ("ANTV", "antv", ["antv", "antv hd", "antv+"]),
    ("SCTV", "sctv", ["sctv", "sctv hd", "sctv+", "surya citra televisi"]),
    ("RCTI", "rcti", ["rcti"]),
    (
        "MNCTV",
        "mnctv",
        ["mnctv", "mnctv hd", "mnc tv", "mnc tv hd", "mnc-tv", "mnc_tv", "mnc+"],
    ),
    ("GTV", "gtv", ["gtv", "global tv", "gtv+"]),
    ("CNN INDONESIA", "cnn_indonesia", ["cnn indonesia"]),
    ("TVRI SPORTS", "tvri_sports", ["tvri sport", "tvri sports"]),
    ("TVRI NASIONAL", "tvri_nasional", ["tvri nasional", "tvri"]),
    ("INDOSIAR", "indosiar", ["indosiar", "indosiar hd", "indosiar+"]),
    ("KOMPASTV", "kompastv", ["kompas tv", "kompastv"]),
    ("MOJI TV", "moji_tv", ["moji", "moji tv", "o channel", "ochannel"]),
    ("INEWS", "inews", ["inews", "i news", "i-news", "inews+"]),
    (
        "BEIN SPORTS 1",
        "bein_sports_1",
        ["bein sports 1", "bein sport 1", "bein 1", "bein1", "beinsport 1", "beinsports 1"],
    ),
    (
        "BEIN SPORTS 2",
        "bein_sports_2",
        ["bein sports 2", "bein sport 2", "bein 2", "bein2", "beinsport 2", "beinsports 2"],
    ),
    (
        "BEIN SPORTS 3",
        "bein_sports_3",
        ["bein sports 3", "bein sport 3", "bein 3", "bein3", "beinsport 3", "beinsports 3"],
    ),
    ("SPOTV", "spotv", ["spotv", "spotv hd", "spo tv", "spo"]),
    ("SOCCER", "soccer", ["soccer", "soccer hd"]),
]

MANUAL_LOGO_OVERRIDES: dict[str, str] = {
    # "tvone": "https://...",
    # "inews": "https://...",
}

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)

CHECK_TIMEOUT = 4.5
MAX_WORKERS = 10


def extract_attr(line: str, attr_name: str) -> str:
    pattern = re.compile(rf'{re.escape(attr_name)}="([^"]*)"', re.IGNORECASE)
    m = pattern.search(line)
    return m.group(1).strip() if m else ""


def parse_extinf_attrs(extinf_line: str):
    title = extinf_line.split(",", 1)[-1].strip()
    ref = extract_attr(extinf_line, "http-referrer") or extract_attr(
        extinf_line, "http-referrar"
    )
    ua = extract_attr(extinf_line, "http-user-agent")
    logo = extract_attr(extinf_line, "tvg-logo")
    return title, ref, ua, logo


def match_channel(raw_title: str, url: str):
    t = raw_title.lower()
    u = url.lower()
    combined = f"{t} {u}"

    if any(pat in combined for pat in BLOCKED_URL_PATTERNS):
        return None

    if "ugtv" in combined or "gunadarma" in combined:
        return None

    india_news_markers = [
        "telugu",
        "hyderabad",
        "andhra",
        "telangana",
        "ghmc",
        "kcr",
        "brs",
        "india",
        "tamil",
        "kannada",
        "malayalam",
        "inews telugu",
        "i news telugu",
    ]
    if re.search(r"\bi[\s\-_]?news\+?\b", combined):
        if any(m in combined for m in india_news_markers):
            return None
        return "INEWS"

    foreign_gtv_markers = [
        "korea",
        "korean",
        "worship",
        "church",
        "christian",
        "cgtn",
        "tvn",
        "arirang",
        "kbs",
        "mbc",
        "sbs",
    ]
    if re.search(r"\b(gtv\+?|global\s*tv)\b", combined):
        if any(m in combined for m in foreign_gtv_markers):
            return None
        return "GTV"

    if "tvri" in combined:
        if any(k in combined for k in ["sport", "sports", "sporthd"]):
            return "TVRI SPORTS"
        return "TVRI NASIONAL"

    if re.search(r"\bsctv\+?\b|surya\s+citra\s+televisi", combined):
        return "SCTV"
    if re.search(r"\bindosiar\+?\b", combined):
        return "INDOSIAR"

    if re.search(r"\bbein[\s\-_]?sport(?:s)?[\s\-_]?1\b|\bbein[\s\-_]?1\b", combined):
        return "BEIN SPORTS 1"
    if re.search(r"\bbein[\s\-_]?sport(?:s)?[\s\-_]?2\b|\bbein[\s\-_]?2\b", combined):
        return "BEIN SPORTS 2"
    if re.search(r"\bbein[\s\-_]?sport(?:s)?[\s\-_]?3\b|\bbein[\s\-_]?3\b", combined):
        return "BEIN SPORTS 3"

    if re.search(r"\bspo[\s\-_]?tv\b|\bspo\b", t):
        return "SPOTV"

    if re.search(r"\bsoccer\b", combined):
        return "SOCCER"

    for label, _, keywords in TARGET_CHANNELS:
        if label in (
            "TVRI SPORTS",
            "TVRI NASIONAL",
            "INEWS",
            "GTV",
            "SCTV",
            "INDOSIAR",
            "BEIN SPORTS 1",
            "BEIN SPORTS 2",
            "BEIN SPORTS 3",
            "SPOTV",
            "SOCCER",
        ):
            continue
        if any(kw in t for kw in keywords):
            return label

    return None


def is_regional_tvri(raw_title: str, url: str) -> bool:
    combined = f"{raw_title} {url}".lower()
    regional_markers = [
        "sumbar", "aceh", "bali", "babel", "jateng", "jatim", "jabar",
        "kaltim", "kalsel", "kalbar", "kalteng", "kaltara", "sulsel",
        "sulut", "sultra", "sulteng", "gorontalo", "maluku", "papua",
        "ntb", "ntt", "bengkulu", "jambi", "lampung", "riau", "kepri",
        "banten", "yogyakarta", "jogja", "kalimantan", "sulawesi", "sumatera",
    ]
    return any(m in combined for m in regional_markers)


def parse_m3u(text: str, source_name: str):
    candidates = []
    title = ""
    ua = ""
    ref = ""
    logo = ""
    has_drm = False
    license_key = ""

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#EXTINF:"):
            title, attr_ref, attr_ua, attr_logo = parse_extinf_attrs(s)
            ua = attr_ua
            ref = attr_ref
            logo = attr_logo
            has_drm = False
            license_key = ""
        elif s.startswith("#EXTVLCOPT:http-user-agent="):
            ua = s.split("=", 1)[1].strip()
        elif s.startswith("#EXTVLCOPT:http-referrer=") or s.startswith("#EXTVLCOPT:http-referrar="):
            ref = s.split("=", 1)[1].strip()
        elif s.startswith("#KODIPROP:"):
            kodi_val = s.split(":", 1)[1].strip()
            if kodi_val.lower().startswith("inputstream.adaptive.license_key="):
                license_key = kodi_val.split("=", 1)[1].strip()
                has_drm = True
            elif "license_type" in kodi_val.lower() or "drm" in kodi_val.lower():
                has_drm = True
        elif s.startswith("http"):
            label = match_channel(title, s)
            if label:
                candidates.append(
                    {
                        "label": label,
                        "raw_title": title,
                        "source": source_name,
                        "url": s,
                        "referer": ref,
                        "user_agent": ua or DEFAULT_UA,
                        "logo": logo,
                        "has_drm": has_drm,
                        "license_key": license_key,
                    }
                )
            title = ""
            ua = ""
            ref = ""
            logo = ""
            has_drm = False
            license_key = ""

    return candidates


def _channel_matches_slug(slug: str, keywords: list[str], names: list[str]) -> bool:
    combined = " ".join(names).lower()
    if not combined.strip():
        return False

    if slug == "tvri_sports":
        return "tvri" in combined and ("sport" in combined or "sports" in combined)
    if slug == "tvri_nasional":
        return "tvri" in combined and "sport" not in combined and "sports" not in combined
    if slug == "cnn_indonesia":
        return "cnn indonesia" in combined or combined.strip() == "cnn"
    if slug == "inews":
        return any(k in combined for k in ["inews", "i news", "i-news", "inews+"])
    if slug == "bein_sports_1":
        return bool(re.search(r"\bbein[\s\-_]?sport(?:s)?[\s\-_]?1\b|\bbein[\s\-_]?1\b", combined))
    if slug == "bein_sports_2":
        return bool(re.search(r"\bbein[\s\-_]?sport(?:s)?[\s\-_]?2\b|\bbein[\s\-_]?2\b", combined))
    if slug == "bein_sports_3":
        return bool(re.search(r"\bbein[\s\-_]?sport(?:s)?[\s\-_]?3\b|\bbein[\s\-_]?3\b", combined))
    if slug == "spotv":
        return bool(re.search(r"\bspo[\s\-_]?tv\b|\bspo\b", combined))
    if slug == "soccer":
        return bool(re.search(r"\bsoccer\b", combined))

    return any(kw in combined for kw in keywords)


def fetch_iptv_org_logos() -> dict:
    logo_map: dict[str, str] = {}
    try:
        ch_resp = requests.get(
            IPTV_ORG_CHANNELS_URL, headers={"User-Agent": DEFAULT_UA}, timeout=12
        )
        lg_resp = requests.get(
            IPTV_ORG_LOGOS_URL, headers={"User-Agent": DEFAULT_UA}, timeout=12
        )
        if ch_resp.status_code != 200 or lg_resp.status_code != 200:
            return logo_map

        channels_data = ch_resp.json()
        logos_data = lg_resp.json()

        id_channel_names: dict[str, list[str]] = {}
        fallback_channel_names: dict[str, list[str]] = {}

        for ch in channels_data:
            cid = ch.get("id", "")
            if not cid:
                continue
            names = [ch.get("name", "")] + (ch.get("alt_names") or [])
            clean_names = [n.strip().lower() for n in names if isinstance(n, str) and n.strip()]
            if not clean_names:
                continue

            if (ch.get("country") or "").upper() == "ID":
                id_channel_names[cid] = clean_names
            else:
                fallback_channel_names[cid] = clean_names

        logos_by_cid: dict[str, list[dict]] = {}
        for lg in logos_data:
            cid = lg.get("channel", "")
            url = (lg.get("url") or "").strip()
            if cid and url:
                logos_by_cid.setdefault(cid, []).append(lg)

        for _, slug, keywords in TARGET_CHANNELS:
            matched_cids = [
                cid for cid, names in id_channel_names.items()
                if _channel_matches_slug(slug, keywords, names)
            ]
            if not matched_cids:
                matched_cids = [
                    cid for cid, names in fallback_channel_names.items()
                    if _channel_matches_slug(slug, keywords, names)
                ]

            candidates: list[tuple[int, str]] = []
            for cid in matched_cids:
                for lg in logos_by_cid.get(cid, []):
                    fmt = (lg.get("format") or "").lower()
                    url = (lg.get("url") or "").strip()
                    if not url or fmt == "svg" or url.lower().endswith(".svg"):
                        continue

                    tags = " ".join([str(lg.get("tags") or ""), url]).lower()
                    score = 0
                    if "white" in tags or "light" in tags or "bright" in tags:
                        score -= 4
                    if "horizontal" in tags or "landscape" in tags:
                        score -= 1
                    if (lg.get("width") or 0) >= 200:
                        score -= 1
                    candidates.append((score, url))

            if candidates:
                candidates.sort(key=lambda x: x[0])
                logo_map[slug] = candidates[0][1]

    except Exception as e:
        print(f"[logo_api] Gagal ambil logo otomatis: {e}")

    return logo_map


def is_likely_playable_response(url: str, status: int, content_type: str, sample_text: str) -> bool:
    if status != 200:
        return False
    ct = (content_type or "").lower()
    u = (url or "").lower()
    txt = (sample_text or "").lstrip().lower()

    if not txt:
        return False

    if "text/html" in ct or txt.startswith("<!doctype html") or txt.startswith("<html"):
        return False

    is_playlist = ("mpegurl" in ct) or ("m3u8" in ct) or (".m3u8" in u)
    if is_playlist:
        return (
            "#extm3u" in txt
            or "#ext-x-stream-inf" in txt
            or "#ext-x-targetduration" in txt
            or "#EXTINF" in sample_text
            or "http" in txt
        )

    valid_stream_ct = (
        "mp2t",
        "video/",
        "audio/",
        "application/octet-stream",
        "dash+xml",
    )
    if any(k in ct for k in valid_stream_ct):
        return True

    if ".mpd" in u or ".ts" in u or ".flv" in u or ".mp4" in u:
        return True

    return "#extm3u" in txt or "#ext-x-stream-inf" in txt


def check_url(item: dict):
    headers = {"User-Agent": item["user_agent"]}
    if item["referer"]:
        headers["Referer"] = item["referer"]
        headers["Origin"] = item["referer"].rstrip("/")

    try:
        r = requests.get(item["url"], headers=headers, stream=True, timeout=CHECK_TIMEOUT)
        status = r.status_code
        ct = r.headers.get("Content-Type", "-")
        sample = ""
        try:
            chunk = next(r.iter_content(chunk_size=1024), b"")
            sample = chunk.decode("utf-8", errors="ignore")
        except Exception:
            sample = ""
        r.close()
        playable = is_likely_playable_response(item["url"], status, ct, sample)
        return status, ct, playable
    except Exception:
        return 0, "ERR", False


def check_urls_parallel(items: list[dict]) -> dict[str, tuple[int, str, bool]]:
    unique_items: dict[str, dict] = {}
    for item in items:
        url = item["url"]
        if url not in unique_items:
            unique_items[url] = item

    results: dict[str, tuple[int, str, bool]] = {}
    if not unique_items:
        return results

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_url = {
            executor.submit(check_url, item): url
            for url, item in unique_items.items()
        }
        for future in as_completed(future_to_url):
            url = future_to_url[future]
            try:
                results[url] = future.result()
            except Exception:
                results[url] = (0, "ERR", False)

    return results


def main():
    active_sources = list(SOURCES) + [
        (name.strip(), url.strip())
        for name, url in EXTRA_M3U_SOURCES
        if name and url and url.strip()
    ]

    all_items = []
    for src_name, src_url in active_sources:
        try:
            resp = requests.get(src_url, headers={"User-Agent": DEFAULT_UA}, timeout=12)
            print(f"[{src_name}] HTTP {resp.status_code}")
            if resp.status_code == 200:
                found = parse_m3u(resp.text, src_name)
                print(f"  -> Kandidat cocok: {len(found)}")
                all_items.extend(found)
        except Exception as e:
            print(f"[{src_name}] Gagal ambil: {e}")

    per_channel_raw: dict[str, list[dict]] = {}
    items_to_check: list[dict] = []

    for label, slug, _ in TARGET_CHANNELS:
        raw_list = [x for x in all_items if x["label"] == label]

        if label == "TVRI NASIONAL":
            non_reg = [x for x in raw_list if not is_regional_tvri(x["raw_title"], x["url"])]
            reg = [x for x in raw_list if is_regional_tvri(x["raw_title"], x["url"])]
            raw_list = non_reg if non_reg else reg

        for extra in EXTRA_BACKUP_SERVERS.get(slug, []):
            if extra.get("url"):
                raw_list.append(
                    {
                        "label": label,
                        "raw_title": extra.get("label") or label,
                        "source": extra.get("source") or "backup",
                        "url": extra["url"].strip(),
                        "referer": (extra.get("referer") or "").strip(),
                        "user_agent": (extra.get("user_agent") or DEFAULT_UA).strip(),
                        "logo": "",
                        "has_drm": bool(extra.get("drm", False)),
                        "license_key": (extra.get("license_key") or "").strip(),
                    }
                )

        per_channel_raw[slug] = raw_list
        items_to_check.extend(raw_list)

    url_check_map = check_urls_parallel(items_to_check)
    auto_logos = fetch_iptv_org_logos()
    total_target = len(TARGET_CHANNELS)
    print(f"[logo_api] Logo otomatis terpetakan: {len(auto_logos)}/{total_target} channel")

    output_channels = []
    print(f"\n=== Rekap {total_target} Channel TV Nasional & Olahraga ===")

    for label, slug, _ in TARGET_CHANNELS:
        raw_list = per_channel_raw.get(slug, [])
        seen_urls = set()
        active_servers = []
        forced_servers = []
        m3u_logo = ""

        for item in raw_list:
            if not m3u_logo and item.get("logo"):
                m3u_logo = item["logo"]

            if item["url"] in seen_urls:
                continue
            seen_urls.add(item["url"])

            status, ct, playable = url_check_map.get(item["url"], (0, "ERR", False))
            server_obj = {
                "label": f"{item['source']} ({status})",
                "url": item["url"],
                "referer": item["referer"],
                "user_agent": item["user_agent"],
                "drm": item["has_drm"],
                "license_key": item.get("license_key", ""),
                "http_status": status,
                "content_type": ct,
            }

            if playable:
                active_servers.append(server_obj)
            elif slug in FORCE_INCLUDE_SLUGS:
                forced_servers.append(server_obj)

        active_servers.sort(key=lambda s: (1 if s["drm"] else 0))
        servers_final = active_servers + forced_servers

        for idx, srv in enumerate(servers_final, start=1):
            srv["label"] = f"Server {idx} · {srv['label']}"

        api_logo = auto_logos.get(slug, "")
        override_logo = MANUAL_LOGO_OVERRIDES.get(slug, "").strip()
        final_logo = override_logo or api_logo or m3u_logo

        ch_status = "active" if servers_final else "needs_check"
        print(
            f"- {label:<14} | {ch_status:<11} | "
            f"200: {len(active_servers)} | srv: {len(servers_final)} | "
            f"logo: {'ya' if final_logo else 'kosong'}"
        )

        output_channels.append(
            {
                "id": slug,
                "name": label,
                "logo": final_logo,
                "status": ch_status,
                "servers": servers_final,
            }
        )

    out_path = os.environ.get("OUTPUT_JSON_PATH", "tv_nasional.json")
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output_channels, f, indent=2, ensure_ascii=False)

    print(f"\nSelesai! File tersimpan ke: {out_path}")


if __name__ == "__main__":
    main()
