# -*- coding: utf-8 -*-
"""
Mukbang Multilingual News Scraper (2018–2024 Strict-Year, Multi-Source, Safe-Query)
- Sources: Google News RSS + GDELT 2.1 Doc API (historical-friendly) + (optional) Bing/Static RSS
- Per language per year: top 25 by relevance
- Languages: en, ko, zh, ja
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

# ---------------- 配置区 ----------------
YEARS = range(2018, 2025)                 # 2018-2024
LANGS = ["en", "ko", "zh", "ja"]
TARGET_PER_BUCKET = 25
MIN_RELEVANCE_SCORE = 1

OUTPUT_DIR = Path("./mukbang_out")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
CSV_FINAL = OUTPUT_DIR / "mukbang_top25_2018_2024_version1.csv"

IGNORE_TIME_FILTER = False
GRACE_DAYS = 60  # 日期缓冲，防止轻微偏差被误杀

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

# ---------------- 关键词（原始、多层） ----------------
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

# ---------------- “安全简化”关键词生成 ----------------
GDELT_SAFE_CORE = {
    "en": ["mukbang", "eating livestream", "eating live stream"],
    "ko": ["먹방"],
    "zh": ["吃播", "大胃王"],
    "ja": ["モッパン", "食事配信", "食べる配信"],
}

def safe_simplify_query(tier_q: str, lang: str) -> str:
    """
    统一对所有源使用“安全简化”关键词：
    - 去掉 intitle:/引号/括号/AND-OR-NOT 等；合并空白
    - 如果过短则回退到核心词
    """
    s = tier_q
    s = re.sub(r'\bintitle:\S+', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'["()\-]', ' ', s)  # 去掉引号/括号/连字符
    s = re.sub(r'\b(AND|OR|NOT)\b', ' ', s, flags=re.IGNORECASE)
    s = re.sub(r'\s+', ' ', s).strip()
    if len(s) < 3:
        s = " ".join(GDELT_SAFE_CORE.get(lang, ["mukbang"]))
    return s

# ---------------- 地区配置 ----------------
EN_EDITIONS = [("en-US","US","US:en"), ("en-GB","GB","GB:en"), ("en-CA","CA","CA:en"), ("en-AU","AU","AU:en"), ("en-IN","IN","IN:en"), ("en-SG","SG","SG:en")]
KO_EDITIONS = [("ko","KR","KR:ko")]
ZH_REGIONS  = [("zh-CN","CN","CN:zh-Hans"), ("zh-TW","TW","TW:zh-Hant"), ("zh-HK","HK","HK:zh-Hant")]
JA_EDITIONS = [("ja","JP","JP:ja")]

def editions_for(lang):
    if lang=="en": return EN_EDITIONS
    if lang=="ko": return KO_EDITIONS
    if lang=="zh": return ZH_REGIONS
    if lang=="ja": return JA_EDITIONS
    return []

def bing_lang_cc(lang):
    if lang=="en": return ("en", "US")
    if lang=="ko": return ("ko", "KR")
    if lang=="zh": return ("zh-CN", "CN")
    if lang=="ja": return ("ja", "JP")
    return ("en","US")

# 可选“近期源”（历史年默认禁用）
STATIC_RSS = {
    "yahoo_en":  "https://news.yahoo.com/rss/",
    "bbc":       "http://feeds.bbci.co.uk/news/rss.xml",
}
def static_sources_for(lang):
    return ["yahoo_en","bbc"] if lang=="en" else ["bbc"]

ENABLE_RECENT_SOURCES_FOR_HISTORICAL = False

# =========== 网络与抓取相关 ===========
LAST_503_AT = defaultdict(float)
SKIP_503_SECONDS = 180

def safe_fetch(url, key=None, expect_json=False):
    HEADERS["User-Agent"] = random.choice(UA_POOL)
    if key and (time.time() - LAST_503_AT.get(key, 0.0) < SKIP_503_SECONDS):
        # 避免短期内重复打到 503
        return [] if not expect_json else {}
    backoff = BACKOFF_FACTOR
    for retry_i in range(MAX_RETRIES_PER_CALL):
        try:
            r = SESSION.get(url, headers=HEADERS, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
            if r.status_code in (429, 503):
                LAST_503_AT[key] = time.time()
                wait = backoff + random.uniform(0, 1.0)
                print(f"  ⏳ {r.status_code} @ {key or url[:60]}，退避 {wait:.1f}s")
                time.sleep(wait); backoff *= 1.5
                continue
            if r.status_code == 200:
                if expect_json:
                    txt = (r.text or "").strip()
                    if len(txt) < 5:    # 很多情况下 '{}'
                        return {}
                    try:
                        return r.json()
                    except Exception:
                        try:
                            return json.loads(txt)
                        except Exception:
                            # 非标准 JSON；静默兜底为空
                            return {}
                else:
                    try: r.encoding = r.apparent_encoding or "utf-8"
                    except Exception: r.encoding = "utf-8"
                    return feedparser.parse(r.text).entries
            else:
                return [] if not expect_json else {}
        except Exception:
            time.sleep(backoff + random.uniform(0, 0.6))
            backoff *= 1.5
    return [] if not expect_json else {}

def gnews_url(q_safe, start, end, hl, gl, ceid):
    # 用安全简化后的关键词 + 年份边界（Google News 搜索依旧支持 after/before）
    y0 = int(str(start)[:4])
    y1 = int(str(end)[:4])
    query = f"{q_safe} after:{y0}-01-01 before:{y1}-01-01"
    return f"https://news.google.com/rss/search?q={quote(query)}&hl={hl}&gl={gl}&ceid={ceid}"

def bingnews_url(q_safe, lang="en", cc="US"):
    return f"https://www.bing.com/news/search?q={quote(q_safe)}&setlang={quote(lang)}&cc={quote(cc)}&format=rss"

# ------- GDELT 2.1（历史友好，逐月切片）-------
LANG_MAP_GDELT = {"en":"English", "ko":"Korean", "zh":"Chinese", "ja":"Japanese"}

def gdelt_url(q_safe: str, start_dt: datetime, end_dt: datetime, maxrecords=250):
    fmt = "%Y%m%d%H%M%S"
    params = {
        "query": q_safe,          # 仅用简化关键词
        "mode": "ArtList",
        "format": "json",
        "maxrecords": str(maxrecords),
        "startdatetime": start_dt.strftime(fmt),
        "enddatetime": end_dt.strftime(fmt),
        "sort": "datedesc"
    }
    return "https://api.gdeltproject.org/api/v2/doc/doc?" + urlencode(params)

def fetch_gdelt_monthly(q_safe: str, year: int, lang: str, max_per_month=250):
    entries = []
    target_lang = LANG_MAP_GDELT.get(lang, "English").lower()
    for m in range(1, 13):
        start_dt = datetime(year, m, 1, 0, 0, 0)
        end_dt   = datetime(year + (1 if m == 12 else 0), 1 if m == 12 else m + 1, 1, 0, 0, 0)
        url = gdelt_url(q_safe, start_dt, end_dt, maxrecords=max_per_month)
        data = safe_fetch(url, key=f"gdelt:{lang}:{year}-{m:02d}", expect_json=True)
        if not isinstance(data, dict) or not data.get("articles"):
            continue
        for a in data["articles"]:
            try:
                if str(a.get("language","")).lower() != target_lang:
                    continue
                link = a.get("url") or ""
                title = a.get("title") or ""
                if not link:
                    continue
                # 标题/链接必须含核心词，避免“泛匹配”
                if not MUST_KEY_PATTERN.search(f"{title} {link}"):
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
    print(f"  ✅ gdelt:{lang}:{year} (monthly) -> {len(entries)} 条")
    return entries

# =========== 去重、分词等 ===========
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
        if not keep[i]: continue
        for j in range(i + 1, len(df)):
            if not keep[j]: continue
            sim = SequenceMatcher(None, df.loc[i, "Title_norm"], df.loc[j, "Title_norm"]).ratio()
            if sim >= 0.90: keep[j] = False
    return df[pd.Series(keep)].copy()

# ========== 日期抽取 & 相关性打分 ==========
def parse_entry_dt(e):
    """解析 RSS 或 GDELT 的日期（支持多种格式）"""
    for k in ("published_parsed", "updated_parsed"):
        t = getattr(e, k, None)
        if t:
            try: return datetime(*t[:6])
            except Exception: pass
    for k in ("published", "updated"):
        s = getattr(e, k, "")
        if not s: continue
        s = str(s).strip()
        if re.fullmatch(r"\d{8}T\d{6}Z", s):  # 20181026T011500Z
            try: return datetime.strptime(s, "%Y%m%dT%H%M%SZ")
            except Exception: pass
        if re.fullmatch(r"\d{14}", s):        # 20181026011500
            try: return datetime.strptime(s, "%Y%m%d%H%M%S")
            except Exception: pass
        try:
            dt = pd.to_datetime(s, errors="coerce")
            if pd.notna(dt): return dt.to_pydatetime()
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

STRONG_TERMS = {
    "en": [r"\bmukbang\b", r"eating\s+live\s*stream", r"eating\s*livestream", r"\bASMR\b"],
    "ko": [r"먹방", r"ASMR"],
    "zh": [r"吃播", r"大胃王", r"直播", r"ASMR"],
    "ja": [r"モッパン", r"食べる\s*配信", r"食事\s*配信", r"ASMR"]
}
URL_POS_TOKENS = [
    "mukbang","%EB%A8%B9%EB%B0%A9","먹방","%E5%90%83%E6%92%AD","吃播","%E3%83%A2%E3%83%83%E3%83%91%E3%83%B3","モッパン",
    "asmr","live","livestream","stream","配信","直播","video","channel","youtube","tiktok","bilibili"
]
URL_NEG_TOKENS = ["contest","challenge","food-challenge","food_challenge","competition","tournament","フードファイト","早食い","大食い大会"]
SECTION_POS_HINTS = ["entertainment","culture","digital","tech","video","life","lifestyle","social","trend","buzz","youtube","tiktok"]
COMP_NEG_TERMS = [r"\bcompetitive\s*eating\b", r"food\s*challenge", r"contest", r"tournament", r"フードファイト", r"早食い", r"大食い大会", r"竞吃"]
PLATFORM_TERMS = ["youtube","tiktok","bilibili","哔哩哔哩","抖音","快手","小红书","instagram","twitch","afreeca"]

MUST_KEY_PATTERN = re.compile(r"\bmukbang\b|吃播|大胃王|먹방|モッパン|食べる\s*配信|食事\s*配信|ASMR", flags=re.IGNORECASE)

def _has_pattern(text, patterns):
    for p in patterns:
        if re.search(p, text, flags=re.IGNORECASE):
            return True
    return False

def _count_tokens(text, tokens):
    t = text.lower()
    return sum(1 for tok in tokens if tok in t)

def compute_relevance_score(row):
    lang = str(row.get("Lang","")).lower()
    title = str(row.get("Title",""))
    source = str(row.get("Source",""))
    link = str(row.get("Link",""))
    title_l = title.lower()
    link_l = link.lower()

    score = 0
    if _has_pattern(title, STRONG_TERMS.get(lang, [])):
        score += 6
    elif _has_pattern(source + " " + title, STRONG_TERMS.get(lang, [])):
        score += 3

    if re.search(r"\bmukbang\b|吃播|大胃王|먹방|モッパン|食べる\s*配信|食事\s*配信", title, flags=re.IGNORECASE):
        score += 3

    score += min(4, _count_tokens(link, URL_POS_TOKENS))
    score -= min(4, _count_tokens(link, URL_NEG_TOKENS))
    score += min(2, _count_tokens(link, SECTION_POS_HINTS))
    if any(p in (title_l + " " + link_l) for p in PLATFORM_TERMS):
        score += 1
    if _has_pattern(title + " " + source, COMP_NEG_TERMS):
        score -= 4

    if lang=="en" and "mukbang" in title_l: score += 2
    elif lang=="ko" and "먹방" in title_l: score += 2
    elif lang=="zh" and ("吃播" in title or "大胃王" in title or "mukbang" in title_l): score += 2
    elif lang=="ja" and ("モッパン" in title or "食べる配信" in title or "食事配信" in title): score += 2

    if not MUST_KEY_PATTERN.search(f"{title} {link}"):
        score -= 2

    return score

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

# ---------------- 抓取函数 ----------------
def fetch_gnews(q_tier, start, end, lang):
    """Google News RSS：使用安全简化后的关键词"""
    q_safe = safe_simplify_query(q_tier, lang)
    entries_list, seen_links = [], set()
    for hl, gl, ceid in editions_for(lang):
        url = gnews_url(q_safe, start, end, hl, gl, ceid)
        es = safe_fetch(url, key=f"gnews:{hl}-{gl}")
        for e in es:
            link = getattr(e, "link", "")
            if link and link not in seen_links:
                seen_links.add(link)
                entries_list.append(e)
        jitter_sleep_lang(lang)
        if len(entries_list) >= 250:
            break
    return entries_list

def fetch_bing_and_static(q_tier, lang):
    """可选近期源（默认对历史年关闭）"""
    q_safe = safe_simplify_query(q_tier, lang)
    entries_list, seen_links = [], set()
    blang, bcc = bing_lang_cc(lang)
    # Bing News
    url = bingnews_url(q_safe, lang=blang, cc=bcc)
    es = safe_fetch(url, key=f"bing:{lang}")
    for e in es:
        link = getattr(e, "link", "")
        if link and link not in seen_links:
            seen_links.add(link); entries_list.append(e)
    jitter_small()
    # Static RSS
    for skey in static_sources_for(lang):
        surl = STATIC_RSS[skey]
        es = safe_fetch(surl, key=f"{skey}")
        for e in es:
            link = getattr(e, "link", "")
            if link and link not in seen_links:
                seen_links.add(link); entries_list.append(e)
        jitter_small()
    return entries_list

def fetch_multinews(q_tier, start, end, lang, year):
    """多源：GNews (主) + GDELT（月切片）+（可选）Bing/Static"""
    entries_list = []

    # 1) Google News (RSS) —— 用安全简化关键词
    entries_list.extend(fetch_gnews(q_tier, start, end, lang))

    # 2) GDELT（月切片） —— 仍用安全简化关键词
    q_safe = safe_simplify_query(q_tier, lang)
    entries_list.extend(fetch_gdelt_monthly(q_safe, year, lang))
    jitter_small()

    # 3) 近期源（默认对历史年关闭）
    is_historical = int(str(start)[:4]) <= THIS_YEAR - 2
    if (not is_historical) and ENABLE_RECENT_SOURCES_FOR_HISTORICAL:
        entries_list.extend(fetch_bing_and_static(q_tier, lang))

    return entries_list

def choose_article_dt(link, e, start_dt, end_dt, target_year):
    url_dt = infer_date_from_url(link)
    rss_dt = parse_entry_dt(e)
    if rss_dt and in_window_with_grace(rss_dt, start_dt, end_dt, GRACE_DAYS):
        return rss_dt, url_dt, rss_dt
    if url_dt and abs(url_dt.year - target_year) > 1:
        url_dt = None
    return (url_dt if url_dt else rss_dt), url_dt, rss_dt

def smart_refill_enhanced(year, lang, target=TARGET_PER_BUCKET, min_score=MIN_RELEVANCE_SCORE):
    print(f"\n{'='*60}\n🎯 {year}-{lang.upper()} 目标: {target}\n{'='*60}")
    all_candidates = []
    tiers = TIERED_KEYWORDS[lang]

    base_start = f"{year}-01-01"
    base_end = f"{year+1}-01-01"
    base_start_dt = pd.Timestamp(base_start).to_pydatetime()
    base_end_dt = pd.Timestamp(base_end).to_pydatetime()

    def push_entries(entries, cur_min_score, start_dt, end_dt):
        added = 0
        low, outwin, no_date = 0, 0, 0
        for e in entries:
            link = normalize_url(getattr(e, "link", ""))
            if not link:
                continue
            title = getattr(e, "title", "")
            # 强关键词约束
            if not MUST_KEY_PATTERN.search(f"{title} {link}"):
                low += 1
                continue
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
            else:
                low += 1
        print(f"  ↪︎ 加入 {added} | 时窗外 {outwin} | 无日期 {no_date} | 低分 {low}")
        return added

    # 第一轮：全年抓取（GNews + GDELT）
    print("  📥 第一轮：全年抓取（GNews + GDELT）")
    for tier_idx, tier_q in enumerate(tiers):
        print(f"  Tier {tier_idx + 1}/{len(tiers)}")
        entries = fetch_multinews(tier_q, base_start, base_end, lang, year)
        added = push_entries(entries, max(0, min_score - 1), base_start_dt, base_end_dt)
        print(f"    ✅ 本轮新增: {added}  累计: {len(all_candidates)}")
        if len(all_candidates) >= target:
            break
        jitter_sleep_lang(lang)

    # 额外：若仍不足，GDELT 核心词（更严格）
    if len(all_candidates) < target:
        print("  📥 额外：GDELT 核心词月切片回填")
        core_q = " ".join(GDELT_SAFE_CORE.get(lang, ["mukbang"]))
        gdelt_core_entries = fetch_gdelt_monthly(core_q, year, lang)
        added = push_entries(gdelt_core_entries, max(1, min_score), base_start_dt, base_end_dt)
        print(f"    ✅ GDELT 核心词新增: {added}  累计: {len(all_candidates)}")

    # 第二轮：季度回填（fallback）
    if len(all_candidates) < target:
        print(f"  📥 第二轮：季度回填（当前 {len(all_candidates)}/{target}）")
        fallback = GDELT_SAFE_CORE.get(lang, ["mukbang"])[:2]  # fallback 直接用核心词
        for fb in fallback:
            if len(all_candidates) >= target: break
            print(f"  关键词: {fb}")
            for qi, (qs, qe) in enumerate(quarter_slices(year), 1):
                if len(all_candidates) >= target: break
                qs_dt = pd.Timestamp(qs).to_pydatetime()
                qe_dt = pd.Timestamp(qe).to_pydatetime()
                # 各季度也跑多源（安全关键词）
                entries = fetch_multinews(fb, qs, qe, lang, year)
                added = push_entries(entries, max(1, min_score), qs_dt, qe_dt)
                if added > 0:
                    print(f"    季{qi}: +{added}  累计: {len(all_candidates)}")
                jitter_sleep_lang(lang)

    df_bucket = pd.DataFrame(all_candidates)
    if df_bucket.empty:
        print("  ⚠️ 未抓到任何条目")
        return df_bucket

    print(f"  🧹 去重前: {len(df_bucket)} 条")
    df_bucket = deduplicate_df(df_bucket)
    print(f"  🧹 去重后: {len(df_bucket)} 条")
    df_bucket = df_bucket.sort_values(["Score","Title"], ascending=[False, True]).head(target)
    print(f"  ✅ 本桶最终: {len(df_bucket)} 条")
    return df_bucket

# ---------------- 主流程 ----------------
def main():
    print("🚀 开始抓取（2018–2024；每语言 25 条；Strict-Year；GNews + GDELT + SafeQuery）\n")
    all_buckets = []
    for year in YEARS:
        for lang in LANGS:
            bucket = smart_refill_enhanced(year, lang, TARGET_PER_BUCKET, MIN_RELEVANCE_SCORE)
            all_buckets.append(bucket)
            jitter_sleep_lang(lang)

    df = pd.concat(all_buckets, ignore_index=True) if all_buckets else pd.DataFrame()
    if df.empty:
        print("\n❌ 未抓取到任何数据")
        return

    # 追加规范化列（deduplicate_df里已做，但为了后续分组稳妥，保留）
    df["Link_norm"] = df["Link"].astype(str).apply(normalize_url)
    df["Published_dt"] = pd.to_datetime(df["Published"], errors="coerce")
    df["PubYear"] = df["Published_dt"].dt.year

    # 跨年份去重：同语言同链接，优先“年对齐/高分”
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
        print(f"\n🌐 跨年份去重：去掉 {before - after} 条")

    # （可选）跨语言去重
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
        print(f"🌐 跨语言去重：去掉 {before - after} 条")

    df["Fetched_At"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    out_cols = ["Year", "Lang", "Title", "Link", "Published", "InferredDate", "Source", "Score", "Fetched_At"]
    df[out_cols].to_csv(CSV_FINAL, index=False, encoding="utf-8-sig")

    print("\n📊 最终统计：")
    summary = df.groupby(["Year", "Lang"])["Link"].count().unstack(fill_value=0).astype(int)
    print(summary)
    print(f"\n总条数：{len(df)}")
    print(f"已保存：{CSV_FINAL.resolve()}")

if __name__ == "__main__":
    main()