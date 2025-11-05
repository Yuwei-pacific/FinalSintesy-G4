# test_gdelt.py
# -*- coding: utf-8 -*-
import argparse, json, re, time
from datetime import datetime
import requests

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17 Safari/605.1.15"
TIMEOUT = (12, 25)  # (connect, read)
RETRIES = 2
SLEEP_BETWEEN = 0.8  # seconds

LANG_MAP_GDELT = {"en": "English", "ko": "Korean", "zh": "Chinese", "ja": "Japanese"}

def month_slices(year):
    for m in range(1, 13):
        sdt = datetime(year, m, 1, 0, 0, 0)
        if m == 12:
            edt = datetime(year + 1, 1, 1, 0, 0, 0)
        else:
            edt = datetime(year, m + 1, 1, 0, 0, 0)
        yield sdt, edt

def gdelt_url(query, sdt, edt, maxrecords=250):
    fmt = "%Y%m%d%H%M%S"
    params = {
        "query": query,
        "mode": "ArtList",
        "format": "json",
        "maxrecords": str(maxrecords),
        "startdatetime": sdt.strftime(fmt),
        "enddatetime": edt.strftime(fmt),
        "sort": "datedesc",
    }
    from urllib.parse import urlencode
    return "https://api.gdeltproject.org/api/v2/doc/doc?" + urlencode(params)

def simplify_for_gdelt(q: str) -> str:
    s = q
    s = re.sub(r'\bintitle:\S+', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'[-"]', ' ', s)
    s = re.sub(r'\b(AND|OR|NOT)\b', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'[()]', ' ', s)
    s = re.sub(r'\s+', ' ', s).strip()
    return s if len(s) >= 3 else "mukbang"

def fetch_json(url):
    last_err = None
    for i in range(1, RETRIES + 2):
        try:
            r = requests.get(url, headers={"User-Agent": UA}, timeout=TIMEOUT)
            ct = r.headers.get("Content-Type", "")
            txt = (r.text or "").strip()
            print(f"HTTP {r.status_code} | CT={ct} | bytes={len(txt)} | url={url[:120]}")
            print(f"Snippet: {txt[:200]!r}")
            if r.status_code != 200:
                last_err = f"HTTP {r.status_code}"
                time.sleep(SLEEP_BETWEEN)
                continue
            if "json" not in ct.lower():
                last_err = f"Non-JSON content-type: {ct}"
                time.sleep(SLEEP_BETWEEN)
                continue
            try:
                return r.json()
            except Exception as e:
                try:
                    return json.loads(txt)
                except Exception as e2:
                    last_err = f"JSON parse error: {e2}"
                    time.sleep(SLEEP_BETWEEN)
                    continue
        except Exception as e:
            last_err = f"Request error: {e}"
            time.sleep(SLEEP_BETWEEN)
            continue
    print(f"[!] fetch_json failed: {last_err}")
    return None

def main():
    ap = argparse.ArgumentParser(description="Test GDELT 2.1 Doc API JSON output with monthly slices.")
    ap.add_argument("--q", default='(mukbang OR "eating livestream")', help="query string")
    ap.add_argument("--year", type=int, default=2018, help="year, e.g., 2018")
    ap.add_argument("--lang", default="en", choices=["en", "ko", "zh", "ja"], help="language for local filter")
    args = ap.parse_args()

    q = simplify_for_gdelt(args.q)
    lang_name = LANG_MAP_GDELT.get(args.lang, "English").lower()

    total = 0
    urls_hit = 0

    print(f"=== GDELT test ===")
    print(f"query (simplified): {q}")
    print(f"year: {args.year} | lang_filter(local): {lang_name}")

    for sdt, edt in month_slices(args.year):
        url = gdelt_url(q, sdt, edt)
        urls_hit += 1
        data = fetch_json(url)
        if not data or "articles" not in data or not data["articles"]:
            print(f"[{sdt:%Y-%m}] No articles.\n")
            continue

        # local language filter
        articles = [a for a in data["articles"] if str(a.get("language", "")).lower() == lang_name]
        total += len(articles)

        # print a few rows
        print(f"[{sdt:%Y-%m}] got {len(articles)} / {len(data['articles'])} (after lang filter)")
        for a in articles[:3]:
            print("  -", a.get("seendate"), "|", a.get("language"), "|", (a.get("title") or "")[:80])
            print("    ", a.get("url"))
        print()

        time.sleep(SLEEP_BETWEEN)

    print(f"=== SUMMARY ===")
    print(f"months hit: {urls_hit} | total articles (after lang filter): {total}")

if __name__ == "__main__":
    main()