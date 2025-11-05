import os
import time
import re
import pandas as pd
from tqdm import tqdm
import google.generativeai as genai

# ==============================
# 参数设置
# ==============================
INPUT_FILE = '/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/NEWS_final_datasheet - Foglio1.csv'
OUTPUT_FILE = '/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/Sentiment_Out_Test.csv'

MODEL_NAME = 'gemini-2.5-flash'
API_KEY_ENV = "GOOGLE_API_KEY"

# ==============================
# Step 0: 初始化 Gemini
# ==============================
api_key = os.getenv(API_KEY_ENV)
if not api_key:
    raise RuntimeError(f"❌ 未找到环境变量 {API_KEY_ENV}。请先 export GOOGLE_API_KEY=你的key")

genai.configure(api_key=api_key)
model = genai.GenerativeModel(
    MODEL_NAME,
    system_instruction=(
        "You are a multilingual sentiment classifier for short news headlines. "
        "You can analyze sentiment in any language. "
        "Always output one word: Positive, Neutral, or Negative."
    ),
)

GEN_CONFIG = {
    "temperature": 0.3,
    "top_p": 1.0,
    "top_k": 1,
    "max_output_tokens": 8,
}

# ==============================
# Step 1: 读取数据（仅前10行）
# ==============================
print("📄 正在读取数据...")
df = pd.read_csv(INPUT_FILE, encoding="utf-8-sig", on_bad_lines="skip", quotechar='"')
print(f"✅ 成功读取 {len(df)} 条记录。")

df_test = df.head(10).copy()  # 只取前10条测试

# 找到标题列
title_col = None
for c in df_test.columns:
    if "title" in c.lower():
        title_col = c
        break
if not title_col:
    raise ValueError("❌ 未找到包含 'title' 的列，请检查 CSV 文件。")
print(f"🗞️ 使用标题列: {title_col}")

# ==============================
# Few-shot 指令设计
# ==============================
INSTRUCTION = """You are a multilingual sentiment classifier for news headlines.
Classify the sentiment of the following title as one of:
- Positive
- Neutral
- Negative

Rules:
- Understand any language.
- Output only one word: Positive, Neutral, or Negative.
- If and only if the sentiment is truly ambiguous, choose Neutral. Otherwise, prefer Positive or Negative.

Examples:
Title: "The company’s profits doubled last quarter" -> Positive
Title: "Train derailment causes massive delays" -> Negative
Title: "Government announces economic plan" -> Neutral
Title: "庆祝奥运会胜利落幕" -> Positive
Title: "致命洪灾席卷南部地区" -> Negative
Title: "新一轮科学研究资助启动" -> Neutral

Title:
"""

LABEL_MAP = {"positive": "Positive", "neutral": "Neutral", "negative": "Negative"}
LABEL_REGEX = re.compile(r"\b(positive|neutral|negative)\b", re.IGNORECASE)

def safe_generate(prompt: str, gen_config: dict, max_retries: int = 3):
    """稳健生成函数：检查 candidates/parts，防止 response.text 报错"""
    for attempt in range(max_retries):
        try:
            resp = model.generate_content(prompt, generation_config=gen_config)
            if not getattr(resp, "candidates", None):
                time.sleep(1.2 * (2 ** attempt))
                continue
            cand = resp.candidates[0]
            parts = getattr(cand, "content", None)
            parts = getattr(parts, "parts", None) if parts else None
            if parts:
                for p in parts:
                    if getattr(p, "text", None):
                        return p.text.strip()
            time.sleep(1.2 * (2 ** attempt))
        except Exception:
            if attempt == max_retries - 1:
                return None
            time.sleep(1.5 * (2 ** attempt))
    return None

def classify_with_gemini(title: str) -> str:
    if not isinstance(title, str) or not title.strip():
        return "Neutral"
    prompt = INSTRUCTION + title.strip()[:200]
    raw = safe_generate(prompt, GEN_CONFIG)
    print(f"[DEBUG] 原始输出: {raw}")  # 可选：调试时输出原始内容
    if not raw:
        return "Neutral"
    m = LABEL_REGEX.search(raw)
    if m:
        return LABEL_MAP[m.group(1).lower()]
    low = raw.lower()
    for k in LABEL_MAP:
        if k in low:
            return LABEL_MAP[k]
    return "Neutral"

# ==============================
# Step 3: 执行情绪分析
# ==============================
print("💬 正在进行情绪分析（仅测试前10条，多语言支持）...")
tqdm.pandas()
df_test["Sentiment"] = df_test[title_col].progress_apply(classify_with_gemini)

# ==============================
# Step 4: 保存结果
# ==============================
df_test.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")
print(f"\n✅ 情绪分析完成，共 {len(df_test)} 条。")
print(f"📄 结果已保存至：{OUTPUT_FILE}")
print("📘 包含列示例：Lang, Title, Sentiment")
