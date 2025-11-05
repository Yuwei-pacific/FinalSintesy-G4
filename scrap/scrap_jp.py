from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import csv
import time
from datetime import datetime

def fetch_google_news(year, keyword="mukbang", lang="ja"):
    chrome_options = Options()
    chrome_options.add_argument("--headless")
    driver = webdriver.Chrome(options=chrome_options)
    query = f"{keyword} {year} モッパン"
    url = f"https://www.google.com/search?q={query}&hl=ja&tbm=nws"
    driver.get(url)
    articles = []
    time.sleep(2)
    items = driver.find_elements(By.CSS_SELECTOR, ".dbsr")
    for item in items[:25]:
        title_elem = item.find_element(By.CSS_SELECTOR, "div.JheGif.nDgy9d")
        link_elem = item.find_element(By.TAG_NAME, "a")
        source_elem = item.find_element(By.CSS_SELECTOR, ".XTjFC.WF4CUc")
        date_elem = item.find_element(By.CSS_SELECTOR, ".WG9SHc span")
        articles.append({
            "Year": year,
            "Lang": lang,
            "Title": title_elem.text if title_elem else "",
            "Link": link_elem.get_attribute("href") if link_elem else "",
            "Published": date_elem.text if date_elem else "",
            "InferredDate": date_elem.text if date_elem else "",
            "Source": source_elem.text if source_elem else "",
            "Score": 10 - len(articles)/2,
            "Fetched_At": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        })
    driver.quit()
    return articles

if __name__ == "__main__":
    all_articles = []
    for year in range(2018, 2026):
        print(f"Fetching {year}...")
        res = fetch_google_news(year)
        all_articles.extend(res)
        time.sleep(3)
    with open("mukbang_jp_news_full.csv", "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[
            "Year","Lang","Title","Link","Published",
            "InferredDate","Source","Score","Fetched_At"])
        writer.writeheader()
        writer.writerows(all_articles)
