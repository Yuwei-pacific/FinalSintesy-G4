# -*- coding: utf-8 -*-
"""
Mukbang Multilingual News Scraper (2018–2024, Wide-In Ranked-Out)
- Sources: Google News RSS + GDELT 2.1 Doc API (historical-friendly)
- Per language per year: keep top 25 by relevance (new scorer)
- Languages: en, ko, zh, ja

Key changes vs your original:
1) Wide capture: remove hard MUST_KEY filtering at ingestion; keep only time-window checks.
2) New multi-signal relevance scoring (title/summary/url/domain/section/platform),
   ASMR-only downweighting, gentle penalties for competitive-eating terms.
3) First-pass threshold set to 0; final selection is sort-by-score → top 25.
4) Added light logging for GNews fetch counts.
"""

import re, html, time, random, json, feedparser, pandas as pd, requests
from datetime import datetime
from urllib.parse import urlparse, parse_qsl, urlencode, urlunparse, quote, unquote
from difflib import SequenceMatcher
from pathlib import Path
from requests.adapters import HTTPAdapter
from collections import defaultdict

try:
    from urllib3.util.retry import Retry
except Exception:
    from urllib3.util import Retry

# ---------------- Config ----------------
YEARS = range(2018, 2025)                 # 2018-2024
LANGS = ["en", "ko", "zh", "ja"]
TARGET_PER_BUCKET = 25
MIN_RELEVANCE_SCORE = 0  # wide-in: accept all, rank later

OUTPUT_DIR = Path("./mukbang_out")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
CSV_FINAL = OUTPUT_DIR / "mukbang_top25_2018_2024_multisource.csv"

IGNORE_TIME_FILTER = False
GRACE_DAYS = 60  # date padding

CROSS_YEAR_UNIQUE_BY_LANG = True
CROSS_LANGUAGE_UNIQUE = False
LANG_PRIORITY = {"en": 3, "ko": 2, "zh": 1, "ja": 2}

CONNECT_TIMEOUT = 12
READ_TIMEOUT = 25
RETRY_TOTAL = 2
BACKOFF_FACTOR = 1.5
MAX_RETRIES_PER_CALL = 3

UA_POOL = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_4) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.4 Safari/605.1.15",
    "Mozilla/5.0 (X11; Linux x86_64; rv:121.0) Gecko/20100101 Firefox/121.0",
]
HEADERS = {
    "User-Agent": random.choice(UA_POOL),
    "Accept": "application/rss+xml, application/xml, text/xml, application/json, */*",
    "Accept-Language": "en-US,en;q=0.9",
}

SESSION = requests.Session()
retry = Retry(
    total=RETRY_TOTAL,
    backoff_factor=BACKOFF_FACTOR,
    status_forcelist=[429, 500, 502, 503, 504],
    allowed_methods=["GET"],
    raise_on_status=False
)
adapter = HTTPAdapter(max_retries=retry, pool_connections=10, pool_maxsize=10)
SESSION.mount("http://", adapter)
SESSION.mount("https://", adapter)

LANG_SLEEP = {"ja": 2.4, "ko": 2.2, "zh": 2.0, "en": 1.8}

def jitter_sleep_lang(lang):
    base = LANG_SLEEP.get(lang, 1.8)
    time.sleep(base + random.uniform(0, 0.8))

def jitter_small():
    time.sleep(0.5 + random.uniform(0, 0.6))

THIS_YEAR = datetime.now().year

# ---------------- Tiered keywords (for GNews queries) ----------------
TIERED_KEYWORDS = {
    "en": [
        '(intitle:mukbang OR intitle:"eating livestream" OR intitle:"eating live stream") '
        '("YouTuber" OR "streamer" OR "ASMR" OR "video" OR "channel" OR "creator") '
        '-"binge eating disorder" -"eating disorder" -anorexia -bulimia -diet -"weight loss" '
        '-"competitive eating" -"food challenge" -contest',
        '(mukbang OR "eating livestream" OR "mukbang ASMR") '
        '("YouTuber" OR "streamer" OR "creator" OR "influencer" OR "video" OR "channel" OR "trend") '
        '-"binge eating disorder" -anorexia -bulimia -diet',
    ],
    "ko": [
        '(먹방 OR "ASMR 먹방" OR "라이브 먹방") (유튜버 OR 스트리머 OR BJ OR 크리에이터 OR 채널 OR 영상) -폭식증 -섭식장애 -다이어트',
        '먹방 (영상 OR 채널 OR 방송 OR 유튜버 OR 인기 OR 화제) -섭식장애 -다이어트',
    ],
    "zh": [
        '(吃播 OR "直播 吃饭" OR "吃饭 直播" OR 大胃王 OR "吃播 ASMR" OR mukbang) '
        '(主播 OR UP主 OR 网红 OR 博主 OR 视频 OR 频道 OR 平台 OR 直播 OR 热门 OR 话题) '
        '-饮食失调 -厌食症 -贪食症 -暴食症 -减肥',
        '(吃播 OR 大胃王 OR mukbang) (抖音 OR 快手 OR 小红书 OR B站 OR 哔哩哔哩 OR 微博 OR TikTok OR YouTube OR 直播) -饮食失调 -减肥',
    ],
    "ja": [
        '(intitle:モッパン OR intitle:"食べる配信" OR intitle:"食事配信" OR intitle:"大食い配信") '
        '("YouTuber" OR ユーチューバー OR 配信者 OR ストリーマー OR クリエイター OR チャンネル OR 動画 OR ASMR) '
        '-摂食障害 -拒食症 -過食症 -ダイエット -"フードファイト" -"早食い" -"大食い大会"',
        '(モッパン OR "食べる配信" OR "食事配信" OR "モッパン ASMR" OR "ASMR モッパン" OR "大食い配信") '
        '("YouTuber" OR ユーチューバー OR 配信者 OR ストリーマー OR クリエイター OR 動画 OR チャンネル OR トレンド) '
        '-摂食障害 -拒食症 -過食症 -ダイエット -"フードファイト" -"早食い" -"大食い大会"',
    ]
}

# ---------------- Safe simplified query for feeds ----------------
GDELT_SAFE_CORE = {
    "en": ["mukbang", "eating livestream", "eating live stream"],
    "ko": ["먹방"],
    "zh": ["吃播", "大胃王"],
    "ja": ["モッパン", "食事配信", "食べる配信"],
}

def safe_simplify_query(tier_q: str, lang: str) -> str:
    s = tier_q
    s = re.sub(r'\bintitle:\S+', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'["()\-]', ' ', s)
    s = re.sub(r'\b(AND|OR|NOT)\b', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'\s+', ' ', s).strip()
    if len(s) < 3:
        s = " ".join(GDELT_SAFE_CORE.get(lang, ["mukbang"]))
    return s

# ---------------- Region editions ----------------
EN_EDITIONS = [("en-US","US","US:en")]
KO_EDITIONS = [("ko","KR","KR:ko")]
ZH_REGIONS  = [("zh-CN","CN","CN:zh-Hans"), ("zh-TW","TW","TW:zh-Hant"), ("zh-HK","HK","HK:zh-Hant")]
JA_EDITIONS = [("ja","JP","JP:ja")]

def editions_for(lang):
    if lang=="en": return EN_EDITIONS
    if lang=="ko": return KO_EDITIONS
    if lang=="zh": return ZH_REGIONS
    if lang=="ja": return JA_EDITIONS
    return []

# (optional) static sources disabled by default
ENABLE_RECENT_SOURCES_FOR_HISTORICAL = False

# =========== Networking ===========
LAST_503_AT = defaultdict(float)
SKIP_503_SECONDS = 0  # disable silent skip

def safe_fetch(url, key=None, expect_json=False):
    HEADERS["User-Agent"] = random.choice(UA_POOL)
    backoff = BACKOFF_FACTOR
    for retry_i in range(MAX_RETRIES_PER_CALL):
        try:
            r = SESSION.get(url, headers=HEADERS, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
            if r.status_code in (429, 503):
                LAST_503_AT[key or url] = time.time()
                wait = backoff + random.uniform(0, 1.0)
                print(f"  ⏳ {r.status_code} @ {key or url[:80]}，backoff {wait:.1f}s")
                time.sleep(wait); backoff *= 1.5
                continue
            if r.status_code == 200:
                if expect_json:
                    txt = (r.text or "").strip()
                    if len(txt) < 5:
                        return {}
                    try:
                        return r.json()
                    except Exception:
                        try:
                            return json.loads(txt)
                        except Exception:
                            return {}
                else:
                    try:
                        r.encoding = r.apparent_encoding or "utf-8"
                    except Exception:
                        r.encoding = "utf-8"
                    return feedparser.parse(r.text).entries
            else:
                print(f"  ⚠️ HTTP {r.status_code} @ {key or url[:80]}")
                return [] if not expect_json else {}
        except Exception as ex:
            print(f"  ⚠️ Exception {type(ex).__name__}: {ex}")
            time.sleep(backoff + random.uniform(0, 0.6))
            backoff *= 1.5
    return [] if not expect_json else {}

# ---------------- URL builders ----------------

def gnews_url(q_safe, start, end, hl, gl, ceid):
    y0 = int(str(start)[:4]); y1 = int(str(end)[:4])
    query = f"{q_safe} after:{y0}-01-01 before:{y1}-01-01"
    return f"https://news.google.com/rss/search?q={quote(query)}&hl={hl}&gl={gl}&ceid={ceid}"

LANG_MAP_GDELT = {"en":"English", "ko":"Korean", "zh":"Chinese", "ja":"Japanese"}

def gdelt_url(q: str, start_dt: datetime, end_dt: datetime, maxrecords=250):
    fmt = "%Y%m%d%H%M%S"
    params = {
        "query": q,
        "mode": "ArtList",
        "format": "json",
        "maxrecords": str(maxrecords),
        "startdatetime": start_dt.strftime(fmt),
        "enddatetime": end_dt.strftime(fmt),
        "sort": "datedesc"
    }
    return "https://api.gdeltproject.org/api/v2/doc/doc?" + urlencode(params)

# ------- Topic & signals for scoring (new) -------
TOPIC_CORE = {
    "en": [r"\bmukbang\b", r"eating\s+live\s*stream", r"eating\s*livestream"],
    "ko": [r"먹방"],
    "zh": [r"吃播", r"大胃王"],
    "ja": [r"モッパン", r"食べる\s*配信", r"食事\s*配信"],
}
ASMR_TOK = [r"\bASMR\b", r"ASMR"]
EATING_SEMANTICS = {
    "en": [r"\beat(ing)?\b", r"\bfood\b", r"\bnoodle(s)?\b", r"\bseafood\b"],
    "ko": [r"먹", r"음식", r"라면", r"해산물"],
    "zh": [r"吃", r"食物", r"美食", r"面", r"海鲜"],
    "ja": [r"食", r"飯", r"麺", r"海鮮"],
}
URL_POS_TOKENS = [
    "mukbang","%EB%A8%B9%EB%B0%A9","먹방","%E5%90%83%E6%92%AD","吃播",
    "%E3%83%A2%E3%83%83%E3%83%91%E3%83%B3","モッパン",
    "livestream","live","stream","配信","直播","video","channel",
    "youtube","tiktok","bilibili","afreecatv","twitch","instagram","weibo","xiaohongshu","douyin","kuaishou"
]
URL_NEG_TOKENS = [
    "contest","challenge","food-challenge","food_challenge","competition","tournament",
    "フードファイト","早食い","大食い大会","竞吃","比赛"
]
SECTION_POS_HINTS = [
    "entertainment","culture","digital","tech","video","life","lifestyle",
    "social","trend","buzz","youtube","tiktok","bilibili","shorts","creator"
]
PLATFORM_DOMAINS = [
    "youtube.com","youtu.be","tiktok.com","bilibili.com","afreecatv.com",
    "douyin.com","kuaishou.com","instagram.com","weibo.com","xiaohongshu.com","reddit.com"
]

# helpers for scoring

def has_any_pattern(text, patterns):
    for p in patterns:
        if re.search(p, text, flags=re.IGNORECASE):
            return True
    return False

def count_contains(text, tokens):
    t = text.lower()
    return sum(1 for tok in tokens if tok in t)

def domain_of(url):
    try:
        return urlparse(url).netloc.lower()
    except Exception:
        return ""

# ========== Normalization & dedup ==========
TRACKING_KEYS = {"utm_source","utm_medium","utm_campaign","utm_term","utm_content","gclid","fbclid","mc_cid","mc_eid","trk","spm"}

def normalize_url(url: str) -> str:
    if not isinstance(url, str) or not url:
        return ""
    url = html.unescape(url.strip())
    url = unquote(url)
    if "news.google.com" in url:
        m = re.search(r'[?&]url=([^&]+)', url)
        if m:
            url = unquote(m.group(1))
    parsed = urlparse(url)
    scheme = "https"
    netloc = parsed.netloc.lower().lstrip("www.")
    path = re.sub(r"/{2,}", "/", parsed.path)
    if path != "/" and path.endswith("/"):
        path = path[:-1]
    q = [(k, v) for k, v in parse_qsl(parsed.query) if k.lower() not in TRACKING_KEYS]
    q.sort()
    query = urlencode(q)
    return urlunparse((scheme, netloc, path, "", query, ""))

def normalize_title(s: str) -> str:
    if not isinstance(s, str):
        return ""
    s = html.unescape(s).strip().lower()
    s = re.sub(r"\s+", " ", s)
    s = re.sub(r"[\"'`]", "", s)
    return s

def deduplicate_df(df):
    if df.empty:
        return df.copy()
    df = df.copy()
    df["Link_norm"] = df["Link"].astype(str).apply(normalize_url)
    df["Title_norm"] = df["Title"].astype(str).apply(normalize_title)
    df = df.drop_duplicates(subset=["Link_norm"], keep="first")
    df = df.sort_values("Title_norm").reset_index(drop=True)
    keep = [True] * len(df)
    for i in range(len(df)):
        if not keep[i]:
            continue
        for j in range(i + 1, len(df)):
            if not keep[j]:
                continue
            sim = SequenceMatcher(None, df.loc[i, "Title_norm"], df.loc[j, "Title_norm"]).ratio()
            if sim >= 0.92:  # slightly stricter to avoid over-collapse
                keep[j] = False
    return df[pd.Series(keep)].copy()

# ========== Date parsing ==========

def parse_entry_dt(e):
    for k in ("published_parsed", "updated_parsed"):
        t = getattr(e, k, None)
        if t:
            try:
                return datetime(*t[:6])
            except Exception:
                pass
    for k in ("published", "updated"):
        s = getattr(e, k, "")
        if not s:
            continue
        s = str(s).strip()
        if re.fullmatch(r"\d{8}T\d{6}Z", s):
            try:
                return datetime.strptime(s, "%Y%m%dT%H%M%SZ")
            except Exception:
                pass
        if re.fullmatch(r"\d{14}", s):
            try:
                return datetime.strptime(s, "%Y%m%d%H%M%S")
            except Exception:
                pass
        try:
            dt = pd.to_datetime(s, errors="coerce")
            if pd.notna(dt):
                return dt.to_pydatetime()
        except Exception:
            pass
    return None

DATE_PATTERNS = [
    r'(?P<y>20\d{2})[-/\.](?P<m>0?[1-9]|1[0-2])[-/\.](?P<d>0?[1-9]|[12]\d|3[01])',
    r'(?P<y>20\d{2})(?P<m>0[1-9]|1[0-2])(?P<d>0[1-9]|[12]\d|3[01])',
    r'(?P<y>20\d{2})[-/](?P<m>0?[1-9]|1[0-2])',
    r'/(?P<y>20\d{2})/',
]

def infer_date_from_url(url: str):
    try:
        url_lower = url.lower()
        for pat in DATE_PATTERNS:
            m = re.search(pat, url_lower)
            if m:
                y = int(m.group('y'))
                if not (2010 <= y <= datetime.now().year + 1):
                    continue
                mth = int(m.group('m')) if 'm' in m.groupdict() and m.group('m') else 1
                d = int(m.group('d')) if 'd' in m.groupdict() and m.group('d') else 1
                try:
                    return datetime(y, mth, d)
                except ValueError:
                    continue
    except Exception:
        pass
    return None

# ========== Scoring (new) ==========

def topical_gate(row):
    """Boolean gate to drop clearly off-topic items.
    Must satisfy at least ONE of:
    1) Title contains a core mukbang term (language-specific), OR
    2) Title/Source contains a core term AND (URL has a positive token OR domain is a known platform), OR
    3) ASMR is present AND eating semantics (language) present.
    """
    lang = str(row.get("Lang","")) .lower()
    title = str(row.get("Title","")) or ""
    link  = str(row.get("Link","")) or ""
    source= str(row.get("Source","")) or ""

    core = TOPIC_CORE.get(lang, TOPIC_CORE["en"])
    text_ts = f"{title} || {source}"

    # Condition 1
    if has_any_pattern(title, core):
        return True

    # Condition 2
    url = link.lower(); dom = domain_of(link)
    if has_any_pattern(text_ts, core) and (count_contains(url, URL_POS_TOKENS) >= 1 or any(d in dom for d in PLATFORM_DOMAINS)):
        return True

    # Condition 3
    if has_any_pattern(text_ts, ASMR_TOK) and has_any_pattern(text_ts, EATING_SEMANTICS.get(lang, [])):
        return True

    return False

# ---------- Scoring function ----------


def compute_relevance_score(row):
    """
    Multi-signal topical relevance (0~100+):
    STRONGER precision, less noise:
    - Title > other fields for core topic match
    - ASMR-only gets strong penalty; ASMR + eating semantics gets bonus
    - URL/section hints; platform domain bonus (only when there is a core hit)
    - Stronger penalty for competitive-eating words
    - Removed date/source tiny bonuses to avoid 1-point junk
    """
    lang = str(row.get("Lang","")) .lower()
    title = str(row.get("Title","")) or ""
    link  = str(row.get("Link","")) or ""
    source= str(row.get("Source","")) or ""

    text_all = f"{title} || {source} || {link}"

    core_patterns = TOPIC_CORE.get(lang, TOPIC_CORE["en"])
    score = 0

    # 1) Title strong match
    core_in_title = has_any_pattern(title, core_patterns)
    core_in_text  = has_any_pattern(text_all, core_patterns)
    if core_in_title:
        score += 40
    elif core_in_text:
        score += 25

    # 2) ASMR signals with eating semantics
    has_asmr = has_any_pattern(text_all, ASMR_TOK)
    eating_ps = EATING_SEMANTICS.get(lang, [])
    has_eating_sem = has_any_pattern(text_all, eating_ps)
    if has_asmr and has_eating_sem:
        score += 10
    elif has_asmr and not has_eating_sem:
        score -= 15  # stronger penalty for ASMR-only

    # 3) URL/section/platform (platform bonus only if core hit somewhere)
    url = link.lower()
    score += min(6, count_contains(url, URL_POS_TOKENS))
    score += min(3, count_contains(url, SECTION_POS_HINTS))
    dom = domain_of(link)
    if (core_in_title or core_in_text) and any(d in dom for d in PLATFORM_DOMAINS):
        score += 6

    # 4) Competitive-eating stronger penalty
    neg = count_contains(url, URL_NEG_TOKENS)
    if neg:
        score -= min(8, 3 * neg)

    # 5) Language-specific direct terms in title
    if lang == "en" and re.search(r"mukbang", title, flags=re.IGNORECASE):
        score += 4
    if lang == "ko" and "먹방" in title:
        score += 4
    if lang == "zh" and (("吃播" in title) or ("大胃王" in title) or ("mukbang" in title.lower())):
        score += 4
    if lang == "ja" and (("モッパン" in title) or ("食べる配信" in title) or ("食事配信" in title)):
        score += 4

    return max(score, 0)

# ========== Time slicing ==========

def quarter_slices(year):
    return [
        (f"{year}-01-01", f"{year}-04-01"),
        (f"{year}-04-01", f"{year}-07-01"),
        (f"{year}-07-01", f"{year}-10-01"),
        (f"{year}-10-01", f"{year+1}-01-01"),
    ]

def in_window_with_grace(dt, start_dt, end_dt, grace_days):
    start_pad = start_dt - pd.Timedelta(days=grace_days)
    end_pad = end_dt + pd.Timedelta(days=grace_days)
    return start_pad <= dt < end_pad

# ---------------- Fetchers ----------------

def fetch_gdelt_monthly(q: str, year: int, lang: str, max_per_month=250):
    entries = []
    # Prefer core terms for GDELT (more stable)
    core = GDELT_SAFE_CORE.get(lang, ["mukbang"])
    # sourcelang filter inside query increases precision
    gdelt_lang = LANG_MAP_GDELT.get(lang, "English").lower()
    q_core = " OR ".join(core) + f" sourcelang:{gdelt_lang}"
    for m in range(1, 12+1):
        start_dt = datetime(year, m, 1, 0, 0, 0)
        end_dt   = datetime(year + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1, 0, 0, 0)
        url = gdelt_url(q_core, start_dt, end_dt, maxrecords=max_per_month)
        data = safe_fetch(url, key=f"gdelt:{lang}:{year}-{m:02d}", expect_json=True)
        if not isinstance(data, dict) or not data.get("articles"):
            continue
        for a in data["articles"]:
            try:
                link = a.get("url") or ""
                title = a.get("title") or ""
                if not link:
                    continue
                e = type("GDELTEntry", (), {})()
                e.title = title
                e.link = link
                seendate = a.get("seendate") or a.get("date") or a.get("publishdate") or ""
                e.published = seendate
                e.updated = seendate
                e.source = {"title": a.get("domain","") or a.get("sourcecountry","")}
                entries.append(e)
            except Exception:
                continue
        jitter_small()
    print(f"  ✅ gdelt:{lang}:{year} (monthly) -> {len(entries)} entries")
    return entries


def fetch_gnews(q_tier, start, end, lang):
    q_safe = safe_simplify_query(q_tier, lang)
    entries_list, seen_links = [], set()
    for hl, gl, ceid in editions_for(lang):
        url = gnews_url(q_safe, start, end, hl, gl, ceid)
        es = safe_fetch(url, key=f"gnews:{hl}-{gl}:{start}:{end}")
        got = 0
        for e in es:
            link = getattr(e, "link", "")
            if link and link not in seen_links:
                seen_links.add(link)
                entries_list.append(e)
                got += 1
        print(f"  📰 GNews {hl}-{gl} got {got} (acc {len(entries_list)}) for {start}~{end}")
        jitter_sleep_lang(lang)
        if len(entries_list) >= 250:
            break
    return entries_list

# GNews quarterly with core terms (for stronger backfill)
def fetch_gnews_quarterly_core(year, lang):
    entries = []
    core = " ".join(GDELT_SAFE_CORE.get(lang, ["mukbang"]))
    for (qs, qe) in quarter_slices(year):
        entries.extend(fetch_gnews(core, qs, qe, lang))
    return entries

# GNews monthly with core terms (final backfill)
def fetch_gnews_monthly_core(year, lang):
    entries = []
    core = " ".join(GDELT_SAFE_CORE.get(lang, ["mukbang"]))
    for m in range(1, 12+1):
        qs = f"{year}-{m:02d}-01"
        if m == 12:
            qe = f"{year+1}-01-01"
        else:
            qe = f"{year}-{m+1:02d}-01"
        entries.extend(fetch_gnews(core, qs, qe, lang))
    return entries


def fetch_multinews(q_tier, start, end, lang, year):
    entries_list = []
    # 1) Google News
    entries_list.extend(fetch_gnews(q_tier, start, end, lang))
    # 2) GDELT (monthly core)
    entries_list.extend(fetch_gdelt_monthly(q_tier, year, lang))
    jitter_small()
    return entries_list

# -------------- Date choice --------------

def choose_article_dt(link, e, start_dt, end_dt, target_year):
    url_dt = infer_date_from_url(link)
    rss_dt = parse_entry_dt(e)
    if rss_dt and in_window_with_grace(rss_dt, start_dt, end_dt, GRACE_DAYS):
        return rss_dt, url_dt, rss_dt
    if url_dt and abs(url_dt.year - target_year) > 1:
        url_dt = None
    return (url_dt if url_dt else rss_dt), url_dt, rss_dt

# -------------- Bucket fill --------------

def smart_refill_enhanced(year, lang, target=TARGET_PER_BUCKET, min_score=MIN_RELEVANCE_SCORE):
    print(f" {'='*60} 🎯 {year}-{lang.upper()} target: {target} {'='*60}")
    all_candidates = []
    tiers = TIERED_KEYWORDS[lang]

    base_start = f"{year}-01-01"
    base_end = f"{year+1}-01-01"
    base_start_dt = pd.Timestamp(base_start).to_pydatetime()
    base_end_dt = pd.Timestamp(base_end).to_pydatetime()

    def push_entries(entries, cur_min_score, start_dt, end_dt):
        added = 0
        outwin, no_date = 0, 0
        for e in entries:
            link = normalize_url(getattr(e, "link", ""))
            if not link:
                continue
            title = getattr(e, "title", "")
            article_dt, url_dt, rss_dt = choose_article_dt(link, e, start_dt, end_dt, year)
            if article_dt is None:
                no_date += 1
                continue
            if not IGNORE_TIME_FILTER and not in_window_with_grace(article_dt, start_dt, end_dt, GRACE_DAYS):
                outwin += 1
                continue
            src = ""
            try:
                src = getattr(e, "source", {}).get("title", "") if hasattr(e, "source") else ""
            except Exception:
                src = ""

            row = {
                "Year": year,
                "Lang": lang,
                "Title": title,
                "Link": link,
                "Published": getattr(e, "published", "") or getattr(e, "updated", "") or "",
                "Source": src,
                "InferredDate": (url_dt.strftime("%Y-%m-%d") if isinstance(url_dt, datetime) else "")
            }
            row["Score"] = compute_relevance_score(row)
            if row["Score"] >= cur_min_score:
                all_candidates.append(row); added += 1
        print(f"  ↪︎ added {added} | out-of-window {outwin} | no-date {no_date}")
        return added

    # Phase 1: full-year per tier
    print("  📥 Phase 1: full-year (GNews + GDELT)")
    for tier_idx, tier_q in enumerate(tiers):
        print(f"  Tier {tier_idx + 1}/{len(tiers)}")
        entries = fetch_multinews(tier_q, base_start, base_end, lang, year)
        added = push_entries(entries, cur_min_score=0, start_dt=base_start_dt, end_dt=base_end_dt)
        print(f"    ✅ this tier added: {added}  total: {len(all_candidates)}")
        if len(all_candidates) >= target:
            break
        jitter_sleep_lang(lang)

    # Phase 2: GDELT monthly core refill
    if len(all_candidates) < target:
        print("  📥 Phase 2: GDELT monthly core refill")
        gdelt_core_entries = fetch_gdelt_monthly(" ".join(GDELT_SAFE_CORE.get(lang, ["mukbang"])), year, lang)
        added = push_entries(gdelt_core_entries, cur_min_score=0, start_dt=base_start_dt, end_dt=base_end_dt)
        print(f"    ✅ gdelt-core added: {added}  total: {len(all_candidates)}")

    # Phase 3: GNews quarterly core refill
    if len(all_candidates) < target:
        print(f"  📥 Phase 3: GNews quarterly core refill ({len(all_candidates)}/{target})")
        q_entries = fetch_gnews_quarterly_core(year, lang)
        added = push_entries(q_entries, cur_min_score=0, start_dt=base_start_dt, end_dt=base_end_dt)
        print(f"    ✅ gnews-quarter added: {added}  total: {len(all_candidates)}")

    # Phase 4: GNews monthly core refill (last resort)
    if len(all_candidates) < target:
        print(f"  📥 Phase 4: GNews monthly core refill ({len(all_candidates)}/{target})")
        m_entries = fetch_gnews_monthly_core(year, lang)
        added = push_entries(m_entries, cur_min_score=0, start_dt=base_start_dt, end_dt=base_end_dt)
        print(f"    ✅ gnews-month added: {added}  total: {len(all_candidates)}")

    # Phase 5: relaxed topical gate (only if still short) — allow core in title OR (core in text + platform)
    df_bucket = pd.DataFrame(all_candidates)
    if df_bucket.empty:
        print("  ⚠️ no entries captured for this bucket")
        return df_bucket

    # strict gate first
    strict_kept = df_bucket.apply(topical_gate, axis=1)
    kept_cnt = strict_kept.sum()
    print(f"  🚪 topical gate (strict): kept {kept_cnt}/{len(df_bucket)}")
    df_bucket = df_bucket[strict_kept].copy()

    # If still short, do a relaxed pass to top up with medium-related items
    if len(df_bucket) < target:
        print(f"  🔁 relaxed gate refill ({len(df_bucket)}/{target})")
        def relaxed_gate(row):
            # core in title OR (core anywhere + platform domain)
            lang_l = row.get("Lang","en").lower()
            core = TOPIC_CORE.get(lang_l, TOPIC_CORE["en"])
            title = row.get("Title","")
            text  = f"{row.get('Title','')} || {row.get('Source','')} || {row.get('Link','')}"
            core_title = has_any_pattern(title, core)
            core_any   = has_any_pattern(text, core)
            dom_ok = any(d in domain_of(row.get("Link","")) for d in PLATFORM_DOMAINS)
            return core_title or (core_any and dom_ok)

        # pick additional from all_candidates not in strict set
        rest = pd.DataFrame(all_candidates)
        mask_rest = ~rest["Link"].isin(set(df_bucket["Link"]))
        rest = rest[mask_rest].copy()
        rest = rest[rest.apply(relaxed_gate, axis=1)]
        # recompute scores already present; merge and cap
        if not rest.empty:
            rest = rest.sort_values(["Score","Title"], ascending=[False, True])
            need = target - len(df_bucket)
            df_bucket = pd.concat([df_bucket, rest.head(need)], ignore_index=True)
        print(f"    ➕ relaxed added, now {len(df_bucket)}/{target}")

    print(f"  🧹 pre-dedup: {len(df_bucket)}")
    df_bucket = deduplicate_df(df_bucket)
    print(f"  🧹 post-dedup: {len(df_bucket)}")
    df_bucket = df_bucket.sort_values(["Score","Title"], ascending=[False, True]).head(target)
    print(f"  ✅ final bucket: {len(df_bucket)}")
    return df_bucket

    print(f"  🚪 topical gate: kept {len(df_bucket[df_bucket.apply(topical_gate, axis=1)])}/{len(df_bucket)}")
    df_bucket = df_bucket[df_bucket.apply(topical_gate, axis=1)].copy()

    print(f"  🧹 pre-dedup: {len(df_bucket)}")
    df_bucket = deduplicate_df(df_bucket)
    print(f"  🧹 post-dedup: {len(df_bucket)}")
    df_bucket = df_bucket.sort_values(["Score","Title"], ascending=[False, True]).head(target)
    print(f"  ✅ final bucket: {len(df_bucket)}")
    return df_bucket

# ---------------- Main ----------------

def main():
    print("🚀 Start (2018–2024; per-language 25; strict-year; GNews+GDELT; Wide-In Ranked-Out)\n")
    all_buckets = []
    for year in YEARS:
        for lang in LANGS:
            bucket = smart_refill_enhanced(year, lang, TARGET_PER_BUCKET, MIN_RELEVANCE_SCORE)
            all_buckets.append(bucket)
            jitter_sleep_lang(lang)

    df = pd.concat(all_buckets, ignore_index=True) if all_buckets else pd.DataFrame()
    if df.empty:
        print("\n❌ No data captured")
        return

    # normalize extra cols
    df["Link_norm"] = df["Link"].astype(str).apply(normalize_url)
    df["Published_dt"] = pd.to_datetime(df["Published"], errors="coerce")
    df["PubYear"] = df["Published_dt"].dt.year

    # cross-year dedup within language (prefer year-aligned, else highest score)
    if CROSS_YEAR_UNIQUE_BY_LANG:
        def choose_best(group):
            g = group.copy()
            prefer_mask = (g["Year"] == g["PubYear"])
            if prefer_mask.any():
                g = g[prefer_mask]
            g = g.sort_values("Score", ascending=False)
            return g.iloc[[0]]
        before = len(df)
        df = (df.groupby(["Lang", "Link_norm"], as_index=False, group_keys=False)
                .apply(choose_best)
                .reset_index(drop=True))
        after = len(df)
        print(f"\n🌐 cross-year dedup: removed {before - after}")

    # optional cross-language dedup
    if CROSS_LANGUAGE_UNIQUE:
        before = len(df)
        def choose_best_lang(group):
            g = group.copy().sort_values("Score", ascending=False)
            best_score = g.iloc[0]["Score"]
            top = g[g["Score"] == best_score].copy()
            if len(top) == 1:
                return top.iloc[[0]]
            top["LangPriority"] = top["Lang"].map(LANG_PRIORITY).fillna(0)
            top = top.sort_values("LangPriority", ascending=False)
            return top.iloc[[0]]
        df = (df.groupby(["Link_norm"], as_index=False, group_keys=False)
                .apply(choose_best_lang)
                .reset_index(drop=True))
        after = len(df)
        print(f"🌐 cross-language dedup: removed {before - after}")

    df["Fetched_At"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    out_cols = ["Year", "Lang", "Title", "Link", "Published", "InferredDate", "Source", "Score", "Fetched_At"]
    df[out_cols].to_csv(CSV_FINAL, index=False, encoding="utf-8-sig")

    print("\n📊 Summary:")
    summary = df.groupby(["Year", "Lang"])["Link"].count().unstack(fill_value=0).astype(int)
    print(summary)
    print(f"\nTotal: {len(df)}")
    print(f"Saved: {CSV_FINAL.resolve()}")

if __name__ == "__main__":
    main()
