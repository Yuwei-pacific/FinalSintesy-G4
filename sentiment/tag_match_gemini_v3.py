#!/usr/bin/env python3
"""
Tag matcher + per-tag keyword extractor using Google Gemini (Title_en based).
- 固定参数（CFG）已写死
- 显示 tqdm 进度条
- 启动时打印 CSV 行数与标题列
- 变更：每条新闻标签数 2–4；标签全集改为用户提供的25项
"""

import os
import json
import time
from typing import List, Dict, Any, Optional
import pandas as pd
import regex as re              # 使用第三方 regex（支持 (?R) 递归）
from tqdm import tqdm
import traceback

# =========================
# 固定配置（按需修改）
# =========================
CFG = {
    "csv": "/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/NEWS_final_datasheet - Foglio1.csv",
    "out": "/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/Mukbang Dataset Final MatchedNews.csv",
    "title_col": "Title_en",           # None=自动检测；或写成 "Title_EN"
    "model": "gemini-2.5-flash",       # 也可改为可用的其它 Gemini 模型
    "rate": 0.2,                       # 每条之间 sleep 秒数
    "tags_csv": None,                  # 若提供，需包含列 Tag_EN（否则使用 DEFAULT_TAGS_EN）
    "encoding": "utf-8",
    "errors": "strict",
    "keywords_out": "./tag_keywords.csv",
    "keywords_per_tag": 15,
    "keywords_min_support": 2,
}

# -----------------------------
# Allowed Tag_EN（25个，按你提供）
# -----------------------------
DEFAULT_TAGS_EN = [
    "Obesity & Weight Issues",
    "Health Risk Awareness",
    "Dietary Trends & Habits",
    "Mental Health & Addiction",
    "Physical Challenge",
    "Government & Platform Policy",
    "Public Health Advocacy",
    "Labour & Industry Standards",
    "Copyright & Intellectual Property",
    "Economic & Taxation Issues",
    "Celebrity Participation",
    "Brand Promotion & Commercial Endorsement",
    "Fanbase Interaction & Culture",
    "Food Performance/Contest",
    "Scandal & Controversy",
    "Platform Growth & Algorithm",
    "Sponsorship & Partnership",
    "Viral Trends & Challenges",
    "Monetization Model",
    "Viewing Motivation",
    "Social Connection",
    "Emotional Comfort (Food/Viewing)",
    "ASMR/Sensory Experience",
    "Parasocial Engagement",
    "Body Image & Self-perception",
]

# -----------------------------
# 小工具：兼容不同 pandas 版本的 read_csv
# -----------------------------
def read_csv_compat(path: str, encoding: str = "utf-8", encoding_errors: Optional[str] = None) -> pd.DataFrame:
    kwargs = {"encoding": encoding}
    if encoding_errors is not None:
        try:
            # pandas>=2.0 支持 encoding_errors
            return pd.read_csv(path, encoding=encoding, encoding_errors=encoding_errors)
        except TypeError:
            # 老版本不支持该参数，降级
            pass
    return pd.read_csv(path, encoding=encoding)

# -----------------------------
# Prompt builders
# -----------------------------
def build_match_prompt(title: str, allowed_tags: List[str]) -> str:
    allowed = "\n".join(f"- {t}" for t in allowed_tags)
    return f"""You are a strict multi-label classifier for news headlines about mukbang and related topics.
Choose between TWO and FOUR tags that best describe the main topic of the headline.

Allowed tags (choose ONLY from these, 2–4 total, no invented tags):
{allowed}

Rules:
- Output valid JSON ONLY, with no extra commentary.
- Return 2–4 tags in "matched_tags".
- Do not include tags outside the allowed list.
- Do not repeat tags.

JSON schema:
{{
  "matched_tags": ["tag1", "tag2", "tag3", "tag4"]
}}

Headline: "{title}"
Respond with ONLY the JSON.
""".strip()

def build_match_prompt_force_min(title: str, allowed_tags: List[str], already: List[str], need_at_least: int = 2) -> str:
    allowed = "\n".join(f"- {t}" for t in allowed_tags)
    already_str = ", ".join(already) if already else "none"
    return f"""You previously returned fewer than {need_at_least} tags.

Task:
- Return between TWO and FOUR tags in total for the headline (including any already selected), chosen ONLY from the allowed list below.
- Ensure the final "matched_tags" has at least {need_at_least} and at most 4 unique tags.
- Do NOT repeat tags and do NOT invent new ones.

Already selected (may be empty): [{already_str}]

Allowed tags:
{allowed}

JSON schema:
{{
  "matched_tags": ["tag1", "tag2", "tag3", "tag4"]
}}

Headline: "{title}"
Respond with ONLY the JSON.
""".strip()

def build_keywords_prompt(tag: str, headlines: List[str], k: int) -> str:
    # 控制 token：最多拼到 ~12k 字符
    joined_lines = []
    total_len = 0
    for h in headlines:
        line = f"- {h}"
        total_len += len(line) + 1
        if total_len > 12000:
            break
        joined_lines.append(line)
    joined = "\n".join(joined_lines)
    return f"""You are extracting salient keywords/phrases for a topic cluster.

Topic (Tag): "{tag}"

Here are news headlines that were assigned this tag:
{joined}

Task:
- Extract up to {k} high-signal keywords/phrases that best characterize this cluster.
- Prefer 1-3 word phrases.
- Lowercase everything, no punctuation except hyphens.
- Remove duplicates and near-duplicates.
- Avoid stopwords and overly generic words (e.g., "news", "video", "people").
- Output JSON only.

JSON schema:
{{ "keywords": ["kw1", "kw2", "..."] }}

Respond with ONLY the JSON.
""".strip()

# -----------------------------
# Robust JSON extraction
# -----------------------------
JSON_BLOCK_RE = re.compile(r"\{(?:[^{}]|(?R))*\}", re.DOTALL)  # 递归样式，提第一段大括号块

def extract_json(text: str) -> Dict[str, Any]:
    if not text:
        return {}
    text = text.strip()
    # 先尝试完整解析
    if text.startswith("{") and text.endswith("}"):
        try:
            return json.loads(text)
        except Exception:
            pass
    # 再尝试取首个 { ... } 块
    m = JSON_BLOCK_RE.search(text)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return {}
    return {}

# -----------------------------
# Validate & constrain outputs
# -----------------------------
def sanitize_match(obj: Dict[str, Any], allowed: List[str]) -> Dict[str, Any]:
    """
    - 仅保留 allowed 内的标签
    - 去重
    - 最多 4 个
    """
    tags = obj.get("matched_tags", [])
    if not isinstance(tags, list):
        tags = []
    clean: List[str] = []
    for t in tags:
        if isinstance(t, str):
            t = t.strip()
            if t in allowed and t not in clean:
                clean.append(t)
        if len(clean) == 4:  # 上限 4
            break
    return {"matched_tags": clean}

def sanitize_keywords(obj: Dict[str, Any], k: int) -> List[str]:
    kws = obj.get("keywords", [])
    if not isinstance(kws, list):
        return []
    out: List[str] = []
    for w in kws:
        if not isinstance(w, str):
            continue
        w = w.strip().lower()
        if not w or len(w) > 60:
            continue
        if w in out:
            continue
        out.append(w)
        if len(out) >= k:
            break
    return out

# -----------------------------
# Gemini calls (with retries)
# -----------------------------
def _read_api_key() -> Optional[str]:
    # 同时支持 GEMINI_API_KEY 或 GOOGLE_API_KEY
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        val = os.getenv(k)
        if val:
            return val
    return None

def get_model(model_name: str):
    import google.generativeai as genai
    api_key = _read_api_key()
    if not api_key:
        raise RuntimeError("Missing API key. Please set environment variable GEMINI_API_KEY or GOOGLE_API_KEY.")
    genai.configure(api_key=api_key)
    return genai.GenerativeModel(model_name)

def _response_to_text(resp) -> str:
    if resp is None:
        return ""
    txt = getattr(resp, "text", None)
    if isinstance(txt, str) and txt.strip():
        return txt
    candidates = getattr(resp, "candidates", None)
    if candidates:
        for cand in candidates:
            content = getattr(cand, "content", None)
            if content and getattr(content, "parts", None):
                parts = content.parts
                for p in parts:
                    val = getattr(p, "text", None) or getattr(p, "inline_data", None)
                    if isinstance(val, str) and val.strip():
                        return val
    return ""

def call_gemini_with_retry(model, prompt: str, max_retries: int = 5, base_sleep: float = 1.0) -> str:
    last_err = None
    for i in range(max_retries):
        try:
            resp = model.generate_content(prompt)
            return _response_to_text(resp)
        except Exception as e:
            last_err = e
            time.sleep(base_sleep * (2 ** i))  # 指数退避
    # 尽量不让管线崩溃：返回空字符串，由上游做容错
    return ""

# -----------------------------
# Pipeline with tqdm
# -----------------------------
def run_matching(
    titles: List[str],
    model_name: str,
    rate_limit_s: float,
    allowed_tags: List[str]
) -> List[Dict[str, Any]]:
    model = get_model(model_name)
    results = []
    for title in tqdm(titles, desc="Step 1/2 • Matching tags", unit="headline", ncols=0):
        # 第一次请求（要求 2–4 个）
        prompt = build_match_prompt(title, allowed_tags)
        text = call_gemini_with_retry(model, prompt)
        obj = extract_json(text)
        obj = sanitize_match(obj, allowed_tags)

        # 若少于 2 个，补一次请求以满足最低数量
        if len(obj.get("matched_tags", [])) < 2:
            force_prompt = build_match_prompt_force_min(
                title=title,
                allowed_tags=allowed_tags,
                already=obj.get("matched_tags", []),
                need_at_least=2
            )
            text2 = call_gemini_with_retry(model, force_prompt)
            obj2 = extract_json(text2)
            obj2 = sanitize_match(obj2, allowed_tags)
            if len(obj2.get("matched_tags", [])) >= 2:
                obj = obj2

        results.append(obj)
        if rate_limit_s and rate_limit_s > 0:
            time.sleep(rate_limit_s)
    return results

def run_keywords(
    tag_to_titles: Dict[str, List[str]],
    model_name: str,
    rate_limit_s: float,
    topk: int
) -> Dict[str, List[str]]:
    model = get_model(model_name)
    tag_keywords: Dict[str, List[str]] = {}
    items = list(tag_to_titles.items())
    for tag, titles in tqdm(items, desc="Step 2/2 • Extracting keywords", unit="tag", ncols=0):
        if not titles:
            tag_keywords[tag] = []
            continue
        prompt = build_keywords_prompt(tag, titles, topk)
        text = call_gemini_with_retry(model, prompt)
        obj = extract_json(text)
        kws = sanitize_keywords(obj, topk)
        tag_keywords[tag] = kws
        if rate_limit_s and rate_limit_s > 0:
            time.sleep(rate_limit_s)
    return tag_keywords

# -----------------------------
# CSV utils
# -----------------------------
def autodetect_title_column(df: pd.DataFrame) -> str:
    candidates = [
        "Title_EN","Title_en","Title","title","Headline","headline","NewsTitle",
        "news_title","EN_Title","en_title","TitleEng","Title English"
    ]
    for c in candidates:
        if c in df.columns:
            return c
    text_cols = [c for c in df.columns if df[c].dtype == object]
    if not text_cols:
        raise ValueError("Could not detect a text-like title column. Please set CFG['title_col'].")
    best_col = max(text_cols, key=lambda c: df[c].astype(str).str.len().mean())
    return best_col

def load_allowed_tags(tags_csv: Optional[str], encoding: str, errors: str) -> List[str]:
    if tags_csv:
        tag_df = read_csv_compat(tags_csv, encoding=encoding, encoding_errors=errors)
        if "Tag_EN" not in tag_df.columns:
            raise ValueError("tags_csv must contain a 'Tag_EN' column.")
        tags = [t for t in tag_df["Tag_EN"].astype(str).dropna().tolist() if t.strip()]
        if not tags:
            raise ValueError("No tags found in Tag_EN column of tags_csv.")
        return tags
    return DEFAULT_TAGS_EN

def nth_or_none(lst: List[str], i: int):
    try:
        return lst[i]
    except Exception:
        return None

# -----------------------------
# Main
# -----------------------------
def main():
    # 0) 基本校验
    if not os.path.exists(CFG["csv"]):
        raise FileNotFoundError(f"Input CSV not found: {CFG['csv']}")
    if CFG["tags_csv"] and not os.path.exists(CFG["tags_csv"]):
        raise FileNotFoundError(f"tags_csv not found: {CFG['tags_csv']}")
    if not _read_api_key():
        raise RuntimeError("Missing API key. Please export GEMINI_API_KEY or GOOGLE_API_KEY.")

    # 1) 载入 CSV（兼容老 pandas）
    df = read_csv_compat(CFG["csv"], encoding=CFG["encoding"], encoding_errors=CFG["errors"])
    if df.empty:
        raise ValueError("Input CSV has no rows.")

    # 2) 标题列（若设定列不存在，自动回退）
    title_col = CFG["title_col"] or autodetect_title_column(df)
    if title_col not in df.columns:
        # 回退自动检测，并提示
        detected = autodetect_title_column(df)
        print(f"⚠️ Title column '{title_col}' not found. Auto-detected '{detected}' instead.")
        title_col = detected

    # 使用整个 CSV 文件
    titles = df[title_col].astype(str).fillna("").tolist()

    allowed_tags = load_allowed_tags(CFG["tags_csv"], CFG["encoding"], CFG["errors"])

    print(f"Loaded {len(df)} rows. Title column: {title_col}")
    print(f"Using model: {CFG['model']}. Sleep per request: {CFG['rate']}s")
    print(f"Keywords per tag: {CFG['keywords_per_tag']}, Min support: {CFG['keywords_min_support']}")
    print(f"Allowed tags ({len(allowed_tags)}): {', '.join(allowed_tags)}")

    # 3) 每标题匹配标签（2–4）
    matches = run_matching(
        titles,
        model_name=CFG["model"],
        rate_limit_s=CFG["rate"],
        allowed_tags=allowed_tags
    )

    # 4) 合并并保存匹配结果
    matched_tags_series = [", ".join(m.get("matched_tags", [])) for m in matches]
    tag1 = [nth_or_none(m.get("matched_tags", []), 0) for m in matches]
    tag2 = [nth_or_none(m.get("matched_tags", []), 1) for m in matches]
    tag3 = [nth_or_none(m.get("matched_tags", []), 2) for m in matches]
    tag4 = [nth_or_none(m.get("matched_tags", []), 3) for m in matches]

    out_df = df.copy()
    out_df["Matched_Tags"] = matched_tags_series
    out_df["Tag_1"] = tag1
    out_df["Tag_2"] = tag2
    out_df["Tag_3"] = tag3
    out_df["Tag_4"] = tag4
    out_df.to_csv(CFG["out"], index=False, encoding="utf-8")

    # 5) 聚合到每个标签
    tag_to_titles: Dict[str, List[str]] = {t: [] for t in allowed_tags}
    for title, m in zip(titles, matches):
        for t in m.get("matched_tags", []):
            if t in tag_to_titles:
                tag_to_titles[t].append(title)

    # 6) 过滤低支持度标签
    tag_to_titles = {t: lst for t, lst in tag_to_titles.items() if len(lst) >= CFG["keywords_min_support"]}

    # 7) 每标签提取关键词并保存
    tag_keywords = run_keywords(
        tag_to_titles,
        model_name=CFG["model"],
        rate_limit_s=CFG["rate"],
        topk=CFG["keywords_per_tag"]
    )

    rows = []
    for tag, titles_for_tag in tag_to_titles.items():
        kws = tag_keywords.get(tag, [])
        examples = "; ".join(titles_for_tag[:3])
        rows.append({
            "Tag": tag,
            "Support": len(titles_for_tag),
            "Keywords": ", ".join(kws),
            "Examples": examples
        })
    kw_df = pd.DataFrame(rows, columns=["Tag", "Support", "Keywords", "Examples"])
    kw_df.to_csv(CFG["keywords_out"], index=False, encoding="utf-8")

    print(f"Done.\n- Matched tags: {CFG['out']}\n- Tag keywords: {CFG['keywords_out']}")

if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # 强制打印完整错误栈，避免你只看到 "main()" 的那一行
        print("❌ 程序出错：", repr(e))
        traceback.print_exc()
        raise