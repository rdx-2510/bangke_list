import json
import os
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

TARGET_CHANNELS = [
    ("TRANSTV", "transtv", ["trans tv", "transtv"]),
    ("TRANS7", "trans7", ["trans7", "trans 7"]),
    ("TVONE", "tvone", ["tvone", "tv one"]),
    ("ANTV", "antv", ["antv"]),
    ("SCTV", "sctv", ["sctv"]),
    ("RCTI", "rcti", ["rcti"]),
    ("MNCTV", "mnctv", ["mnctv", "mnc tv"]),
    ("METROTV", "metrotv", ["metro tv", "metrotv"]),
    ("GTV", "gtv", ["gtv"]),
    ("CNN INDONESIA", "cnn_indonesia", ["cnn indonesia", "cnn"]),
    ("TVRI SPORTS", "tvri_sports", ["tvri sport", "tvri sports"]),
    ("TVRI NASIONAL", "tvri_nasional", ["tvri nasional", "tvri"]),
    ("INDOSIAR", "indosiar", ["indosiar"]),
    ("KOMPASTV", "kompastv", ["kompas tv", "kompastv"]),
    ("MOJI TV", "moji_tv", ["moji", "moji tv", "o channel", "ochannel"]),
]

DEFAULT_UA = (
    "Mozilla/5.0 (Linux; Android 13; Mobile) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Mobile Safari/537.36"
)


def parse_extinf_attrs(extinf_line: str):
    title = extinf_line.split(",", 1)[-1].strip()
    ref = ""
    ua = ""

    lower_line = extinf_line.lower()
    for key in ('http-referrer="', 'http-referrar="'):
        if key in lower_line:
            idx = lower_line.find(key) + len(key)
            ref = extinf_line[idx:].split('"', 1)[0].strip()
            break

    ua_key = 'http-user-agent="'
    if ua_key in lower_line:
        idx = lower_line.find(ua_key) + len(ua_key)
        ua = extinf_line[idx:].split('"', 1)[0].strip()

    return title, ref, ua


def match_channel(raw_title: str, url: str):
    t = raw_title.lower()
    u = url.lower()

    if "ugtv" in t or "ugtv" in u or "gunadarma" in t or "gunadarma" in u:
        return None

    if "tvri" in t or "tvri" in u:
        if any(k in t or k in u for k in ["sport", "sports", "sporthd"]):
            return "TVRI SPORTS"
        return "TVRI NASIONAL"

    for label, _, keywords in TARGET_CHANNELS:
        if label in ("TVRI SPORTS", "TVRI NASIONAL"):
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
        "banten", "yogyakarta", "jogja", "kalimantan", "sulawesi", "sumatera"
    ]
    return any(m in combined for m in regional_markers)


def parse_m3u(text: str, source_name: str):
    candidates = []
    title = ""
    ua = ""
    ref = ""
    has_drm = False

    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#EXTINF:"):
            title, attr_ref, attr_ua = parse_extinf_attrs(s)
            ua = attr_ua
            ref = attr_ref
            has_drm = False
        elif s.startswith("#EXTVLCOPT:http-user-agent="):
            ua = s.split("=", 1)[1].strip()
        elif s.startswith("#EXTVLCOPT:http-referrer=") or s.startswith("#EXTVLCOPT:http-referrar="):
            ref = s.split("=", 1)[1].strip()
        elif s.startswith("#KODIPROP:") and ("license_type" in s or "drm" in s.lower()):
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
                        "has_drm": has_drm,
                    }
                )
            title = ""
            ua = ""
            ref = ""
            has_drm = False

    return candidates


def check_url(item: dict):
    headers = {"User-Agent": item["user_agent"]}
    if item["referer"]:
        headers["Referer"] = item["referer"]
        headers["Origin"] = item["referer"].rstrip("/")

    try:
        r = requests.get(item["url"], headers=headers, stream=True, timeout=10)
        status = r.status_code
        ct = r.headers.get("Content-Type", "-")
        r.close()
        return status, ct
    except Exception:
        return 0, "ERR"


def main():
    all_items = []
    for src_name, src_url in SOURCES:
        try:
            resp = requests.get(src_url, headers={"User-Agent": DEFAULT_UA}, timeout=20)
            print(f"[{src_name}] HTTP {resp.status_code}")
            if resp.status_code == 200:
                found = parse_m3u(resp.text, src_name)
                print(f"  -> Kandidat cocok: {len(found)}")
                all_items.extend(found)
        except Exception as e:
            print(f"[{src_name}] Gagal ambil: {e}")

    output_channels = []
    print("\n=== Rekap 15 Channel TV Nasional ===")

    for label, slug, _ in TARGET_CHANNELS:
        raw_list = [x for x in all_items if x["label"] == label]

        if label == "TVRI NASIONAL":
            non_reg = [x for x in raw_list if not is_regional_tvri(x["raw_title"], x["url"])]
            reg = [x for x in raw_list if is_regional_tvri(x["raw_title"], x["url"])]
            raw_list = non_reg if non_reg else reg

        seen_urls = set()
        active_servers = []
        backup_servers = []

        for item in raw_list:
            if item["url"] in seen_urls:
                continue
            seen_urls.add(item["url"])

            status, ct = check_url(item)
            server_obj = {
                "label": f"{item['source']} ({status})",
                "url": item["url"],
                "referer": item["referer"],
                "user_agent": item["user_agent"],
                "drm": item["has_drm"],
                "http_status": status,
                "content_type": ct,
            }

            if status == 200:
                active_servers.append(server_obj)
            else:
                backup_servers.append(server_obj)

        active_servers.sort(key=lambda s: (1 if s["drm"] else 0))
        servers_final = active_servers + backup_servers

        for idx, srv in enumerate(servers_final, start=1):
            srv["label"] = f"Server {idx} · {srv['label']}"

        ch_status = "active" if active_servers else "needs_check"
        print(
            f"- {label:<14} | {ch_status:<11} | "
            f"200: {len(active_servers)} | total: {len(servers_final)}"
        )

        output_channels.append(
            {
                "id": slug,
                "name": label,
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
