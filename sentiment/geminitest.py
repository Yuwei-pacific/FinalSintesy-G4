import os
import google.generativeai as genai

api_key = os.getenv("GOOGLE_API_KEY")
if not api_key:
    raise RuntimeError("没找到 GOOGLE_API_KEY 环境变量！")
genai.configure(api_key=api_key)

model = genai.GenerativeModel('gemini-2.5-flash')
response = model.generate_content("Say hello in Chinese.")
print(response)
