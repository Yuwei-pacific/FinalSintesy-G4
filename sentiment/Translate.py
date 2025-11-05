import pandas as pd
from deep_translator import GoogleTranslator
from tqdm import tqdm
import re
import time
import os
import math

# ==============================
# 参数设置
# ==============================
INPUT_FILE = "/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/Mukbang Dataset Final - Sheet2-2.csv"   # 原始文件
OUTPUT_DIR = "/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/translated_v3"                               # 输出目录
os.makedirs(OUTPUT_DIR, exist_ok=True)
OUTPUT_FILE = os.path.join(OUTPUT_DIR, "translated.csv")  # 修正为具体文件名

# ==============================
# Step 1: 读取数据
# ==============================
print("📄 正在读取数据...")
df = pd.read_csv(INPUT_FILE, encoding="utf-8-sig", on_bad_lines="skip", quotechar='"')
print(f"✅ 成功读取 {len(df)} 条新闻。")

# ==============================
# Step 2: 初始化翻译器（复用会更稳）
# ==============================
translator_auto  = GoogleTranslator(source='auto',  target='en')
translator_zh_tw = GoogleTranslator(source='zh-TW', target='en')  # 针对繁体中文
translator_zh_cn = GoogleTranslator(source='zh-CN', target='en')  # 兜底：简体中文

# —— CJK 检测：覆盖基本区、扩展A、兼容区、扩展B~F（高位平面）
CJK_PATTERN = re.compile(r"[\u3400-\u4DBF\u4E00-\u9FFF\uF900-\uFAFF\U00020000-\U0002EBEF]")

def has_cjk(text: str) -> bool:
    if not isinstance(text, str) or not text.strip():
        return False
    return bool(CJK_PATTERN.search(text))

# —— 中文标点 -> 英文标点，避免“只有中文引号”导致看起来像没翻
PUNCT_MAP = str.maketrans({
    "“": '"', "”": '"', "„": '"', "‟": '"', "「": '"', "」": '"', "『": '"', "』": '"',
    "‘": "'", "’": "'", "‚": "'", "‛": "'",
    "，": ",", "。": ".", "！": "!", "？": "?", "：": ":", "；": ";",
    "（": "(", "）": ")", "【": "[", "】": "]", "《": "<", "》": ">",
    "、": ",", "—": "-", "～": "~", "￥": "$"
})
def normalize_punct(text: str) -> str:
    if not isinstance(text, str):
        return text
    return text.translate(PUNCT_MAP)

# ==============================
# Step 3: 面向 VADER 的“完全英文化”函数（含繁体支持）
# ==============================
def text_for_vader(text: str, retries=3, delay=1.2) -> str:
    """
    返回：适合喂给 VADER 的英文文本。
    逻辑：
      1) 统一标点
      2) 若含CJK -> 先 auto 翻；若仍有CJK -> 强制 zh-TW 翻；仍有 -> zh-CN 兜底
      3) 若原本就是英文/拉丁字符，不翻译，直接规范标点
    """
    if not isinstance(text, str) or not text.strip():
        return ""

    # 先规范标点，避免“只剩中文引号”的假阳性
    base = normalize_punct(text)

    # 若不含 CJK，直接返回规范后的文本（不浪费配额）
    if not has_cjk(base):
        return base

    # 尝试 1：auto
    for k in range(retries):
        try:
            out = translator_auto.translate(base)
            out = normalize_punct(out)
            if not has_cjk(out):
                return out
        except Exception as e:
            print(f"⚠️ auto 翻译失败 第{k+1}次: {e}")
            time.sleep(delay)

    # 尝试 2：强制繁体中文源 zh-TW
    for k in range(retries):
        try:
            out = translator_zh_tw.translate(base)
            out = normalize_punct(out)
            if not has_cjk(out):
                return out
        except Exception as e:
            print(f"⚠️ zh-TW 翻译失败 第{k+1}次: {e}")
            time.sleep(delay)

    # 尝试 3：兜底 zh-CN
    for k in range(retries):
        try:
            out = translator_zh_cn.translate(base)
            out = normalize_punct(out)
            return out  # 到这一步就算还有个别汉字，也返回结果给 VADER
        except Exception as e:
            print(f"⚠️ zh-CN 翻译失败 第{k+1}次: {e}")
            time.sleep(delay)

    # 全部失败：至少返回规范标点后的原文
    return base

# ==============================
# Step 4: 生成 Title_en（喂给 VADER 用）
# ==============================
print("🌍 正在将标题处理为 VADER 可用的英文...")
tqdm.pandas()
df["Title_en"] = df["Title"].progress_apply(text_for_vader)

# ==============================
# Step 5: 保存结果（UTF-8-SIG，Excel 不乱码）
# ==============================
df.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")
print(f"\n✅ 完成，共 {len(df)} 条。")
print(f"📄 结果保存至：{OUTPUT_FILE}")
print("📘 包含列：Year, Lang, Title, Title_en, Link, Published, Source")