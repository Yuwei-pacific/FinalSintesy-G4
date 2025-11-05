from deep_translator import GoogleTranslator
import pandas as pd
import re
import time

# === 1️⃣ 设置 CSV 文件路径 ===
input_file = "mukbang_out/translated.csv"           # ← 在这里输入你的原始 CSV 文件路径
output_file = "mukbang_out/wanquanfanyi.csv"  # ← 翻译后保存的新文件名

# === 2️⃣ 检测是否含繁体中文 ===
def contains_traditional_chinese(text):
    if not isinstance(text, str):
        return False
    return bool(re.search(r'[\u4e00-\u9fff]', text))

# === 3️⃣ 翻译函数（带重试与错误处理） ===
def translate_traditional_to_english(text, retries=3, delay=2):
    if contains_traditional_chinese(text):
        for attempt in range(retries):
            try:
                translated = GoogleTranslator(source='auto', target='en').translate(text)
                return translated
            except Exception as e:
                print(f"⚠️ 第 {attempt+1} 次翻译出错: {e}")
                time.sleep(delay)
        return text  # 如果三次都失败，返回原文
    else:
        return text

# === 4️⃣ 读取 CSV 并检查列 ===
df = pd.read_csv(input_file)

if "Title_en" not in df.columns:
    raise ValueError("❌ 没有找到 'Title_en' 这一列，请确认列名正确。")

# === 5️⃣ 翻译并创建新列 'wanquanfanyi' ===
total = len(df)
translated_results = []

for idx, text in enumerate(df["Title_en"], 1):
    translated_text = translate_traditional_to_english(text)
    translated_results.append(translated_text)
    if idx % 10 == 0 or idx == total:
        print(f"✅ 已处理 {idx}/{total} 行")

df["wanquanfanyi"] = translated_results

# === 6️⃣ 保存结果 ===
df.to_csv(output_file, index=False, encoding='utf-8-sig')
print(f"\n🎉 翻译完成！结果已保存到: {output_file}")