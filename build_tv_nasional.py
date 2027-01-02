from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
from urllib.parse import unquote, urlsplit
import requests

SOURCES: list[tuple[str, str]] = []

# Batas maksimal server per channel di tv_nasional.json agar tidak nyampah
MAX_SERVERS_PER_CHANNEL = 3

# URL raw playlist .m3u tambahan (semua sumber nontontv di urutan teratas sebagai sumber utama)
EXTRA_M3U_SOURCES: list[tuple[str, str]] = [
    (
        "nontontv",
        "https://raw.githubusercontent.com/abidinrj/nontontv/refs/heads/main/playlist",
    ),
    (
        "nontontv_premium",
        "https://raw.githubusercontent.com/abidinrj/nontontv/refs/heads/main/premium",
    ),
    (
        "nontontv_free",
        "https://raw.githubusercontent.com/abidinrj/nontontv/refs/heads/main/Free",
    ),
    (
        "nontontv_vision",
        "https://raw.githubusercontent.com/abidinrj/nontontv/refs/heads/main/vision",
    ),
    (
        "rctiplus",
        "https://raw.githubusercontent.com/apistech/project/refs/heads/main/playlists/rctiplus.m3u",
    ),
    (
        "itz_play",
        "https://raw.githubusercontent.com/Fireredst/Itz-Play/refs/heads/main/Play.m3u8",
    ),
    (
        "rajaweb_prem",
        "https://raw.githubusercontent.com/rajawebtvnew/iptv/refs/heads/main/premium",
    ),
]

# URL stream cadangan terverifikasi per slug (aman tidak dobel berkat dedupe_key)
EXTRA_BACKUP_SERVERS: dict[str, list[dict]] = {
    "sin_po_tv": [
        {
            "label": "SIN PO TV Backup",
            "source": "backup",
            "url": "https://vidio.dopaminetv.my.id/vidio/19046/index.mpd",
            "referer": "https://m.vidio.com/",
            "origin": "https://m.vidio.com",
            "user_agent": "Mozilla/5.0 (Linux; Android 14; Google TV Streamer Build/UTT3.240625.001.K5; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/130.0.6723.60 Mobile Safari/537.36",
            "drm": False,
            "license_key": "",
        },
    ],
    "mentari_tv": [
        {
            "label": "Mentari TV Backup",
            "source": "backup",
            "url": "http://013tv.com:8080/fungold2023/JqPBmcjWs7DMS4aYz6xbkV/298546",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": False,
            "license_key": "",
        },
    ],
    "elshinta": [
        {
            "label": "Elshinta TV Backup",
            "source": "backup",
            "url": "https://op-flashcon-digdayasd-1.dens.tv/h/h216/S1/mnf.m3u8",
            "referer": "https://www.dens.tv/",
            "origin": "https://www.dens.tv",
            "user_agent": "DENSGO/3.00.00 (Linux;Android 15.0.0;) ExoPlayerLib/2.19.1",
            "drm": False,
            "license_key": "",
        },
    ],
    "al_quran_kareem": [
        {
            "label": "Al Quran Kareem Backup",
            "source": "backup",
            "url": "https://op-flashcon-digdayahd-1.dens.tv/h/h15/01.m3u8",
            "referer": "https://www.dens.tv/",
            "origin": "https://www.dens.tv",
            "user_agent": "DENSGO/3.00.00 (Linux;Android 15.0.0;) ExoPlayerLib/2.19.1",
            "drm": False,
            "license_key": "",
        },
    ],
    "soccer": [
        {
            "label": "Soccer Backup",
            "source": "backup",
            "url": "https://d2xz2v5wuvgur6.cloudfront.net/out/v1/63c0da12bb4d48afbaf053f51dff2353/index.mpd",
            "referer": "https://www.visionplus.id/",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": True,
            "license_key": "https://adem1.serv00.net/vision/adem_vision2.php?id=115&type=license",
        },
    ],
    "sportstars_1": [
        {
            "label": "Sportstars 1 Backup",
            "source": "backup",
            "url": "https://d2tjypxxy769fn.cloudfront.net/out/v1/89a6e4261cd7470f83e5869e90440cff/index.mpd",
            "referer": "https://www.visionplus.id/",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": True,
            "license_key": "https://adem1.serv00.net/vision/adem_vision2.php?id=112&type=license",
        },
    ],
    "sportstars_2": [
        {
            "label": "Sportstars 2 Backup",
            "source": "backup",
            "url": "https://d3b0v7fggu5zwm.cloudfront.net/out/v1/d2c68a3dfb644808b416bd90dcc92d5f/index.mpd",
            "referer": "https://www.visionplus.id/",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": True,
            "license_key": "https://adem1.serv00.net/vision/adem_vision2.php?id=113&type=license",
        },
    ],
    "sportstars_3": [
        {
            "label": "Sportstars 3 Backup",
            "source": "backup",
            "url": "https://d2xz2v5wuvgur6.cloudfront.net/out/v1/6f5596513af749c19d0bcdac013dda3c/index.mpd",
            "referer": "https://www.visionplus.id/",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": True,
            "license_key": "https://adem1.serv00.net/vision/adem_vision2.php?id=114&type=license",
        },
    ],
    "fight_sport": [
        {
            "label": "Fight Sports Backup",
            "source": "backup",
            "url": "https://dsgtq5sngxkde.cloudfront.net/fightsports/index.m3u8",
            "referer": "https://www.rctiplus.com/",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": False,
            "license_key": "",
        },
    ],
    "motogp": [
        {
            "label": "MotoGP Backup",
            "source": "backup",
            "url": "https://otte.cache.aiv-cdn.net/bom-nitro/live/clients/dash/enc/wjeweupwyc/out/v1/8197c8e055c94a868623653ac55c10bf/cenc.mpd",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
            "drm": True,
            "license_key": "e03f302ec4dabcccca82cc9f76731ec9:53ea1027d2bf2893a552cf15bc0366de",
        },
    ],
    "fifa_plus_us": [
        {
            "label": "FIFA+ US Backup",
            "source": "backup",
            "url": "https://d2w9q46ikgrcwx.cloudfront.net/v1/master/3722c60a815c199d9c0ef36c5b73da68a62b09d1/cc-of5cbk3sav3w5/v1/sysdata_s_p_a_fifa_7/samsungheadend_us/latest/main/hls/playlist.m3u8",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": False,
            "license_key": "",
        },
    ],
    "spotv": [
        {
            "label": "SpoTV Backup",
            "source": "backup",
            "url": "https://d3b0v7fggu5zwm.cloudfront.net/out/v1/b4814ae93ca84dd3bb5b0aff76ca263f/index.mpd",
            "referer": "https://www.visionplus.id/",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "drm": True,
            "license_key": "https://adem1.serv00.net/vision/adem_vision2.php?id=119&type=license",
        },
    ],
    "tvri_sports": [
        {
            "label": "TVRI Sport Backup",
            "source": "backup",
            "url": "https://ott-balancer.tvri.go.id/live/eds/SportHD/hls/SportHD.m3u8",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/114.0.0.0 Safari/537.36",
            "drm": False,
            "license_key": "",
        },
    ],
    "tyc_sports": [
        {
            "label": "TyC Sports Backup",
            "source": "backup",
            "url": "http://45.224.96.220:18000/play/a07y/index.m3u8",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
            "drm": False,
            "license_key": "",
        },
    ],
    "bein_sports_1": [
        {
            "label": "beIN Sports 1 Backup",
            "source": "backup",
            "url": "https://otte.cache.aiv-cdn.net/bom-nitro/live/clients/dash/enc/ghwcl6hv68/out/v1/83536910d8034e9b9895a20fbe1c1687/cenc.mpd",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
            "drm": True,
            "license_key": "335dad778109954503dcbb21dc92015f:24bfd75d436cbf73168a2a2dccd40281",
        },
    ],
    "bein_sports_2": [
        {
            "label": "beIN Sports 2 Backup",
            "source": "backup",
            "url": "https://otte.cache.aiv-cdn.net/bom-nitro/live/clients/dash/enc/8m8cd46i1t/out/v1/83985c68e4174e90a58a1f2c024be4c9/cenc.mpd",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
            "drm": True,
            "license_key": "0b42be2664d7e811d04f3e504e0924c5:ae24090123b8c72ac5404dc152847cb8",
        },
    ],
    "bein_sports_3": [
        {
            "label": "beIN Sports 3 Backup",
            "source": "backup",
            "url": "https://otte.cache.aiv-cdn.net/bom-nitro/live/clients/dash/enc/q4u5nwaogz/out/v1/18de6d3e65934f3a8de4358e69eab86c/cenc.mpd",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/149.0.0.0 Safari/537.36",
            "drm": True,
            "license_key": "7995c724a13748ed970840a8ab5bb9b3:67bdaf1e2175b9ff682fcdf0e2354b1e",
        },
    ],
    "bein_sports_extra": [
        {
            "label": "beIN Sports Xtra Backup",
            "source": "backup",
            "url": "https://amg01334-beinsportsllc-beinxtra-localnow-kcy6r.amagi.tv/playlist.m3u8",
            "referer": "",
            "origin": "",
            "user_agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36",
            "drm": False,
            "license_key": "",
        },
    ],
}

# Prioritas urutan teratas berdasarkan hasil pengujian langsung di APK & Termux.
PREFERRED_SERVER_PATTERNS: dict[str, list[str]] = {
    "transtv": [
        "bandeltv.xyz/sc1980/2025/Kvision/Lama/mpd.php/.mpd?id=6",
        "live.cnnindonesia.com/transtv/",
    ],
    "trans7": [
        "bandeltv.xyz/sc1980/2025/Kvision/Lama/mpd.php/.mpd?id=7",
        "live.cnnindonesia.com/trans7/",
    ],
    "tvone": [
        "dens.tv/h/h40/",
        "nextgenz.my.id/event/pidio/play.mpd?id=783",
        "dsgtq5sngxkde.cloudfront.net/tvone/",
    ],
    "antv": [
        "bandeltv.xyz/sc1980/2025/Kvision/Lama/mpd.php/.mpd?id=10",
        "dens.tv/",
        "astatv.karaa.web.id/",
        "dsgtq5sngxkde.cloudfront.net/antv/",
        "nextgenz.my.id/event/pidio/play.mpd?id=782",
    ],
    "sctv": [
        "bandeltv.xyz/sc1980/2025/Kvision/Lama/mpd.php/.mpd?id=8",
        "nextgenz.my.id/event/pidio/play.mpd?id=204",
        "astatv.karaa.web.id/api/s/",
    ],
    "rcti": [
        "rctiplus.dopaminetv.my.id/rctiplus/rcti/",
        "poclive.rctiplus.id/",
    ],
    "mnctv": [
        "rctiplus.dopaminetv.my.id/rctiplus/mnctv/",
        "poclive.rctiplus.id/",
        "linier-mnctv.rctiplus.id/",
    ],
    "gtv": [
        "rctiplus.dopaminetv.my.id/rctiplus/gtv/",
        "poclive.rctiplus.id/",
        "linier-gtv.rctiplus.id/",
    ],
    "indosiar": [
        "bandeltv.xyz/sc1980/2025/Kvision/Lama/mpd.php/.mpd?id=9",
        "nextgenz.my.id/event/pidio/play.mpd?id=205",
        "astatv.karaa.web.id/api/s/",
    ],
    "kompastv": [
        "dens.tv/s/s104/",
        "dsgtq5sngxkde.cloudfront.net/kompas/",
    ],
    "moji_tv": [
        "dens.tv/h/h207/",
        "tvratu.my.id/nissa/index.mpd?id=206",
        "013tv.com:8080/F33848/cbd9779b/298550",
    ],
    "inews": [
        "dsgtq5sngxkde.cloudfront.net/inews/",
        "linier-inews.rctiplus.id/",
        "poclive.rctiplus.id/",
    ],
    "cnn_indonesia": [
        "video.detik.com/livecnn/",
    ],
    "cnbc_indonesia": [
        "video.detik.com/livecnbc/",
    ],
    "tvri_sports": [
        "ott-balancer.tvri.go.id/live/eds/SportHD/",
    ],
    "tvri_nasional": [
        "dens.tv/h/h17/",
        "ott-balancer.tvri.go.id/",
    ],
    "tvri_world": [
        "ott-balancer.tvri.go.id/live/eds/tvriworld/",
    ],
    "rtv": [
        "rtvstream.rtv.co.id",
        "dens.tv/h/h10/",
    ],
    "mdtv": [
        "dens.tv/h/h223/",
    ],
    "magna": [
        "edge.medcom.id/live-edge/",
        "dens.tv/h/h24/",
    ],
    "metro_tv": [
        "edge.medcom.id/live-edge/",
        "dens.tv/",
    ],
    "beritasatu": [
        "dens.tv/h/h314/",
    ],
    "daai_tv": [
        "pull.daaiplus.com/",
    ],
    "nusantara_tv": [
        "nusantaratv.siar.us/",
    ],
    "indonesiana_tv": [
        "tvstreamcast.com/indonesiana.m3u8",
    ],
    "bn_tv": [
        "flv.intechmedia.net/live/ch112.m3u8",
    ],
    "jowo_tv": [
        "dens.tv/h/h215/",
    ],
    "mic_tv": [
        "mic.siar.us/mic/live/mic.m3u8",
    ],
    "the_indonesia_channel": [
        "restreamer.indonusa.id:8443/",
    ],
    "sin_po_tv": [
        "vidio.dopaminetv.my.id/vidio/19046/",
    ],
    "mentari_tv": [
        "013tv.com:8080/fungold2023/JqPBmcjWs7DMS4aYz6xbkV/298546",
    ],
    "elshinta": [
        "dens.tv/h/h216/",
    ],
    "al_quran_kareem": [
        "dens.tv/h/h15/",
    ],
    "soccer": [
        "d2xz2v5wuvgur6.cloudfront.net/out/v1/63c0da12bb4d48afbaf053f51dff2353/",
    ],
    "sportstars_1": [
        "d2tjypxxy769fn.cloudfront.net/out/v1/89a6e4261cd7470f83e5869e90440cff/",
    ],
    "sportstars_2": [
        "d3b0v7fggu5zwm.cloudfront.net/out/v1/d2c68a3dfb644808b416bd90dcc92d5f/",
    ],
    "sportstars_3": [
        "d2xz2v5wuvgur6.cloudfront.net/out/v1/6f5596513af749c19d0bcdac013dda3c/",
    ],
    "fight_sport": [
        "dsgtq5sngxkde.cloudfront.net/fightsports/",
    ],
    "motogp": [
        "otte.cache.aiv-cdn.net/bom-nitro/",
    ],
    "fifa_plus_us": [
        "d2w9q46ikgrcwx.cloudfront.net/",
    ],
    "bein_sports_1": [
        "otte.cache.aiv-cdn.net/bom-nitro/",
    ],
    "bein_sports_2": [
        "otte.cache.aiv-cdn.net/bom-nitro/",
    ],
    "bein_sports_3": [
        "otte.cache.aiv-cdn.net/bom-nitro/",
    ],
    "bein_sports_extra": [
        "amagi.tv/playlist.m3u8",
    ],
    "tyc_sports": [
        "45.224.96.220:18000/play/a07y/",
    ],
}

# Pola URL yang diizinkan ikut masuk meski pemeriksaan dari runner gagal (mis. token hdnts / geo-block / ANTV)
GEO_BLOCKED_ALLOW_PATTERNS: tuple[str, ...] = (
    "bandeltv.xyz/sc1980/2025/Kvision/Lama/mpd.php/.mpd?id=10",
    "live.cnnindonesia.com/transtv/",
    "live.cnnindonesia.com/trans7/",
    "video.detik.com/livecnn/",
    "video.detik.com/livecnbc/",
    "poclive.rctiplus.id/",
    "nextgenz.my.id/",
    "astatv.karaa.web.id/",
    "tvratu.my.id/",
)

FORCE_INCLUDE_SLUGS: set[str] = set()

# Khusus CNN, CNBC, & ANTV: ambil 1 server dari sumber "nontontv" (prioritas playlist utama, fallback nontontv lain)
# tanpa melewati cek 200 OK dan wajib ditaruh sebagai Server 1.
# Server 2 & 3 tetap melewati pengujian normal. Channel lain tidak disentuh.
FORCE_NONTONTV_FIRST_SLUGS: set[str] = {
    "cnn_indonesia",
    "cnbc_indonesia",
    "antv",
}

# Dikosongkan agar urutan Server 1 (nontontv) untuk CNN, CNBC, dan ANTV tidak tergeser
PROMOTE_SERVER_TO_FIRST: dict[str, int] = {}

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
    "vidkon.biz.id",
    "down.mpd",
    # Domain langganan HTTP_404 dari log GitHub Actions
    "ogietv.biz.id",
    "hometv.biz.id",
    "beetv.my.id",
]

BLOCKED_REDIRECT_PATTERNS: tuple[str, ...] = (
    "vidkon.biz.id",
    "down.mpd",
)

# Dikosongkan sementara agar endpoint v2 bertoken dari nontontv/premium (bandeltv.xyz) ikut dites
BLOCKED_LICENSE_PATTERNS: tuple[str, ...] = ()

# Pola domain HLS non-DRM yang kadang salah diberi tag #KODIPROP di playlist publik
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
MPD_STATIC_RE = re.compile(
    r'<mpd\b[^>]*\btype\s*=\s*["\']static["\']', re.IGNORECASE | re.DOTALL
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
    ("BN TV", "bn_tv", ["bn tv", "bntv"]),
    ("JOWO TV", "jowo_tv", ["jowo tv", "jowotv"]),
    ("MIC TV", "mic_tv", ["mic tv", "music information channel"]),
    ("THE INDONESIA CHANNEL", "the_indonesia_channel", ["the indonesia channel"]),
    ("SIN PO TV", "sin_po_tv", ["sin po tv", "sinpo tv", "sinpo"]),
    ("MENTARI TV", "mentari_tv", ["mentari tv", "mentaritv"]),
    ("ELSHINTA", "elshinta", ["elshinta", "elsinta", "elshinta tv"]),
    ("AL QURAN KAREEM", "al_quran_kareem", ["al quran kareem", "alquran kareem", "quran kareem"]),
    ("SOCCER", "soccer", ["soccer", "soccer channel"]),
    ("SPORTSTARS 1", "sportstars_1", ["sportstars 1", "sportstars1", "sportstar 1", "starsport 1", "star sports 1"]),
    ("SPORTSTARS 2", "sportstars_2", ["sportstars 2", "sportstars2", "sportstar 2", "starsport 2", "star sports 2"]),
    ("SPORTSTARS 3", "sportstars_3", ["sportstars 3", "sportstars3", "sportstar 3", "starsport 3", "star sports 3"]),
    ("FIGHT SPORT", "fight_sport", ["fight sport", "fight sports", "fightsports"]),
    ("MOTOGP", "motogp", ["motogp", "moto gp"]),
    ("FIFA+ US", "fifa_plus_us", ["fifa+ us", "fifa plus us", "fifa+"]),
    ("BEIN SPORTS 1", "bein_sports_1", ["bein sports 1", "bein sport 1"]),
    ("BEIN SPORTS 2", "bein_sports_2", ["bein sports 2", "bein sport 2"]),
    ("BEIN SPORTS 3", "bein_sports_3", ["bein sports 3", "bein sport 3"]),
    ("BEIN SPORTS EXTRA", "bein_sports_extra", ["bein sports extra", "bein sports xtra"]),
    ("SPOTV", "spotv", ["spotv", "spotv 1"]),
    ("SPOTV 2", "spotv_2", ["spotv 2", "spotv2"]),
    ("TYC SPORTS", "tyc_sports", ["tyc sports", "tyc sport"]),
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
    "BN TV",
    "JOWO TV",
    "MIC TV",
    "THE INDONESIA CHANNEL",
    "SIN PO TV",
    "MENTARI TV",
    "ELSHINTA",
    "AL QURAN KAREEM",
    "SOCCER",
    "SPORTSTARS 1",
    "SPORTSTARS 2",
    "SPORTSTARS 3",
    "FIGHT SPORT",
    "MOTOGP",
    "FIFA+ US",
    "BEIN SPORTS 1",
    "BEIN SPORTS 2",
    "BEIN SPORTS 3",
    "BEIN SPORTS EXTRA",
    "SPOTV",
    "SPOTV 2",
    "TYC SPORTS",
}

MANUAL_LOGO_OVERRIDES: dict[str, str] = {}

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)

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

    if not t and not g:
        return None

    if any(pat in combined for pat in BLOCKED_URL_PATTERNS):
        return None

    if "ugtv" in combined or "gunadarma" in combined:
        return None

    if FOREIGN_COUNTRY_PREFIX_RE.match(raw_title.strip()):
        return None

    # beIN Sports
    if re.search(r"\bbein\s*sports?\s*e?xtra\b", t):
        return "BEIN SPORTS EXTRA"
    if not FOREIGN_BEIN_MARKERS_RE.search(t):
        if re.search(r"\bbein\s*sports?\s*1\b(?!\d)", t):
            return "BEIN SPORTS 1"
        if re.search(r"\bbein\s*sports?\s*2\b(?!\d)", t):
            return "BEIN SPORTS 2"
        if re.search(r"\bbein\s*sports?\s*3\b(?!\d)", t):
            return "BEIN SPORTS 3"

    if re.search(r"\btyc\s*sports?\b", t):
        return "TYC SPORTS"

    if re.search(r"\bspotv\s*2\b", t):
        return "SPOTV 2"
    if re.search(r"\bspotv(?:\s*1)?\b", t):
        return "SPOTV"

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
    if re.search(r"\b(bn\s*tv|bntv)\b", t):
        return "BN TV"
    if re.search(r"\b(jowo\s*tv|jowotv)\b", t):
        return "JOWO TV"
    if re.search(r"\b(mic\s*tv|music\s*information\s*channel)\b", t):
        return "MIC TV"
    if re.search(r"\bthe\s*indonesia\s*channel\b", t):
        return "THE INDONESIA CHANNEL"
    if re.search(r"\bsin\s*po(?:\s*tv)?\b", t):
        return "SIN PO TV"
    if re.search(r"\bmentari(?:\s*tv)?\b", t):
        return "MENTARI TV"
    if re.search(r"\belsh?inta(?:\s*tv)?\b", t):
        return "ELSHINTA"
    if re.search(r"\bal\s*quran\s*kareem\b", t):
        return "AL QURAN KAREEM"
    if re.search(r"\bsport\s*stars?\s*1\b|\bstar\s*sports?\s*1\b", t):
        return "SPORTSTARS 1"
    if re.search(r"\bsport\s*stars?\s*2\b|\bstar\s*sports?\s*2\b", t):
        return "SPORTSTARS 2"
    if re.search(r"\bsport\s*stars?\s*3\b|\bstar\s*sports?\s*3\b", t):
        return "SPORTSTARS 3"
    if re.search(r"\bfight\s*sports?\b", t):
        return "FIGHT SPORT"
    if re.search(r"\bmoto\s*gp\b", t):
        return "MOTOGP"
    if re.search(r"\bfifa\+\s*us\b|\bfifa\s*plus\s*us\b", t):
        return "FIFA+ US"
    if re.search(r"^soccer(?:\s+channel)?$", t):
        return "SOCCER"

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
    # Pisahkan URL stream yang menempel langsung di akhir baris #EXTVLCOPT:http-user-agent=...
    cleaned_text = re.sub(
        r"(#EXTVLCOPT:http-user-agent=[^\n]+?)\s+(https?://\S+)",
        r"\1\n\2",
        cleaned_text,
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
    if slug == "bn_tv":
        return bool(re.search(r"\b(bn\s*tv|bntv)\b", combined))
    if slug == "jowo_tv":
        return bool(re.search(r"\b(jowo\s*tv|jowotv)\b", combined))
    if slug == "mic_tv":
        return bool(re.search(r"\b(mic\s*tv|music\s*information\s*channel)\b", combined))
    if slug == "the_indonesia_channel":
        return bool(re.search(r"\bthe\s*indonesia\s*channel\b", combined))
    if slug == "sin_po_tv":
        return bool(re.search(r"\bsin\s*po(?:\s*tv)?\b", combined))
    if slug == "mentari_tv":
        return bool(re.search(r"\bmentari(?:\s*tv)?\b", combined))
    if slug == "elshinta":
        return bool(re.search(r"\belsh?inta(?:\s*tv)?\b", combined))
    if slug == "al_quran_kareem":
        return bool(re.search(r"\bal\s*quran\s*kareem\b", combined))
    if slug == "soccer":
        return bool(re.search(r"\bsoccer\s*channel\b", combined))
    if slug == "sportstars_1":
        return bool(re.search(r"\bsport\s*stars?\s*1\b", combined))
    if slug == "sportstars_2":
        return bool(re.search(r"\bsport\s*stars?\s*2\b", combined))
    if slug == "sportstars_3":
        return bool(re.search(r"\bsport\s*stars?\s*3\b", combined))
    if slug == "fight_sport":
        return bool(re.search(r"\bfight\s*sports?\b", combined))
    if slug == "motogp":
        return bool(re.search(r"\bmoto\s*gp\b", combined))
    if slug == "fifa_plus_us":
        return bool(re.search(r"\bfifa\+\b", combined))
    if slug == "bein_sports_extra":
        return bool(re.search(r"\bbein\s*sports?\s*e?xtra\b", combined))
    if slug in ("bein_sports_1", "bein_sports_2", "bein_sports_3"):
        num = slug.rsplit("_", 1)[1]
        if FOREIGN_BEIN_MARKERS_RE.search(combined):
            return False
        return bool(re.search(rf"\bbein\s*sports?\s*{num}\b(?!\d)", combined))
    if slug == "spotv_2":
        return bool(re.search(r"\bspotv\s*2\b", combined))
    if slug == "spotv":
        return bool(re.search(r"\bspotv(?:\s*1)?\b", combined)) and not bool(
            re.search(r"\bspotv\s*2\b", combined)
        )
    if slug == "tyc_sports":
        return bool(re.search(r"\btyc\s*sports?\b", combined))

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
            and (
                "#ext-x-stream-inf" in txt
                or "#ext-x-targetduration" in txt
                or "#EXTINF" in sample_text
            )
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
            final_url_low = (r.url or "").lower()
            if any(bp in final_url_low for bp in BLOCKED_REDIRECT_PATTERNS):
                return status, "REDIRECT_OFFLINE", False

            if status in (404, 410):
                return status, f"HTTP_{status}", False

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
                if MPD_STATIC_RE.search(sample):
                    return status, "MPD_STATIC", False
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


def _priority_rank(slug: str, url: str) -> int:
    patterns = PREFERRED_SERVER_PATTERNS.get(slug)
    if not patterns:
        return 999
    u_low = url.lower()
    for idx, pat in enumerate(patterns):
        if pat.lower() in u_low:
            return idx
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

    per_channel_raw: dict[str, list[dict]] = {}
    items_to_check: list[dict] = []
    bypass_item_by_slug: dict[str, tuple[str, str]] = {}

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

        # Khusus CNN, CNBC, & ANTV: pilih 1 kandidat nontontv (prioritas "nontontv" utama, lalu "nontontv_*")
        # untuk bypass di Server 1 saja. Server 2 & 3 tetap melewati pengujian normal.
        bypass_key = None
        if slug in FORCE_NONTONTV_FIRST_SLUGS:
            nontontv_exact = [x for x in raw_list if x.get("source") == "nontontv"]
            nontontv_any = [
                x for x in raw_list if str(x.get("source", "")).startswith("nontontv")
            ]
            chosen = nontontv_exact[0] if nontontv_exact else (nontontv_any[0] if nontontv_any else None)
            if chosen:
                bypass_key = (chosen["url"], (chosen.get("license_key") or "").strip().lower())
                bypass_item_by_slug[slug] = bypass_key

        for item in raw_list:
            dedupe_k = (item["url"], (item.get("license_key") or "").strip().lower())
            if bypass_key and dedupe_k == bypass_key:
                continue
            items_to_check.append(item)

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
        forced_first_servers = []
        active_servers = []
        forced_servers = []
        skipped_bad = 0
        m3u_logo = ""
        bypass_key = bypass_item_by_slug.get(slug)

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

            # KHUSUS CNN, CNBC, & ANTV: 1 server terpilih dari nontontv langsung sebagai Server 1 tanpa cek 200 OK
            if bypass_key and dedupe_key == bypass_key and not forced_first_servers:
                forced_first_servers.append(
                    {
                        "label": f"{item['source']} (BYPASS)",
                        "source": item["source"],
                        "url": item["url"],
                        "referer": item["referer"],
                        "user_agent": item["user_agent"],
                        "drm": item["has_drm"],
                        "license_key": item.get("license_key", ""),
                        "http_status": 0,
                        "content_type": "BYPASS",
                    }
                )
                continue

            status, ct, playable = url_check_map.get(_item_check_key(item), (0, "ERR", False))
            # Buang otomatis semua link mati permanen maupun manifest/DRM rusak
            if ct in ("REDIRECT_OFFLINE", "HTTP_404", "HTTP_410", "MPD_STATIC", "KID_MISMATCH", "MPD_DRM_NO_KEY"):
                skipped_bad += 1
                skip_logs.append(f"[{ct}] [{slug}] {item['source']} -> {item['url']}")
                continue

            server_obj = {
                "label": f"{item['source']} ({status})",
                "source": item["source"],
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
            elif (
                slug in FORCE_INCLUDE_SLUGS
                or item.get("source") == "backup"
                or _is_geo_blocked_allowed(item["url"])
            ):
                # Hanya izinkan cadangan yang memang geo-block/backup terverifikasi
                forced_servers.append(server_obj)
            else:
                skipped_bad += 1

        # Urutkan server biasa (yang melewati pengujian normal) untuk Server 2 & 3
        other_servers = active_servers + forced_servers
        other_servers.sort(
            key=lambda s: (
                0 if s["http_status"] == 200 else 1,                                # 1. Wajib 200 OK paling atas
                0 if str(s.get("source", "")).startswith("nontontv") else 1,        # 2. Semua sumber nontontv prioritas utama
                _priority_rank(slug, s["url"]),                                     # 3. Pola prioritas URL
                _drm_rank(s),                                                       # 4. Non-DRM dulu baru DRM
            )
        )

        # Gabungkan: forced_first_servers (1 server nontontv bypass) selalu di paling atas (Server 1)
        servers_final = forced_first_servers + other_servers

        # Pindahkan posisi server tertentu ke urutan pertama (Server 1) jika masih ada di config
        target_pos = PROMOTE_SERVER_TO_FIRST.get(slug)
        if target_pos and len(servers_final) >= target_pos:
            promoted = servers_final.pop(target_pos - 1)
            servers_final.insert(0, promoted)

        # Pangkas supaya maksimal 3 server terbaik saja per channel
        servers_final = servers_final[:MAX_SERVERS_PER_CHANNEL]

        for idx, srv in enumerate(servers_final, start=1):
            srv["label"] = f"Server {idx} · {srv['label']}"
            srv.pop("source", None)

        api_logo = auto_logos.get(slug, "")
        override_logo = MANUAL_LOGO_OVERRIDES.get(slug, "").strip()
        final_logo = override_logo or api_logo or m3u_logo

        ch_status = "active" if servers_final else "needs_check"
        skip_note = f" | skip_bad: {skipped_bad}" if skipped_bad else ""
        print(
            f"- {label:<22} | {ch_status:<11} | "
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
        print("\n=== Dilewati otomatis (REDIRECT_OFFLINE / HTTP_404 / HTTP_410 / MPD rusak) ===")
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
