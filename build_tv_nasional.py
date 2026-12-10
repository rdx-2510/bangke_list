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

IPTV_ORG_CHANNELS_URL = "https://iptv-org.github.io/api/channels.json"
IPTV_ORG_LOGOS_URL = "https://iptv-org.github.io/api/logos.json"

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
    logo = ""
    has_drm = False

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
                        "logo": logo,
                        "has_drm": has_drm,
                    }
                )
            title = ""
            ua = ""
            ref = ""
            logo = ""
            has_drm = False

    return candidates


def fetch_iptv_org_logos() -> dict:
    """Ambil peta logo otomatis dari API publik iptv-org per slug channel."""
    logo_map = {}
    try:
        ch_resp = requests.get(
            IPTV_ORG_CHANNELS_URL, headers={"User-Agent": DEFAULT_UA}, timeout=20
        )
        lg_resp = requests.get(
            IPTV_ORG_LOGOS_URL, headers={"User-Agent": DEFAULT_UA}, timeout=20
        )
        if ch_resp.status_code != 200 or lg_resp.status_code != 200:
            return logo_map

        channels_data = ch_resp.json()
        logos_data = lg_resp.json()

        # Petakan channel id -> daftar nama/alias di negara ID
        id_to_names = {}
        for ch in channels_data:
            cid = ch.get("id", "")
            if not cid:
                continue
            names = [ch.get("name", "")] + (ch.get("alt_names") or [])
            id_to_names[cid] = [n.lower() for n in names if n]

        # Kumpulkan kandidat logo per channel id
        logos_by_cid = {}
        for lg in logos_data:
            cid = lg.get("channel", "")
            url = lg.get("url", "")
            if cid and url:
                logos_by_cid.setdefault(cid, []).append(lg)

        for label, slug, keywords in TARGET_CHANNELS:
            matched_cids = []
            for cid, names in id_to_names.items():
                combined_names = " ".join(names)
                if slug == "tvri_sports":
                    if "tvri" in combined_names and "sport" in combined_names:
                        matched_cids.append(cid)
                elif slug == "tvri_nasional":
                    if "tvri" in combined_names and "sport" not in combined_names:
                        matched_cids.append(cid)
                else:
                    if any(kw in combined_names for kw in keywords):
                        matched_cids.append(cid)

            candidates = []
            for cid in matched_cids:
                for lg in logos_by_cid.get(cid, []):
                    fmt = (lg.get("format") or "").lower()
                    url = lg.get("url", "")
                    # Hindari SVG bila memungkinkan karena lebih mudah di-render ImageView biasa
                    if fmt == "svg" or url.lower().endswith(".svg"):
                        continue
                    # Prioritaskan logo terang/putih untuk latar gelap BangkeTV
                    tags = " ".join([str(lg.get("tags") or ""), str(url)]).lower()
                    score = 0
                    if "white" in tags or "light" in tags:
                        score -= 2
                    if (lg.get("width") or 0) >= 200:
                        score -= 1
                    candidates.append((score, url))

            if candidates:
                candidates.sort(key=lambda x: x[0])
                logo_map[slug] = candidates[0][1]

    except Exception as e:
        print(f"[logo_api] Gagal ambil logo otomatis: {e}")

    return logo_map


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

    auto_logos = fetch_iptv_org_logos()
    print(f"[logo_api] Logo otomatis terpetakan: {len(auto_logos)}/15 channel")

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
        m3u_logo = ""

        for item in raw_list:
            if not m3u_logo and item.get("logo"):
                m3u_logo = item["logo"]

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

        final_logo = m3u_logo or auto_logos.get(slug, "")
        ch_status = "active" if active_servers else "needs_check"
        print(
            f"- {label:<14} | {ch_status:<11} | "
            f"200: {len(active_servers)} | logo: {'ya' if final_logo else 'kosong'}"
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
