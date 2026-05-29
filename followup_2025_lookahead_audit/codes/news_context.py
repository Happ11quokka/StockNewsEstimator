import pandas as pd
import requests
import re
import time
import os
from bs4 import BeautifulSoup

# =========================
# 1. 경로 설정
# =========================
input_path = "/Users/tigon2/Downloads/비즈랩/news_cleaned/cleaned_2101.xlsx"
output_path = "/Users/tigon2/Downloads/비즈랩/pre/pre_2101.xlsx"

# =========================
# 2. 데이터 로드
# =========================
df = pd.read_excel(input_path)

# =========================
# 3. 문자열 정규화
# =========================
def normalize_text(text):
    if pd.isna(text):
        return ""
    text = str(text).strip()
    text = re.sub(r"\(주\)|㈜", "", text)
    text = re.sub(r"\s+", "", text)
    return text

# =========================
# 4. 기사 본문 크롤링
# =========================
HEADERS = {"User-Agent": "Mozilla/5.0"}

def fetch_article_text(url, fallback_text=""):
    if pd.isna(url) or not str(url).strip():
        return fallback_text if pd.notna(fallback_text) else ""

    try:
        res = requests.get(url, headers=HEADERS, timeout=10)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        # 불필요 태그 제거
        for tag in soup(["script", "style", "iframe", "noscript"]):
            tag.extract()

        selectors = [
            "article",
            "#articleBody",
            ".article_body",
            ".news_view",
            ".view_cont",
            ".article_view",
            "#newsView",
            ".news_cnt_detail_wrap",
            ".article_txt",
            "#content",
        ]

        text = ""

        for sel in selectors:
            node = soup.select_one(sel)
            if node:
                text = node.get_text(" ", strip=True)
                if len(text) > 200:
                    break

        if len(text) < 100:
            paragraphs = [p.get_text(" ", strip=True) for p in soup.find_all("p")]
            text = " ".join(paragraphs)

        text = re.sub(r"\s+", " ", text).strip()

        if len(text) < 30:
            return fallback_text if pd.notna(fallback_text) else ""

        return text

    except:
        return fallback_text if pd.notna(fallback_text) else ""

# =========================
# 5. 문장 분리
# =========================
def split_sentences(text):
    if pd.isna(text):
        return []

    text = re.sub(r"\s+", " ", str(text)).strip()

    sentences = re.split(r'(?<=[\.\?!다])\s+', text)

    return [s.strip() for s in sentences if s.strip()]

# =========================
# 6. 기업 문맥 추출 (핵심🔥)
# =========================
def extract_company_context(article_text, matched_company_text, title_text="", window=1):
    if pd.isna(matched_company_text):
        return ""

    companies = [c.strip() for c in str(matched_company_text).split(",") if c.strip()]
    sentences = split_sentences(article_text)

    results = []

    for i, sent in enumerate(sentences):
        sent_norm = normalize_text(sent)

        for company in companies:
            comp_norm = normalize_text(company)

            if comp_norm and comp_norm in sent_norm:
                start = max(0, i - window)
                end = min(len(sentences), i + window + 1)

                context = " ".join(sentences[start:end])
                results.append(context.strip())
                break

    # 본문에서 못 찾으면 제목 fallback
    if not results and pd.notna(title_text):
        title_norm = normalize_text(title_text)
        for company in companies:
            if normalize_text(company) in title_norm:
                results.append(str(title_text))
                break

    # 중복 제거
    unique = []
    seen = set()
    for r in results:
        if r not in seen:
            unique.append(r)
            seen.add(r)

    return " || ".join(unique)

# =========================
# 7. 전체 처리
# =========================
article_texts = []
contexts = []

for idx, row in df.iterrows():
    url = row.get("URL", "")
    fallback = row.get("본문", "")
    matched_company = row.get("matched_company", "")
    title = row.get("제목", "")

    article_text = fetch_article_text(url, fallback)
    context = extract_company_context(article_text, matched_company, title, window=1)

    article_texts.append(article_text)
    contexts.append(context)

    time.sleep(0.3)

    if (idx + 1) % 50 == 0:
        print(f"{idx+1}개 처리 완료")

# =========================
# 8. 결과 저장
# =========================
df["article_text"] = article_texts
df["company_context"] = contexts
df["has_context"] = df["company_context"].apply(lambda x: 1 if str(x).strip() else 0)

os.makedirs(os.path.dirname(output_path), exist_ok=True)
df.to_excel(output_path, index=False)

print("완료 ✅")
print("전체 뉴스:", len(df))
print("문맥 추출 성공:", df["has_context"].sum())
print("저장 위치:", output_path)