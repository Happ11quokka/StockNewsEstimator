import pandas as pd
import requests
import re
import time
import os
from bs4 import BeautifulSoup

# =========================
# 1. 경로 설정
# =========================
input_path = "/Users/tigon2/Downloads/비즈랩/news_cleaned/cleaned_2510.xlsx"
output_path = "/Users/tigon2/Downloads/비즈랩/pre2/pre2_2510_by_company.xlsx"

# 테스트용이면 주석 해제
#test_n = 100
test_n = None

# =========================
# 2. 데이터 로드
# =========================
df = pd.read_excel(input_path)

if test_n is not None:
    df = df.head(test_n)

HEADERS = {"User-Agent": "Mozilla/5.0"}

# =========================
# 3. 텍스트 정규화
# =========================
def normalize_text(text):
    if pd.isna(text):
        return ""
    text = str(text).strip()
    text = re.sub(r"\(주\)|㈜", "", text)
    text = re.sub(r"\s+", "", text)
    return text

# =========================
# 4. 기사 발행시각 추출
# =========================
def extract_published_time(soup):
    meta_candidates = [
        ("meta", {"property": "article:published_time"}, "content"),
        ("meta", {"name": "article:published_time"}, "content"),
        ("meta", {"name": "pubdate"}, "content"),
        ("meta", {"name": "publish-date"}, "content"),
        ("meta", {"name": "date"}, "content"),
        ("meta", {"property": "og:pubdate"}, "content"),
    ]

    for tag, attrs, attr_name in meta_candidates:
        node = soup.find(tag, attrs=attrs)
        if node and node.get(attr_name):
            return node.get(attr_name).strip()

    selectors = [
        "time",
        ".date",
        ".datetime",
        ".publish_time",
        ".publish-date",
        ".article_date",
        ".article-date",
        ".news_date",
        ".txt_date",
    ]

    for sel in selectors:
        node = soup.select_one(sel)
        if node:
            txt = node.get_text(" ", strip=True)
            if txt and len(txt) <= 100:
                return txt

    return ""

# =========================
# 5. 기사 본문 파싱
# =========================
def extract_article_body(soup):
    for tag in soup(["script", "style", "iframe", "noscript"]):
        tag.extract()

    selectors = [
        "article",
        "#articleBody",
        ".article_body",
        ".article-body",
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
    return text

# =========================
# 6. URL에서 본문/시간 가져오기
# =========================
def fetch_article_data(url, fallback_text=""):
    result = {
        "article_text": fallback_text if pd.notna(fallback_text) else "",
        "published_datetime_raw": "",
    }

    if pd.isna(url) or not str(url).strip():
        return result

    try:
        res = requests.get(url, headers=HEADERS, timeout=10)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        published_time = extract_published_time(soup)
        article_text = extract_article_body(soup)

        if len(article_text) < 30:
            article_text = fallback_text if pd.notna(fallback_text) else ""

        result["article_text"] = article_text
        result["published_datetime_raw"] = published_time
        return result

    except Exception:
        return result

# =========================
# 7. 문장 분리
# =========================
def split_sentences(text):
    if pd.isna(text):
        return []

    text = re.sub(r"\s+", " ", str(text)).strip()
    sentences = re.split(r'(?<=[\.\?!])\s+|(?<=다\.)\s+|(?<=요\.)\s+', text)
    return [s.strip() for s in sentences if s.strip()]

# =========================
# 8. 기업별 문맥 추출
# =========================
def extract_context_for_one_company(article_text, company_name, title_text="", window=1):
    company_norm = normalize_text(company_name)
    sentences = split_sentences(article_text)

    exact_sentences = []
    context_blocks = []

    for i, sent in enumerate(sentences):
        sent_norm = normalize_text(sent)

        if company_norm and company_norm in sent_norm:
            exact_sentences.append(sent.strip())

            start = max(0, i - window)
            end = min(len(sentences), i + window + 1)
            context = " ".join(sentences[start:end]).strip()
            context_blocks.append(context)

    # 본문에서 못 찾았으면 제목 fallback
    if not exact_sentences and pd.notna(title_text):
        title_norm = normalize_text(title_text)
        if company_norm and company_norm in title_norm:
            exact_sentences.append(str(title_text).strip())
            context_blocks.append(str(title_text).strip())

    def dedup_keep_order(items):
        seen = set()
        out = []
        for x in items:
            if x not in seen:
                out.append(x)
                seen.add(x)
        return out

    exact_sentences = dedup_keep_order(exact_sentences)
    context_blocks = dedup_keep_order(context_blocks)

    return (
        " || ".join(exact_sentences),
        " || ".join(context_blocks),
        len(context_blocks)
    )

# =========================
# 9. datetime 정리
# =========================
def parse_datetime_safe(raw_text):
    if pd.isna(raw_text) or str(raw_text).strip() == "":
        return None

    try:
        dt = pd.to_datetime(raw_text, errors="coerce", utc=True)
        if pd.isna(dt):
            return None
        # +09:00(KST) 원본을 한국시간 벽시계로 보존. (이전 버그: tz_convert(None)이 UTC를
        # 그대로 떼어내 -9시간 밀려 장중/장후 뉴스가 PRE로 오분류 → 룩어헤드 편향)
        dt = dt.tz_convert("Asia/Seoul").tz_localize(None)
        return dt
    except Exception:
        try:
            dt = pd.to_datetime(raw_text, errors="coerce")
            if pd.isna(dt):
                return None
            return dt
        except Exception:
            return None

# =========================
# 10. 기업별 long-format 결과 생성
# =========================
result_rows = []

for idx, row in df.iterrows():
    url = row.get("URL", "")
    fallback = row.get("본문", "")
    title = row.get("제목", "")
    date_val = row.get("일자", "")
    org_val = row.get("기관", "")
    matched_company = row.get("matched_company", "")
    matched_isin = row.get("matched_isin", "")

    fetched = fetch_article_data(url, fallback_text=fallback)
    article_text = fetched["article_text"]
    published_raw = fetched["published_datetime_raw"]

    dt = parse_datetime_safe(published_raw)
    published_datetime = dt.strftime("%Y-%m-%d %H:%M:%S") if dt is not None else None
    published_date = dt.date() if dt is not None else None
    published_time = dt.time() if dt is not None else None

    companies = [c.strip() for c in str(matched_company).split(",") if c.strip()]
    isins = [i.strip() for i in str(matched_isin).split(",") if i.strip()]

    # 기업-isin 매칭 길이 맞추기
    company_isin_pairs = []
    if len(companies) == len(isins) and len(companies) > 0:
        company_isin_pairs = list(zip(companies, isins))
    else:
        for company in companies:
            company_isin_pairs.append((company, None))

    # 기업이 하나도 없으면 그냥 스킵
    if not company_isin_pairs:
        continue

    for company_name, isin_value in company_isin_pairs:
        exact_sentences, context_text, context_count = extract_context_for_one_company(
            article_text=article_text,
            company_name=company_name,
            title_text=title,
            window=1
        )

        result_rows.append({
            "일자": date_val,
            "제목": title,
            "기관": org_val,
            "matched_company": company_name,
            "matched_isin": isin_value,
            "URL": url,
            "published_datetime_raw": published_raw,
            "published_datetime": published_datetime,
            "published_date": published_date,
            "published_time": published_time,
            "company_exact_sentences": exact_sentences,
            "company_context": context_text,
            "context_block_count": context_count,
        })

    time.sleep(0.05)

    if (idx + 1) % 50 == 0:
        print(f"{idx+1}개 기사 처리 완료")

# =========================
# 11. 저장
# =========================
result_df = pd.DataFrame(result_rows)

os.makedirs(os.path.dirname(output_path), exist_ok=True)
result_df.to_excel(output_path, index=False)

print("완료 ✅")
print("원본 기사 수:", len(df))
print("기업별 결과 행 수:", len(result_df))
print("문맥 추출 성공 행 수:", (result_df["company_context"].fillna("").str.strip() != "").sum())
print("시간 추출 성공 행 수:", result_df["published_datetime"].notna().sum())
print("저장 위치:", output_path)