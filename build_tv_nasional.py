from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
from urllib.parse import unquote, urlsplit
import requests

SOURCES: list[tuple[str, str]] = []

# URL raw playlist .m3u tambahan (branch main agar selalu mengikuti update terbaru)
EXTRA_M3U_SOURCES: list[tuple[str, str]] = [
    (
        "rctiplus",
        "https://raw.githubusercontent.com/apistech/project/refs/heads/main/playlists/rctiplus.m3u",
    ),
    (
        "itz_play",
        "https://raw.githubusercontent.com/Fireredst/Itz-Play/refs/heads/main/Play.m3u8",
    ),
    (
        "nontontv",
        "https://raw.githubusercontent.com/abidinrj/nontontv/refs/heads/main/playlist",
    ),
    (
        "rajaweb_prem",
        "https://raw.githubusercontent.com/rajawebtvnew/iptv/refs/heads/main/premium",
    ),
]

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)

# Cadangan langsung dari hasil grep rajaweb_prem (agar tidak hilang bila runner/parser melewatkan xui-id)
EXTRA_BACKUP_SERVERS: dict[str, list[dict]] = {
    "spotv": [
        {
            "label": "rajaweb_prem · SPO TV FHD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDseGsjRqTYZ3aQuwzm5XRrFw/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · SPO TV HD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsQo37_Oay6ZsdlT69cilttE/m3u8",
            "user_agent": DEFAULT_UA,
        },
    ],
    "laliga": [
        {
            "label": "rajaweb_prem · LALIGA LIVE 1",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDscJE2l0F7B3cnOrIrIQOaIM/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · LALIGA LIVE 2",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsRQpIIRMm7vpV-xK9u61tfU/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · LALIGA LIVE 3",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsXgLa2nbXdAuhfDbDa0LsYw/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · LALIGA LIVE 4",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsfsdd-oumlyW7-3qIGVV2wU/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · LALIGA LIVE 5",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsZ4fBXqvO2idAiK6QKZz7SU/m3u8",
            "user_agent": DEFAULT_UA,
        },
    ],
    "bundesliga": [
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 1",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsUiDCCPqSHqPyq6yEDMYnd8/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 2",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsa79In-M0FdqYTEMqat9Y3g/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 3",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsRvzZ3LkLHXMBS5kRm-Qh4E/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 4",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsVswL5rAi2vM4YxgK33ZFWI/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 5",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsd0poSE7bep1OYEReFenCPs/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 6",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsUVqT5HWQ-P_XCAsFhduC9g/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 7",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsfQVzVzZIUflbyLAxkO_Tko/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · BUNDESLIGA LIVE 8",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsQRHWJtAhH3ABXOouvM62Zk/m3u8",
            "user_agent": DEFAULT_UA,
        },
    ],
    "ucl": [
        {
            "label": "rajaweb_prem · TNT 1 FHD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsXJM2zpRtFTi2uDHVx8NYyM/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 1 HD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsYYuUMjOuUTfN7wqAAkeYtQ/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 2 FHD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsbp6k1_zu3JOqosqy2QEFHA/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 2 HD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsSAKlgJeYmejx7T9o9MOcqI/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 3 FHD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsTpKe7TZ8IfZQMuJbLNTm-g/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 3 HD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsU2PsIHneXJ2NyoaRwOBpeI/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 4 FHD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsTzh6zMVSqut2-iQDOvD_YA/m3u8",
            "user_agent": DEFAULT_UA,
        },
        {
            "label": "rajaweb_prem · TNT 4 HD",
            "source": "rajaweb_prem",
            "url": "http://hometv.biz.id:80/play/vpnlKiz5PxNC6NARwrVDsTXODVeqN078Joug4ZZtvk4/m3u8",
            "user_agent": DEFAULT_UA,
        },
    ],
}

PREFERRED_SERVER_PATTERNS: dict[str, list[str]] = {
    "transtv": ["live.cnnindonesia.com/transtv/"],
    "trans7": ["live.cnnindonesia.com/trans7/"],
    "tvone": [
        "dens.tv/h/h40/",
        "nextgenz.my.id/event/pidio/play.mpd?id=783",
        "dsgtq5sngxkde.cloudfront.net/tvone/",
    ],
    "antv": [
        "dsgtq5sngxkde.cloudfront.net/antv/",
        "nextgenz.my.id/event/pidio/play.mpd?id=782",
    ],
    "sctv": [
        "nextgenz.my.id/event/pidio/play.mpd?id=204",
        "astatv.karaa.web.id/api/s/",
    ],
    "rcti": ["poclive.rctiplus.id/"],
    "mnctv": ["poclive.rctiplus.id/", "linier-mnctv.rctiplus.id/"],
    "gtv": ["poclive.rctiplus.id/", "linier-gtv.rctiplus.id/"],
    "indosiar": [
        "nextgenz.my.id/event/pidio/play.mpd?id=205",
        "astatv.karaa.web.id/api/s/",
    ],
    "kompastv": ["dens.tv/s/s104/", "dsgtq5sngxkde.cloudfront.net/kompas/"],
    "moji_tv": [
        "dens.tv/h/h207/",
        "tvratu.my.id/nissa/index.mpd?id=206",
        "013tv.com:8080/F33848/cbd9779b/298550",
    ],
    "inews": [
        "poclive.rctiplus.id/",
        "linier-inews.rctiplus.id/",
        "dsgtq5sngxkde.cloudfront.net/inews/",
    ],
    "cnn_indonesia": ["video.detik.com/livecnn/"],
    "cnbc_indonesia": ["video.detik.com/livecnbc/"],
    "tvri_nasional": ["dens.tv/h/h17/", "ott-balancer.tvri.go.id/"],
    "tvri_world": ["ott-balancer.tvri.go.id/live/eds/tvriworld/"],
    "rtv": ["rtvstream.rtv.co.id", "dens.tv/h/h10/"],
    "mdtv": ["dens.tv/h/h223/"],
    "magna": ["edge.medcom.id/live-edge/", "dens.tv/h/h24/"],
    "metro_tv": ["edge.medcom.id/live-edge/", "dens.tv/"],
    "beritasatu": ["dens.tv/h/h314/"],
    "daai_tv": ["pull.daaiplus.com/"],
    "nusantara_tv": ["nusantaratv.siar.us/"],
    "indonesiana_tv": ["tvstreamcast.com/indonesiana.m3u8"],
    "bein_sports_1": ["otte.cache.aiv-cdn.net/bom-nitro/"],
    "bein_sports_2": ["otte.cache.aiv-cdn.net/bom-nitro/"],
    "bein_sports_3": ["otte.cache.aiv-cdn.net/bom-nitro/"],
    "bein_sports_extra": ["amagi.tv/playlist.m3u8"],
    "spotv": [
        "hometv.biz.id/play/",
        "spo tv fhd",
        "spo tv hd",
        "spo tv id",
        "spotv",
    ],
    "premier_league": ["hometv.biz.id/play/"],
    "laliga": ["hometv.biz.id/play/"],
    "serie_a": ["hometv.biz.id/play/"],
    "bundesliga": ["hometv.biz.id/play/"],
    "ucl": ["hometv.biz.id/play/"],
}

GEO_BLOCKED_ALLOW_PATTERNS: tuple[str, ...] = (
    "live.cnnindonesia.com/transtv/",
    "live.cnnindonesia.com/trans7/",
    "video.detik.com/livecnn/",
    "video.detik.com/livecnbc/",
    "poclive.rctiplus.id/",
    "hometv.biz.id/play/",
)

FORCE_INCLUDE_SLUGS: set[str] = {
    "spotv",
    "premier_league",
    "laliga",
    "serie_a",
    "bundesliga",
    "ucl",
}

BLOCKED_URL_PATTERNS = [
    "renotv.my.id",
    "/db/block/",
    "pishow.tv",
    "warningfm",
    "donasi",
    "saweria",
    "video_20260709",
    "/api/v1/live-schedule",
    "/api/v1/titles/",
]

BLOCKED_LICENSE_PATTERNS: tuple[str, ...] = ("bandeltv.xyz",)

FALSE_DRM_M3U8_DOMAINS: tuple[str, ...] = (
    "live.cnnindonesia.com/",
    "video.detik.com/",
)

FOREIGN_COUNTRY_PREFIX_RE = re.compile(
    r"^(vietnam|india|malaysia|thailand|philippines|singapore|taiwan|china|"
    r"hong\s*kong|korea|south\s*korea|japan|usa|united\s*states|united\s*kingdom|"
    r"uk|australia|canada|france|germany|spain|italy|russia|turkey|arab|"
    r"saudi|qatar|uae|brazil|argentina|mexico|cambodia|myanmar|laos)\s*▎",
    re.IGNORECASE,
)

FOREIGN_RTV_MARKERS = (
    "india", "telugu", "canada", "malaysia", "russia", "serbia",
    "romania", "slovakia", "czech", "poland", "bahrain", "pakistan",
    "bangla", "spain", "san marino", "albania", "kosovo", "bosnia",
    "turkish", "persian", "arabic", "vietnam", "thailand",
)

FOREIGN_BEIN_MARKERS_RE = re.compile(
    r"\b(max|mena|news|nba|tennis|espanol|spanish|france|french|arabic|turk|turkey|australia|e?xtra)\b",
    re.IGNORECASE,
)

CLEARKEY_PAIR_RE = re.compile(r"^[0-9a-f]{32}:[0-9a-f]{32}$", re.IGNORECASE)
MPD_DEFAULT_KID_RE = re.compile(
    r'(?:^|[\s:])default_KID\s*=\s*["\']([^"\']+)["\']', re.IGNORECASE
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
    ("CNBC INDONESIA", "cnbc_indonesia", ["cnbc indonesia"]),
    ("TVRI SPORTS", "tvri_sports", ["tvri sport", "tvri sports"]),
    ("TVRI NASIONAL", "tvri_nasional", ["tvri nasional", "tvri"]),
    ("TVRI WORLD", "tvri_world", ["tvri world"]),
    ("INDOSIAR", "indosiar", ["indosiar", "indosiar hd", "indosiar+"]),
    ("KOMPASTV", "kompastv", ["kompas tv", "kompastv"]),
    ("MOJI TV", "moji_tv", ["moji", "moji tv", "o channel", "ochannel"]),
    ("INEWS", "inews", ["inews", "i news", "i-news", "inews+"]),
    ("RTV", "rtv", ["rtv", "rajawali televisi"]),
    ("MDTV", "mdtv", ["mdtv", "md tv"]),
    ("MAGNA", "magna", ["magna", "magna channel", "magna tv"]),
    ("METRO TV", "metro_tv", ["metro tv", "metrotv"]),
    ("BERITASATU", "beritasatu", ["beritasatu", "berita satu"]),
    ("DAAI TV", "daai_tv", ["daai tv", "daai"]),
    ("NUSANTARA TV", "nusantara_tv", ["nusantara tv", "nusantaratv"]),
    ("INDONESIANA TV", "indonesiana_tv", ["indonesiana tv", "indonesiana"]),
    ("BEIN SPORTS 1", "bein_sports_1", ["bein sports 1", "bein sport 1"]),
    ("BEIN SPORTS 2", "bein_sports_2", ["bein sports 2", "bein sport 2"]),
    ("BEIN SPORTS 3", "bein_sports_3", ["bein sports 3", "bein sport 3"]),
    ("BEIN SPORTS EXTRA", "bein_sports_extra", ["bein sports extra", "bein sports xtra"]),
    ("SPOTV", "spotv", ["spo tv fhd", "spo tv hd", "spo tv id", "spotv", "spo tv"]),
    ("PREMIER LEAGUE", "premier_league", ["hub premier", "premier sports", "premier league", "epl"]),
    ("LALIGA", "laliga", ["laliga", "la liga"]),
    ("SERIE A", "serie_a", ["sky sport calcio", "live serie a", "serie a"]),
    ("BUNDESLIGA", "bundesliga", ["bundesliga"]),
    ("UCL", "ucl", ["ucl live", "tnt 1", "tnt 2", "tnt 3", "tnt 4", "champions league", "ucl"]),
]

CUSTOM_MATCHED_LABELS = {
    "TVRI SPORTS",
    "TVRI NASIONAL",
    "TVRI WORLD",
    "INEWS",
    "GTV",
    "SCTV",
    "INDOSIAR",
    "CNBC INDONESIA",
    "RTV",
    "MDTV",
    "MAGNA",
    "METRO TV",
    "BERITASATU",
    "DAAI TV",
    "NUSANTARA TV",
    "INDONESIANA TV",
    "BEIN SPORTS 1",
    "BEIN SPORTS 2",
    "BEIN SPORTS 3",
    "BEIN SPORTS EXTRA",
    "SPOTV",
    "PREMIER LEAGUE",
    "LALIGA",
    "SERIE A",
    "BUNDESLIGA",
    "UCL",
}

MANUAL_LOGO_OVERRIDES: dict[str, str] = {}

CHECK_TIMEOUT = 6.0
MAX_WORKERS = 10
MAX_M3U8_BYTES = 16384
MAX_MPD_BYTES = 327680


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


def _split_clearkey_pairs(license_key: str) -> list[tuple[str, str]]:
    raw = (license_key or "").strip()
    if not raw or raw.lower().startswith(("http://", "https://")):
        return []
    pairs: list[tuple[str, str]] = []
    for chunk in re.split(r"[,;\s]+", raw):
        token = chunk.strip()
        if not token or ":" not in token:
            continue
        kid_raw, key_raw = token.split(":", 1)
        kid_hex = kid_raw.replace("-", "").strip().lower()
        key_hex = key_raw.replace("-", "").strip().lower()
        if CLEARKEY_PAIR_RE.match(f"{kid_hex}:{key_hex}"):
            pairs.append((kid_hex, key_hex))
    return pairs


def _extract_mpd_kids(mpd_text: str) -> set[str]:
    return {
        m.replace("-", "").strip().lower()
        for m in MPD_DEFAULT_KID_RE.findall(mpd_text or "")
        if m.strip()
    }


def match_channel(raw_title: str, url: str, group_title: str = ""):
    t = raw_title.strip().lower()
    u = url.lower()
    g = group_title.strip().lower()
    combined = f"{t} {u}"
    full_text = f"{t} {g} {u}"

    if not t and not g:
        return None

    if any(pat in full_text for pat in BLOCKED_URL_PATTERNS):
        return None

    if "akan datang" in g or re.search(r"\bvs\b", t) or "(match only)" in t:
        return None

    if "ugtv" in combined or "gunadarma" in combined:
        return None

    if FOREIGN_COUNTRY_PREFIX_RE.match(raw_title.strip()):
        return None

    if re.search(r"\bbein\s*sports?\s*e?xtra\b", t):
        return "BEIN SPORTS EXTRA"
    if not FOREIGN_BEIN_MARKERS_RE.search(t):
        if re.search(r"\bbein\s*sports?\s*1\b(?!\d)", t):
            return "BEIN SPORTS 1"
        if re.search(r"\bbein\s*sports?\s*2\b(?!\d)", t):
            return "BEIN SPORTS 2"
        if re.search(r"\bbein\s*sports?\s*3\b(?!\d)", t):
            return "BEIN SPORTS 3"

    if re.search(r"\bspo[\s\-_]?tv(?:\s*(?:fhd|hd|id|indonesia))?\b", combined):
        return "SPOTV"

    if re.search(r"\b(hub\s*premier|premier\s*sports|premier\s*league|epl)\b", t):
        return "PREMIER LEAGUE"
    if "laliga" in g or re.search(r"\b(la\s*liga|laliga)\b", t):
        return "LALIGA"
    if re.search(r"\b(sky\s*sport\s*calcio|live\s*serie\s*a|serie\s*a)\b", t):
        return "SERIE A"
    if "bundesliga" in g or re.search(r"\bbundesliga\b", t):
        return "BUNDESLIGA"
    if "ucl" in g or re.search(r"\b(ucl\s*live|tnt\s*[1-4]|champions\s*league|ucl)\b", t):
        return "UCL"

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
            return "TVRI WORLD"
        if any(k in combined for k in ["sport", "sports", "sporthd"]):
            return "TVRI SPORTS"
        return "TVRI NASIONAL"

    if re.search(r"\bsctv\+?\b|surya\s+citra\s+televisi", combined):
        return "SCTV"
    if re.search(r"\bindosiar\+?\b", combined):
        return "INDOSIAR"

    if re.search(r"\bcnbc\s*indonesia\b", t):
        return "CNBC INDONESIA"
    if re.search(r"\brtv\b|rajawali\s*(?:tv|televisi)", t):
        if not any(m in combined for m in FOREIGN_RTV_MARKERS):
            return "RTV"
    if re.search(r"\b(mdtv|md\s*tv)\b", t):
        return "MDTV"
    if re.search(r"\bmagna(?:\s*(?:channel|tv))?\b", t):
        return "MAGNA"
    if re.search(r"\b(metro\s*tv|metrotv)\b", combined):
        return "METRO TV"
    if re.search(r"\b(beritasatu|berita\s*satu)\b", t):
        return "BERITASATU"
    if re.search(r"\bdaai(?:\s*tv|\s*plus)?\b", t):
        return "DAAI TV"
    if re.search(r"\b(nusantara\s*tv|nusantaratv)\b", t):
        return "NUSANTARA TV"
    if re.search(r"\bindonesiana(?:\s*tv)?\b", t):
        return "INDONESIANA TV"

    for label, _, keywords in TARGET_CHANNELS:
        if label in CUSTOM_MATCHED_LABELS:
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

            if "billed-msg=" in s or not re.match(r"^#EXTINF:(?:-1|0)\b", s):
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

            low_url = clean_url.lower()
            entry_has_drm = has_drm
            entry_license_key = license_key
            is_false_drm_m3u8 = ".m3u8" in low_url and any(
                dom in low_url for dom in FALSE_DRM_M3U8_DOMAINS
            )

            if entry_license_key and any(
                bp in entry_license_key.lower() for bp in BLOCKED_LICENSE_PATTERNS
            ):
                if ".mpd" in low_url:
                    continue
                if is_false_drm_m3u8:
                    entry_has_drm = False
                    entry_license_key = ""
            elif entry_has_drm and is_false_drm_m3u8:
                entry_has_drm = False
                entry_license_key = ""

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
                        "has_drm": entry_has_drm,
                        "license_key": entry_license_key,
                    }
                )

    return candidates


def _channel_matches_slug(slug: str, keywords: list[str], names: list[str]) -> bool:
    combined = " ".join(names).lower()
    if not combined.strip():
        return False

    if slug == "tvri_world":
        return "tvri" in combined and "world" in combined
    if slug == "tvri_sports":
        return "tvri" in combined and ("sport" in combined or "sports" in combined)
    if slug == "tvri_nasional":
        return (
            "tvri" in combined
            and "sport" not in combined
            and "sports" not in combined
            and "world" not in combined
        )
    if slug == "cnn_indonesia":
        return "cnn indonesia" in combined or combined.strip() == "cnn"
    if slug == "cnbc_indonesia":
        return "cnbc indonesia" in combined
    if slug == "inews":
        return any(k in combined for k in ["inews", "i news", "i-news", "inews+"])
    if slug == "rtv":
        return bool(re.search(r"\brtv\b|rajawali\s*(?:tv|televisi)", combined))
    if slug == "mdtv":
        return bool(re.search(r"\b(mdtv|md\s*tv)\b", combined))
    if slug == "magna":
        return bool(re.search(r"\bmagna(?:\s*(?:channel|tv))?\b", combined))
    if slug == "metro_tv":
        return bool(re.search(r"\b(metro\s*tv|metrotv)\b", combined))
    if slug == "beritasatu":
        return "beritasatu" in combined or "berita satu" in combined
    if slug == "daai_tv":
        return bool(re.search(r"\bdaai(?:\s*tv|\s*plus)?\b", combined))
    if slug == "nusantara_tv":
        return "nusantara tv" in combined or "nusantaratv" in combined
    if slug == "indonesiana_tv":
        return "indonesiana" in combined
    if slug == "bein_sports_extra":
        return bool(re.search(r"\bbein\s*sports?\s*e?xtra\b", combined))
    if slug in ("bein_sports_1", "bein_sports_2", "bein_sports_3"):
        num = slug.rsplit("_", 1)[1]
        if FOREIGN_BEIN_MARKERS_RE.search(combined):
            return False
        return bool(re.search(rf"\bbein\s*sports?\s*{num}\b(?!\d)", combined))
    if slug == "spotv":
        return bool(re.search(r"\bspo[\s\-_]?tv\b", combined))
    if slug == "premier_league":
        return bool(re.search(r"\b(premier\s*league|epl)\b", combined))
    if slug == "laliga":
        return bool(re.search(r"\b(la\s*liga|laliga)\b", combined))
    if slug == "serie_a":
        return bool(re.search(r"\bserie\s*a\b", combined))
    if slug == "bundesliga":
        return "bundesliga" in combined
    if slug == "ucl":
        return bool(re.search(r"\b(champions\s*league|ucl)\b", combined))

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
        with requests.get(
            item["url"], headers=headers, stream=True, timeout=CHECK_TIMEOUT
        ) as r:
            status = r.status_code
            ct = r.headers.get("Content-Type", "-")
            u_low = item["url"].lower()
            ct_low = ct.lower()
            is_mpd_hint = ".mpd" in u_low or "dash+xml" in ct_low
            is_m3u8_hint = ".m3u8" in u_low or "mpegurl" in ct_low or "m3u8" in ct_low
            max_bytes = (
                MAX_MPD_BYTES
                if is_mpd_hint
                else (MAX_M3U8_BYTES if is_m3u8_hint else 2048)
            )

            chunks = []
            total_len = 0
            try:
                for part in r.iter_content(chunk_size=8192):
                    if not part:
                        continue
                    chunks.append(part)
                    total_len += len(part)
                    if len(chunks) == 1 and not is_mpd_hint and not is_m3u8_hint:
                        peek = part.decode("utf-8", errors="ignore").lstrip().lower()
                        if "<mpd" in peek:
                            max_bytes = MAX_MPD_BYTES
                        elif "#extm3u" in peek:
                            max_bytes = MAX_M3U8_BYTES
                    if total_len >= max_bytes:
                        break
            except Exception:
                pass
            sample = b"".join(chunks).decode("utf-8", errors="ignore")

            playable = is_likely_playable_response(item["url"], status, ct, sample)

            if playable and (is_mpd_hint or "<mpd" in sample.lower()):
                ck_pairs = _split_clearkey_pairs(item.get("license_key", ""))
                if ck_pairs:
                    json_kids = {kid for kid, _ in ck_pairs}
                    mpd_kids = _extract_mpd_kids(sample)
                    if mpd_kids and json_kids.isdisjoint(mpd_kids):
                        return status, "KID_MISMATCH", False
                elif not item.get("has_drm") and not (item.get("license_key") or "").strip():
                    low_mpd = sample.lower()
                    if (
                        "edef8ba9-79d6-4ace-a3c8-27dcd51d21ed" in low_mpd
                        or "e2719d58-a985-b3c9-781a-b030af78d30e" in low_mpd
                        or "default_kid" in low_mpd
                        or 'value="cenc"' in low_mpd
                    ):
                        return status, "MPD_DRM_NO_KEY", False

            return status, ct, playable
    except Exception:
        return 0, "ERR", False


def _item_check_key(item: dict) -> tuple[str, str, str, str, str]:
    return (
        item["url"],
        item.get("referer", ""),
        item.get("user_agent", ""),
        item.get("origin", ""),
        (item.get("license_key") or "").strip().lower(),
    )


def check_urls_parallel(
    items: list[dict],
) -> dict[tuple[str, str, str, str, str], tuple[int, str, bool]]:
    unique_items: dict[tuple[str, str, str, str, str], dict] = {}
    for item in items:
        key = _item_check_key(item)
        if key not in unique_items:
            unique_items[key] = item

    results: dict[tuple[str, str, str, str, str], tuple[int, str, bool]] = {}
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


def _priority_rank(slug: str, url: str, source: str = "", raw_title: str = "") -> int:
    src_low = (source or "").lower()
    title_low = (raw_title or "").lower()
    u_low = (url or "").lower()

    if slug == "spotv":
        if "rajaweb" in src_low and "fhd" in title_low:
            return 0
        if "rajaweb" in src_low and "hd" in title_low:
            return 1
        if "rajaweb" in src_low or "hometv.biz.id/play/" in u_low:
            return 2

    patterns = PREFERRED_SERVER_PATTERNS.get(slug)
    if not patterns:
        return 999
    haystack = f"{title_low} {u_low}"
    for idx, pat in enumerate(patterns):
        if pat.lower() in haystack:
            return idx + 3 if slug == "spotv" else idx
    return 999


def _drm_rank(server: dict) -> int:
    if not server.get("drm"):
        return 0
    if _split_clearkey_pairs(server.get("license_key", "")):
        return 1
    return 2


def _is_geo_blocked_allowed(url: str) -> bool:
    u_low = url.lower()
    return any(pat.lower() in u_low for pat in GEO_BLOCKED_ALLOW_PATTERNS)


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

    print("Hits per source:", dict(Counter(x["source"] for x in all_items)))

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
    skip_logs = []
    print(f"\n=== Rekap {total_target} Channel TV Nasional & Olahraga ===")

    for label, slug, _ in TARGET_CHANNELS:
        raw_list = per_channel_raw.get(slug, [])
        seen_entries = set()
        active_servers = []
        forced_servers = []
        skipped_bad = 0
        m3u_logo = ""

        for item in raw_list:
            item_logo = (item.get("logo") or "").strip()
            if item_logo and (
                not m3u_logo
                or (m3u_logo.startswith("http://") and item_logo.startswith("https://"))
            ):
                m3u_logo = item_logo

            dedupe_key = (item["url"], (item.get("license_key") or "").strip().lower())
            if dedupe_key in seen_entries:
                continue
            seen_entries.add(dedupe_key)

            status, ct, playable = url_check_map.get(_item_check_key(item), (0, "ERR", False))
            if ct in ("KID_MISMATCH", "MPD_DRM_NO_KEY"):
                skipped_bad += 1
                skip_logs.append(f"[{ct}] [{slug}] {item['source']} -> {item['url']}")
                continue

            server_obj = {
                "label": f"{item['source']} ({status})",
                "url": item["url"],
                "referer": item["referer"],
                "user_agent": item["user_agent"],
                "drm": item["has_drm"],
                "license_key": item.get("license_key", ""),
                "http_status": status,
                "content_type": ct,
                "_source_name": item["source"],
                "_raw_title": item["raw_title"],
            }

            if playable:
                active_servers.append(server_obj)
            elif slug in FORCE_INCLUDE_SLUGS or _is_geo_blocked_allowed(item["url"]):
                forced_servers.append(server_obj)

        servers_final = active_servers + forced_servers
        servers_final.sort(
            key=lambda s: (
                _priority_rank(slug, s["url"], s.get("_source_name", ""), s.get("_raw_title", "")),
                _drm_rank(s),
                0 if s["http_status"] == 200 else 1,
            )
        )

        for idx, srv in enumerate(servers_final, start=1):
            srv.pop("_source_name", None)
            srv.pop("_raw_title", None)
            srv["label"] = f"Server {idx} · {srv['label']}"

        api_logo = auto_logos.get(slug, "")
        override_logo = MANUAL_LOGO_OVERRIDES.get(slug, "").strip()
        final_logo = override_logo or api_logo or m3u_logo

        ch_status = "active" if servers_final else "needs_check"
        skip_note = f" | skip_bad: {skipped_bad}" if skipped_bad else ""
        print(
            f"- {label:<18} | {ch_status:<11} | "
            f"200: {len(active_servers)} | srv: {len(servers_final)} | "
            f"logo: {'ya' if final_logo else 'kosong'}{skip_note}"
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

    if skip_logs:
        print("\n=== Dilewati otomatis (KID_MISMATCH / MPD_DRM_NO_KEY) ===")
        for line in skip_logs:
            print(f"  [!] {line}")

    out_path = os.environ.get("OUTPUT_JSON_PATH", "tv_nasional.json")
    out_dir = os.path.dirname(out_path)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(output_channels, f, indent=2, ensure_ascii=False)

    print(f"\nSelesai! File tersimpan ke: {out_path}")


if __name__ == "__main__":
    main()
