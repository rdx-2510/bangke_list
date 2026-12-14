from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
import requests

SOURCES: list[tuple[str, str]] = []

# URL raw playlist .m3u tambahan
EXTRA_M3U_SOURCES: list[tuple[str, str]] = [
    (
        "rctiplus",
        "https://raw.githubusercontent.com/apistech/project/"
        "4179c7f84bb422c341def79579bd78b7646721d4/playlists/rctiplus.m3u",
    ),
    (
        "itz_play",
        "https://raw.githubusercontent.com/Fireredst/Itz-Play/refs/heads/main/Play.m3u8",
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
    # "spotv": [],
    # "soccer": [],
    # "bri_super_league": [],
}

# Slug yang kandidat link-nya tetap diikutkan ke daftar server meski check_url dari runner gagal/tidak playable
FORCE_INCLUDE_SLUGS: set[str] = {
    "transtv",
    "trans7",
    "sctv",
    "indosiar",
    "bri_super_league",
}

BLOCKED_URL_PATTERNS = [
    "renotv.my.id",
    "/db/block/",
    "pishow.tv",
    "karaa.web.id",
    "warningfm",
    "donasi",
    "saweria",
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
    ("SPOTV", "spotv", ["spotv", "spotv hd", "spo tv", "spo"]),
    ("SOCCER", "soccer", ["soccer", "soccer hd"]),
    (
        "BRI SUPER LEAGUE",
        "bri_super_league",
        ["bri super league", "super league", "bri liga 1"],
    ),
]

MANUAL_LOGO_OVERRIDES: dict[str, str] = {
    # "tvone": "https://...",
    # "inews": "https://...",
    "bri_super_league": "https://assets.football-logos.cc/logos/indonesia/512x512/indonesian-super-league.c6f22008.png",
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
    val = m.group(1).strip() if m else ""
    return "" if val.lower() in ("nan", "null", "none", "-") else val


def parse_extinf_attrs(extinf_line: str):
    title = extinf_line.split(",", 1)[-1].strip()
    ref = extract_attr(extinf_line, "http-referrer") or extract_attr(
        extinf_line, "http-referrar"
    )
    ua = extract_attr(extinf_line, "http-user-agent")
    logo = extract_attr(extinf_line, "tvg-logo")
    group = extract_attr(extinf_line, "group-title")
    return title, ref, ua, logo, group


def split_url_and_pipe_headers(raw_url: str) -> tuple[str, str, str]:
    """Pisahkan URL utama dari parameter setelah '|' (contoh: |User-Agent=...&Referer=...)."""
    if "|" not in raw_url:
        return raw_url.strip(), "", ""

    clean_url, param_str = raw_url.split("|", 1)
    pipe_ua = ""
    pipe_ref = ""

    for part in param_str.split("&"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip().lower()
        val = v.strip()
        if key == "user-agent":
            pipe_ua = val
        elif key in ("referer", "referrer"):
            pipe_ref = val

    return clean_url.strip(), pipe_ua, pipe_ref


def is_private_or_invalid_url(url: str) -> bool:
    u = url.lower()
    if not u.startswith(("http://", "https://")):
        return True
    if any(prefix in u for prefix in ("://192.168.", "://10.", "://127.", "://localhost")):
        return True
    return False


def match_channel(raw_title: str, url: str, group_title: str = ""):
    t = raw_title.lower()
    u = url.lower()
    g = group_title.lower()
    combined = f"{t} {u}"

    if not t.strip() and "football league indonesia" not in g:
        return None

    if any(pat in combined for pat in BLOCKED_URL_PATTERNS):
        return None

    if "ugtv" in combined or "gunadarma" in combined:
        return None

    if (
        re.search(r"\bbri\s*super\s*league\b|\bsuper\s*league\b|\bbri\s*liga\s*1\b", combined)
        or "football league indonesia" in g
    ):
        return "BRI SUPER LEAGUE"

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
        if "world" in combined:
            return None
        if any(k in combined for k in ["sport", "sports", "sporthd"]):
            return "TVRI SPORTS"
        return "TVRI NASIONAL"

    if re.search(r"\bsctv\+?\b|surya\s+citra\s+televisi", combined):
        return "SCTV"
    if re.search(r"\bindosiar\+?\b", combined):
        return "INDOSIAR"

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
            "SPOTV",
            "SOCCER",
            "BRI SUPER LEAGUE",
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
    group = ""
    has_drm = False
    license_key = ""
    seen_url_for_entry = False

    def reset_state():
        nonlocal title, ua, ref, logo, group, has_drm, license_key, seen_url_for_entry
        title = ""
        ua = ""
        ref = ""
        logo = ""
        group = ""
        has_drm = False
        license_key = ""
        seen_url_for_entry = False

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue

        if s.startswith("#EXTINF:"):
            # Jika sebelumnya sudah membaca URL dari entry lama, bersihkan header lama dulu
            if seen_url_for_entry:
                ua = ""
                ref = ""
                has_drm = False
                license_key = ""
                seen_url_for_entry = False

            title, attr_ref, attr_ua, attr_logo, group = parse_extinf_attrs(s)
            if attr_ua:
                ua = attr_ua
            if attr_ref:
                ref = attr_ref
            logo = attr_logo

        elif s.startswith("#EXTVLCOPT:"):
            if seen_url_for_entry:
                reset_state()
            opt = s.split(":", 1)[1].strip()
            if opt.lower().startswith("http-user-agent="):
                ua = opt.split("=", 1)[1].strip()
            elif opt.lower().startswith(("http-referrer=", "http-referrar=")):
                ref = opt.split("=", 1)[1].strip()

        elif s.startswith("#EXTHTTP:"):
            if seen_url_for_entry:
                reset_state()
            raw_json = s.split(":", 1)[1].strip()
            try:
                hdr_obj = json.loads(raw_json)
                if isinstance(hdr_obj, dict):
                    for k, v in hdr_obj.items():
                        kl = str(k).lower()
                        if kl == "user-agent" and str(v).strip():
                            ua = str(v).strip()
                        elif kl in ("referer", "referrer") and str(v).strip():
                            ref = str(v).strip()
            except Exception:
                pass

        elif s.startswith("#KODIPROP:"):
            if seen_url_for_entry:
                reset_state()
            kodi_val = s.split(":", 1)[1].strip()
            if kodi_val.lower().startswith("inputstream.adaptive.license_key="):
                license_key = kodi_val.split("=", 1)[1].strip()
                has_drm = True
            elif "license_type" in kodi_val.lower() or "drm" in kodi_val.lower():
                has_drm = True

        elif s.startswith("#"):
            # Komentar pembatas section di Play.m3u8 (misal ----RCTI+----) menandakan blok baru
            if seen_url_for_entry and not s.startswith("#EXT"):
                reset_state()

        elif s.startswith("http"):
            clean_url, pipe_ua, pipe_ref = split_url_and_pipe_headers(s)
            seen_url_for_entry = True

            if is_private_or_invalid_url(clean_url):
                continue

            final_ua = pipe_ua or ua or DEFAULT_UA
            final_ref = pipe_ref or ref

            label = match_channel(title, clean_url, group)
            if label:
                candidates.append(
                    {
                        "label": label,
                        "raw_title": title or label,
                        "source": source_name,
                        "url": clean_url,
                        "referer": final_ref,
                        "user_agent": final_ua,
                        "logo": logo,
                        "has_drm": has_drm,
                        "license_key": license_key,
                    }
                )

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
    if slug == "spotv":
        return bool(re.search(r"\bspo[\s\-_]?tv\b|\bspo\b", combined))
    if slug == "soccer":
        return bool(re.search(r"\bsoccer\b", combined))
    if slug == "bri_super_league":
        return any(k in combined for k in ["bri super league", "super league", "liga 1"])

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

    if ".mpd" in u or ".ts" in u or ".flv" in u or ".mp4" in u or "<mpd" in txt:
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
            f"- {label:<16} | {ch_status:<11} | "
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
