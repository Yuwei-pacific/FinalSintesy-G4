import pandas as pd
import nltk
from nltk.sentiment.vader import SentimentIntensityAnalyzer
from tqdm import tqdm

# ==============================
# 参数设置
# ==============================
INPUT_FILE = "/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/Mukbang Dataset Final translated.csv"    # 含有 Title_en 列的文件
OUTPUT_FILE = "/Users/yuwei/Documents/GitHub/FinalSintesy-G4/mukbang_out/Mukbang Dataset Final sentiment.csv" # 输出文件

# ==============================
# Step 1: 初始化 VADER
# ==============================
try:
    nltk.data.find('sentiment/vader_lexicon.zip')
except:
    nltk.download('vader_lexicon', quiet=True)

analyzer = SentimentIntensityAnalyzer()

# ==============================
# Step 2: 读取数据
# ==============================
print("📄 正在读取数据...")
df = pd.read_csv(INPUT_FILE, encoding="utf-8-sig", on_bad_lines="skip", quotechar='"')
print(f"✅ 成功读取 {len(df)} 条新闻。")

# 确保有 Title_en 列
if "Title_en" not in df.columns:
    raise ValueError("❌ 未找到 'Title_en' 列，请确保文件已包含英文翻译标题。")

# ==============================
# Step 3: 情绪分析函数
# ==============================
def analyze_sentiment(text):
    if not isinstance(text, str) or text.strip() == "":
        return "Neutral", 0.0
    score = analyzer.polarity_scores(text)["compound"]
    if score >= 0.05:
        sentiment = "Positive"
    elif score <= -0.05:
        sentiment = "Negative"
    else:
        sentiment = "Neutral"
    return sentiment, score

# ==============================
# Step 4: 执行情绪分析
# ==============================
print("💬 正在进行情绪分析...")
tqdm.pandas()
results = df["Title_en"].progress_apply(analyze_sentiment)
df["Sentiment"] = results.apply(lambda x: x[0])
df["Compound"] = results.apply(lambda x: x[1])

# ==============================
# Step 5: 保存结果
# ==============================
df.to_csv(OUTPUT_FILE, index=False, encoding="utf-8-sig")
print(f"\n✅ 情绪分析完成，共 {len(df)} 条新闻。")
print(f"📄 结果已保存至：{OUTPUT_FILE}")
print("📘 包含列：Year, Lang, Title_en, Sentiment, Compound, Link")