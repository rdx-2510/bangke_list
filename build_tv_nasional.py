from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
from urllib.parse import unquote, urlsplit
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
    # "rcti": [],
    # "bri_super_league": [],
}

# Filter & urutan server terverifikasi berdasarkan hasil pengujian langsung di APK.
# Channel yang tidak ada di dict ini (misal: rcti, bri_super_league, tvri, cnn, soccer)
# akan tetap mengambil semua kandidat aktif seperti biasa.
CURATED_CHANNEL_PATTERNS: dict[str, list[str]] = {
    "transtv": [
        "live.cnnindonesia.com/transtv/",
    ],
    "trans7": [
        "live.cnnindonesia.com/trans7/",
    ],
    "tvone": [
        "dens.tv/h/h40/",
        "nextgenz.my.id/event/pidio/play.mpd?id=783",
    ],
    "antv": [
        "nextgenz.my.id/event/pidio/play.mpd?id=782",
    ],
    "sctv": [
        "nextgenz.my.id/event/pidio/play.mpd?id=204",
    ],
    "mnctv": [
        "linier-mnctv.rctiplus.id/",
    ],
    "gtv": [
        "linier-gtv.rctiplus.id/",
    ],
    "indosiar": [
        "nextgenz.my.id/event/pidio/play.mpd?id=205",
    ],
    "kompastv": [
        "dens.tv/s/s104/",
    ],
    "moji_tv": [
        "dens.tv/h/h207/",
        "tvratu.my.id/nissa/index.mpd?id=206",
        "013tv.com:8080/F33848/cbd9779b/298550",
    ],
    "inews": [
        "linier-inews.rctiplus.id/",
    ],
}

# Fallback otomatis jika salah satu server terverifikasi di atas sementara hilang dari M3U sumber
CURATED_FALLBACK_SERVERS: dict[str, list[dict]] = {
    "transtv": [
        {
            "source": "itz_play",
            "url": "https://live.cnnindonesia.com/transtv/smil:transtv/chunklist_w26855752598_b744100_sleng.m3u8",
            "referer": "https://20.detik.com/",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36",
            "drm": False,
            "license_key": "",
        }
    ],
    "trans7": [
        {
            "source": "itz_play",
            "url": "https://live.cnnindonesia.com/trans7/smil:trans7/chunklist_w26855752592_b744100_sleng.m3u8",
            "referer": "https://20.detik.com/",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36",
            "drm": False,
            "license_key": "",
        }
    ],
    "tvone": [
        {
            "source": "itz_play",
            "url": "https://op-flashcon-digdayahd-1.dens.tv/h/h40/01.m3u8",
            "referer": "",
            "user_agent": "ExoPlayerDemo/2.15.1 (Linux; Android 13) ExoPlayerLib/2.15.1",
            "drm": False,
            "license_key": "",
        },
        {
            "source": "itz_play",
            "url": "https://nextgenz.my.id/event/pidio/play.mpd?id=783&type=dash",
            "referer": "",
            "user_agent": "VidioPlayer/6.41.11",
            "drm": True,
            "license_key": "https://nextgenz.my.id/event/pidio/play.mpd?id=783&type=drm",
        },
    ],
    "antv": [
        {
            "source": "itz_play",
            "url": "https://nextgenz.my.id/event/pidio/play.mpd?id=782&type=dash",
            "referer": "",
            "user_agent": "VidioPlayer/6.41.11",
            "drm": True,
            "license_key": "https://nextgenz.my.id/event/pidio/play.mpd?id=782&type=drm",
        }
    ],
    "sctv": [
        {
            "source": "itz_play",
            "url": "https://nextgenz.my.id/event/pidio/play.mpd?id=204&type=dash",
            "referer": "https://www.vidio.com/",
            "user_agent": "VidioPlayer/6.31.6",
            "drm": False,
            "license_key": "",
        }
    ],
    "indosiar": [
        {
            "source": "itz_play",
            "url": "https://nextgenz.my.id/event/pidio/play.mpd?id=205&type=dash",
            "referer": "https://www.vidio.com/",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/97.0.4692.99 Safari/537.36",
            "drm": False,
            "license_key": "",
        }
    ],
    "kompastv": [
        {
            "source": "itz_play",
            "url": "https://op-flashcon-digdayahd-1.dens.tv/s/s104/index.m3u8",
            "referer": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:101.0) Gecko/20100101 Firefox/101.0",
            "drm": False,
            "license_key": "",
        }
    ],
    "moji_tv": [
        {
            "source": "itz_play",
            "url": "https://op-flashcon-digdayahd-1.dens.tv/h/h207/02.m3u8",
            "referer": "",
            "user_agent": "ExoPlayerDemo/2.15.1 (Linux; Android 13) ExoPlayerLib/2.15.1",
            "drm": False,
            "license_key": "",
        },
        {
            "source": "itz_play",
            "url": "http://tvratu.my.id/nissa/index.mpd?id=206&type=dash",
            "referer": "http://www.vidio.com/",
            "user_agent": "VidioPlayer/6.31.6",
            "drm": False,
            "license_key": "",
        },
        {
            "source": "itz_play",
            "url": "http://013tv.com:8080/F33848/cbd9779b/298550",
            "referer": "",
            "user_agent": "ExoPlayerDemo/2.15.1 (Linux; Android 13) ExoPlayerLib/2.15.1",
            "drm": False,
            "license_key": "",
        },
    ],
}

# Slug yang kandidat link-nya tetap diikutkan ke daftar server meski check_url dari runner gagal/geo-blocked
FORCE_INCLUDE_SLUGS: set[str] = {
    "transtv",
    "trans7",
    "tvone",
    "antv",
    "sctv",
    "indosiar",
    "kompastv",
    "moji_tv",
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
    "video_20260709",
    "/api/v1/live-schedule",
    "/api/v1/titles/",
]

# Prefix negara asing di Play.m3u8 (format: "Negara ▎Nama Channel") yang bukan TV nasional ID
FOREIGN_COUNTRY_PREFIX_RE = re.compile(
    r"^(vietnam|india|malaysia|thailand|philippines|singapore|taiwan|china|"
    r"hong\s*kong|korea|south\s*korea|japan|usa|united\s*states|united\s*kingdom|"
    r"uk|australia|canada|france|germany|spain|italy|russia|turkey|arab|"
    r"saudi|qatar|uae|brazil|argentina|mexico|cambodia|myanmar|laos)\s*▎",
    re.IGNORECASE,
)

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
    return "" if val.lower() in ("nan", "null", "none", "-", "non") else val


def parse_extinf_attrs(extinf_line: str):
    parts = re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', extinf_line, maxsplit=1)
    meta = parts[0]
    title = parts[1].strip() if len(parts) > 1 else ""

    ref = extract_attr(meta, "http-referrer") or extract_attr(meta, "http-referrar")
    ua = extract_attr(meta, "http-user-agent")
    logo = extract_attr(meta, "tvg-logo")
    group = extract_attr(meta, "group-title")
    return title, ref, ua, logo, group


def normalize_stream_url(raw_url: str) -> str:
    u = raw_url.strip()
    u = re.sub(r"^https:/+(rtmp://)", r"\1", u, flags=re.IGNORECASE)
    u = re.sub(r"^https{2,}://", "https://", u, flags=re.IGNORECASE)
    u = re.sub(r"^httpp+://", "http://", u, flags=re.IGNORECASE)
    return u


def split_url_and_pipe_headers(raw_url: str) -> tuple[str, str, str, str]:
    normalized = normalize_stream_url(raw_url)
    if "|" not in normalized:
        return normalized, "", "", ""

    clean_url, param_str = normalized.split("|", 1)
    clean_url = clean_url.rstrip("?").strip()
    pipe_ua = ""
    pipe_ref = ""
    pipe_origin = ""

    for part in param_str.split("&"):
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        key = k.strip().lower()
        val = unquote(v.strip()).strip('"')
        if key == "user-agent":
            pipe_ua = val
        elif key in ("referer", "referrer"):
            pipe_ref = val
        elif key == "origin":
            pipe_origin = val

    return clean_url, pipe_ua, pipe_ref, pipe_origin


def is_private_or_invalid_url(url: str) -> bool:
    u = url.lower()
    if not u.startswith(("http://", "https://")):
        return True
    if any(prefix in u for prefix in ("://192.168.", "://10.", "://127.", "://localhost")):
        return True
    return False


def match_channel(raw_title: str, url: str, group_title: str = ""):
    t = raw_title.strip().lower()
    u = url.lower()
    g = group_title.strip().lower()
    combined = f"{t} {u}"

    if not t and "football league indonesia" not in g:
        return None

    if any(pat in combined for pat in BLOCKED_URL_PATTERNS):
        return None

    if "ugtv" in combined or "gunadarma" in combined:
        return None

    # Cek BRI Super League (hindari false positive Super League negara lain di Itz Play)
    foreign_league_markers = (
        "malaysia", "china", "chinese", "india", "indian", "swiss",
        "turkey", "turkish", "greece", "greek", "africa", "european",
        "rugby", "women", "wsl",
    )
    if (
        re.search(r"\bbri\s*super\s*league\b|\bbri\s*liga\s*1\b", combined)
        or "football league indonesia" in g
        or (
            re.search(r"\bsuper\s*league\b", combined)
            and not any(fm in combined for fm in foreign_league_markers)
        )
    ):
        return "BRI SUPER LEAGUE"

    # Abaikan channel berawalan negara asing untuk TV nasional Indonesia
    if FOREIGN_COUNTRY_PREFIX_RE.match(raw_title.strip()):
        return None

    india_news_markers = [
        "telugu", "hyderabad", "andhra", "telangana", "ghmc", "kcr", "brs",
        "india", "tamil", "kannada", "malayalam", "inews telugu", "i news telugu",
    ]
    if re.search(r"\bi[\s\-_]?news\+?\b", combined):
        if any(m in combined for m in india_news_markers):
            return None
        return "INEWS"

    foreign_gtv_markers = [
        "korea", "korean", "worship", "church", "christian", "cgtn",
        "tvn", "arirang", "kbs", "mbc", "sbs", "taiwan", "vietnam",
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
    origin = ""
    logo = ""
    group = ""
    has_drm = False
    license_key = ""
    seen_url_for_entry = False

    def reset_state():
        nonlocal title, ua, ref, origin, logo, group, has_drm, license_key, seen_url_for_entry
        title = ""
        ua = ""
        ref = ""
        origin = ""
        logo = ""
        group = ""
        has_drm = False
        license_key = ""
        seen_url_for_entry = False

    cleaned_text = re.sub(
        r"(?<!^)(?<!\n)(#EXTINF:|#EXTVLCOPT:|#KODIPROP:|#EXTHTTP:)",
        r"\n\1",
        text.lstrip("\ufeff"),
    )

    for line in cleaned_text.splitlines():
        s = line.strip()
        if not s or s.startswith("#EXTM3U"):
            continue

        if re.match(r"^#+\s*(https?|rtmp)://", s, flags=re.IGNORECASE):
            continue

        if re.match(r"^\$?EXTVLCOPT:", s, flags=re.IGNORECASE):
            s = "#" + s.lstrip("$")
        elif re.match(r"^#?KODIPROP+:", s, flags=re.IGNORECASE):
            s = re.sub(r"^#?KODIPROP+:", "#KODIPROP:", s, flags=re.IGNORECASE)

        if s.startswith("#EXTINF:"):
            if title != "" or seen_url_for_entry:
                ua = ""
                ref = ""
                origin = ""
                has_drm = False
                license_key = ""
                seen_url_for_entry = False

            if "billed-msg=" in s or not s.startswith("#EXTINF:-1"):
                reset_state()
                continue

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
            opt_l = opt.lower()
            if opt_l.startswith("http-user-agent="):
                ua = opt.split("=", 1)[1].strip().strip('"')
            elif opt_l.startswith(("http-referrer=", "http-referer=", "http-referrar=")):
                ref = opt.split("=", 1)[1].strip().strip('"')
            elif opt_l.startswith("http-origin="):
                origin = opt.split("=", 1)[1].strip().strip('"')

        elif s.startswith("#EXTHTTP:"):
            if seen_url_for_entry:
                reset_state()
            raw_json = s.split(":", 1)[1].strip()
            try:
                hdr_obj = json.loads(raw_json)
                if isinstance(hdr_obj, dict):
                    for k, v in hdr_obj.items():
                        kl = str(k).lower()
                        val = str(v).strip()
                        if not val:
                            continue
                        if kl == "user-agent":
                            ua = val
                        elif kl in ("referer", "referrer"):
                            ref = val
                        elif kl == "origin":
                            origin = val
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

        elif s.startswith(("#", "/", "-", "=", "•", "_")):
            if not s.startswith("#EXT"):
                reset_state()

        elif re.match(r"^(https?|httpp|httpss)://", s, flags=re.IGNORECASE):
            if not title:
                continue

            clean_url, pipe_ua, pipe_ref, pipe_origin = split_url_and_pipe_headers(s)
            seen_url_for_entry = True

            if is_private_or_invalid_url(clean_url):
                continue

            final_ua = pipe_ua or ua or DEFAULT_UA
            final_ref = pipe_ref or ref
            final_origin = pipe_origin or origin

            label = match_channel(title, clean_url, group)
            if label:
                candidates.append(
                    {
                        "label": label,
                        "raw_title": title or label,
                        "source": source_name,
                        "url": clean_url,
                        "referer": final_ref,
                        "origin": final_origin,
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

    # Deteksi MPD XML lebih dulu karena beberapa proxy (mis. nextgenz.my.id) memakai Content-Type: text/html
    if "<mpd" in txt or "dash+xml" in ct:
        return True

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


def _derive_origin(referer: str) -> str:
    if not referer:
        return ""
    try:
        parts = urlsplit(referer)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    except Exception:
        pass
    return referer.rstrip("/")


def check_url(item: dict):
    headers = {"User-Agent": item["user_agent"]}
    if item["referer"]:
        headers["Referer"] = item["referer"]
        headers["Origin"] = item.get("origin") or _derive_origin(item["referer"])
    elif item.get("origin"):
        headers["Origin"] = item["origin"]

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


def check_urls_parallel(items: list[dict]) -> dict[tuple[str, str, str], tuple[int, str, bool]]:
    unique_items: dict[tuple[str, str, str], dict] = {}
    for item in items:
        key = (item["url"], item.get("referer", ""), item.get("user_agent", ""))
        if key not in unique_items:
            unique_items[key] = item

    results: dict[tuple[str, str, str], tuple[int, str, bool]] = {}
    if not unique_items:
        return results

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_to_key = {
            executor.submit(check_url, item): key
            for key, item in unique_items.items()
        }
        for future in as_completed(future_to_key):
            key = future_to_key[future]
            try:
                results[key] = future.result()
            except Exception:
                results[key] = (0, "ERR", False)

    return results


def _curated_rank(slug: str, url: str) -> int:
    patterns = CURATED_CHANNEL_PATTERNS.get(slug)
    if not patterns:
        return 0
    u_low = url.lower()
    for idx, pat in enumerate(patterns):
        if pat.lower() in u_low:
            return idx
    return -1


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

        # Tambahkan fallback terverifikasi jika belum ada di hasil scrape M3U
        existing_urls = {x["url"] for x in raw_list}
        for fb in CURATED_FALLBACK_SERVERS.get(slug, []):
            fb_url = fb["url"].strip()
            if fb_url and fb_url not in existing_urls:
                raw_list.append(
                    {
                        "label": label,
                        "raw_title": label,
                        "source": fb.get("source") or "verified",
                        "url": fb_url,
                        "referer": (fb.get("referer") or "").strip(),
                        "origin": (fb.get("origin") or "").strip(),
                        "user_agent": (fb.get("user_agent") or DEFAULT_UA).strip(),
                        "logo": "",
                        "has_drm": bool(fb.get("drm", False)),
                        "license_key": (fb.get("license_key") or "").strip(),
                    }
                )
                existing_urls.add(fb_url)

        # Terapkan filter allowlist untuk channel yang sudah dikurasi dari tes APK
        if slug in CURATED_CHANNEL_PATTERNS:
            raw_list = [x for x in raw_list if _curated_rank(slug, x["url"]) >= 0]
            raw_list.sort(key=lambda x: _curated_rank(slug, x["url"]))

        for extra in EXTRA_BACKUP_SERVERS.get(slug, []):
            if extra.get("url"):
                raw_list.append(
                    {
                        "label": label,
                        "raw_title": extra.get("label") or label,
                        "source": extra.get("source") or "backup",
                        "url": extra["url"].strip(),
                        "referer": (extra.get("referer") or "").strip(),
                        "origin": (extra.get("origin") or "").strip(),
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

            check_key = (item["url"], item.get("referer", ""), item.get("user_agent", ""))
            status, ct, playable = url_check_map.get(check_key, (0, "ERR", False))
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

        # Untuk channel yang sudah dikurasi, pertahankan urutan pilihan APK; selain itu prioritaskan non-DRM
        if slug in CURATED_CHANNEL_PATTERNS:
            servers_final = active_servers + forced_servers
            servers_final.sort(key=lambda s: _curated_rank(slug, s["url"]))
        else:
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
