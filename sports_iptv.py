# ==============================================================================
# SPORTS_IPTV.PY - AGGREGATOR SPORTS IPTV -> sports_iptv.json
# ==============================================================================

import ipaddress
import json
import os
import re
from urllib.parse import urlparse

import requests

OUT_FILE = "sports_iptv.json"

DEFAULT_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

CANDIDATE_URLS = [
    "https://raw.githubusercontent.com/rdx-2510/sports-iptv/refs/heads/main/output/matches.json",
    "https://raw.githubusercontent.com/rdx-2510/sports-iptv/refs/heads/main/matches.json",
]

BLOCKED_DOMAINS = (
    "ftpbdlive",
    "circleftp",
    "bdiptv",
    "discoveryftp",
    "iccftp",
    "dflix",
    "samonline",
)

NON_FOOTBALL_HINTS = (
    "basketball",
    "nba",
    "wnba",
    "volleyball",
    "tennis",
    "atp",
    "wta",
    "hockey",
    "nhl",
    "baseball",
    "mlb",
    "nfl",
    "rugby",
    "cricket",
    "badminton",
    "ufc",
    "mma",
    "boxing",
    "motogp",
    "formula 1",
    "esports",
)


def _extract_origin(referer: str) -> str:
  if not referer or not str(referer).startswith("http"):
    return ""
  try:
    p = urlparse(str(referer).strip())
    if p.scheme and p.netloc:
      return f"{p.scheme}://{p.netloc}"
  except Exception:
    pass
  return ""


def _is_blocked_url(url: str) -> bool:
  try:
    p = urlparse(url)
  except Exception:
    return True
  if p.scheme not in ("http", "https"):
    return True
  host = (p.hostname or "").lower().strip()
  if not host or host == "localhost":
    return True
  if any(d in host for d in BLOCKED_DOMAINS):
    return True
  try:
    ip = ipaddress.ip_address(host)
    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
    ):
      return True
  except ValueError:
    pass
  return False


def _clean_title(title: str) -> str:
  name = str(title or "").strip()
  name = re.sub(r"^\d+\s*[.\-)\]]\s*", "", name)
  name = re.sub(r"\(\s*bdix\s*\)", "", name, flags=re.IGNORECASE)
  name = re.sub(r"\s+", " ", name).strip(" -|")
  return name or "SPT"


def _split_teams(title: str):
  clean = re.sub(r"^(?:\d{1,2}[:.]\d{2}\s*\|\s*)+", "", str(title or "")).strip()
  for sep in (" vs ", " v ", " - "):
    if sep in clean.lower():
      parts = re.split(re.escape(sep), clean, maxsplit=1, flags=re.IGNORECASE)
      if len(parts) == 2:
        return parts[0].strip(), parts[1].strip()
  return "", ""


def _is_football(item: dict) -> bool:
  sport = str(item.get("sport_name") or item.get("sport") or "").lower()
  cat = str(item.get("category") or item.get("Category") or "").lower()
  title = str(
      item.get("title") or item.get("event_name") or item.get("name") or ""
  ).lower()
  if cat and cat not in ("football", "soccer"):
    return False
  combined = f"{sport} {cat} {title}"
  return not any(k in combined for k in NON_FOOTBALL_HINTS)


def _normalize_streams(item: dict) -> list:
  out = []
  seen = set()

  raw_streams = (
      item.get("stream_ads")
      or item.get("streams")
      or item.get("channels")
      or []
  )
  if isinstance(raw_streams, list):
    for s in raw_streams:
      if isinstance(s, dict):
        url = str(s.get("stream_url") or s.get("url") or "").strip()
        if not url.startswith("http") or url in seen or _is_blocked_url(url):
          continue
        headers = s.get("headers") if isinstance(s.get("headers"), dict) else {}
        ref = str(
            s.get("referer")
            or headers.get("Referer")
            or headers.get("referer")
            or ""
        ).strip()
        orig = (
            str(
                s.get("origin")
                or headers.get("Origin")
                or headers.get("origin")
                or ""
            ).strip()
            or _extract_origin(ref)
        )
        ua = str(
            s.get("user_agent")
            or headers.get("User-Agent")
            or headers.get("user-agent")
            or DEFAULT_UA
        ).strip()
        entry = {
            "channel_name": _clean_title(
                s.get("channel_name") or s.get("title") or s.get("name") or "SPT"
            ),
            "stream_url": url,
            "referer": ref,
            "origin": orig,
            "user_agent": ua,
        }
        kid = str(s.get("kid") or "").strip()
        key = str(s.get("key") or "").strip()
        if kid and key:
          entry["kid"] = kid
          entry["key"] = key
        out.append(entry)
        seen.add(url)
      elif (
          isinstance(s, str)
          and s.startswith("http")
          and s not in seen
          and not _is_blocked_url(s)
      ):
        out.append({
            "channel_name": "SPT",
            "stream_url": s.strip(),
            "referer": "",
            "origin": "",
            "user_agent": DEFAULT_UA,
        })
        seen.add(s.strip())

  players = item.get("players")
  if isinstance(players, list):
    for p in players:
      if not isinstance(p, dict):
        continue
      p_name = _clean_title(p.get("name") or p.get("server") or "SPT")
      urls = p.get("stream_urls") or []
      if not urls and p.get("url"):
        urls = [p["url"]]
      s_headers = (
          p.get("stream_headers")
          if isinstance(p.get("stream_headers"), dict)
          else {}
      )
      for u in urls:
        if (
            not isinstance(u, str)
            or not u.startswith("http")
            or u in seen
            or _is_blocked_url(u)
        ):
          continue
        h = s_headers.get(u) if isinstance(s_headers.get(u), dict) else {}
        ref = str(
            h.get("Referer") or h.get("referer") or p.get("referer") or ""
        ).strip()
        orig = (
            str(
                h.get("Origin") or h.get("origin") or p.get("origin") or ""
            ).strip()
            or _extract_origin(ref)
        )
        ua = str(
            h.get("User-Agent")
            or h.get("user-agent")
            or p.get("user_agent")
            or DEFAULT_UA
        ).strip()
        out.append({
            "channel_name": p_name,
            "stream_url": u.strip(),
            "referer": ref,
            "origin": orig,
            "user_agent": ua,
        })
        seen.add(u.strip())

  return out


def fetch_source_matches():
  for url in CANDIDATE_URLS:
    try:
      resp = requests.get(url, timeout=20)
      if resp.status_code != 200:
        print(f"[!] {url} -> HTTP {resp.status_code}")
        continue
      data = resp.json()
      items = (
          data.get("matches", [])
          if isinstance(data, dict)
          else (data if isinstance(data, list) else [])
      )
      if items:
        print(f"[OK] Ambil {len(items)} item dari {url}")
        return items
    except Exception as e:
      print(f"[!] Gagal baca {url}: {e}")
  return []


def load_fallback_matches():
  if not os.path.exists(OUT_FILE):
    return []
  try:
    with open(OUT_FILE, "r", encoding="utf-8") as f:
      data = json.load(f)
    if isinstance(data, dict) and isinstance(data.get("matches"), list):
      return data["matches"]
  except Exception as e:
    print(f"[!] Gagal baca fallback {OUT_FILE}: {e}")
  return []


def main():
  raw_items = fetch_source_matches()
  normalized = []
  seen_pairs = set()

  for item in raw_items:
    if not isinstance(item, dict) or not _is_football(item):
      continue
    title = str(
        item.get("title") or item.get("event_name") or item.get("name") or ""
    ).strip()
    team_a = str(item.get("teamA") or item.get("team1") or "").strip()
    team_b = str(item.get("teamB") or item.get("team2") or "").strip()
    if not team_a or not team_b:
      team_a, team_b = _split_teams(title)
    if not team_a or not team_b:
      continue

    streams = _normalize_streams(item)
    if not streams:
      continue

    ts_raw = (
        item.get("timestamp")
        or item.get("start_timestamp_ms")
        or item.get("startTime")
        or ""
    )
    pair_key = f"{team_a.lower()}|{team_b.lower()}|{ts_raw}"
    if pair_key in seen_pairs:
      continue
    seen_pairs.add(pair_key)

    ts_val = item.get("timestamp")
    if ts_val is None and item.get("start_timestamp_ms") is not None:
      try:
        ts_int = int(item["start_timestamp_ms"])
        ts_val = ts_int // 1000 if ts_int > 10**11 else ts_int
      except (TypeError, ValueError):
        ts_val = None

    entry = {
        "sport_name": "football",
        "title": title or f"{team_a} vs {team_b}",
        "teamA": team_a,
        "teamB": team_b,
        "league": str(
            item.get("event_name") or item.get("league") or item.get("category") or ""
        ).strip(),
        "streams": streams,
    }
    if ts_val is not None:
      entry["timestamp"] = ts_val
    for k in ("startTime", "date", "time", "status"):
      if item.get(k) is not None:
        entry[k] = item[k]
    normalized.append(entry)

  if not normalized:
    fallback = load_fallback_matches()
    if fallback:
      print(
          f"[i] Sumber kosong/gagal, pertahankan {len(fallback)} item lama di"
          f" {OUT_FILE}."
      )
      normalized = fallback
    else:
      print(
          "[!] Tidak ada data baru maupun fallback; tulis matches kosong agar"
          " struktur valid."
      )

  with open(OUT_FILE, "w", encoding="utf-8") as f:
    json.dump({"matches": normalized}, f, ensure_ascii=False, indent=2)

  print(f"[DONE] {OUT_FILE} tersimpan ({len(normalized)} match).")


if __name__ == "__main__":
  main()
