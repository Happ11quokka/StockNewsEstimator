import pandas as pd
import re

# 파일 경로
news_path = "/Users/tigon2/Downloads/비즈랩/news/NewsResult_20210101-20210331.xlsx"
company_path = "/Users/tigon2/Downloads/비즈랩/codes/company_isin.csv"
output_path = "/Users/tigon2/Downloads/비즈랩/news_cleaned/filtered2101.xlsx"

# 1. 데이터 읽기
news_df = pd.read_excel(news_path)
company_df = pd.read_csv(company_path)

# 2. 기업명 컬럼 찾기
if "기업명" in company_df.columns:
    company_names = company_df["기업명"].dropna().astype(str).unique().tolist()
elif "name" in company_df.columns:
    company_names = company_df["name"].dropna().astype(str).unique().tolist()
else:
    raise ValueError("company_isin.csv에 '기업명' 또는 'name' 컬럼이 없습니다.")

# 3. 긴 이름부터 먼저 찾게 정렬
company_names = sorted(company_names, key=len, reverse=True)

# 4. 정규식 패턴 생성
pattern = "|".join(re.escape(name) for name in company_names)

# 5. 기관 + 제목 + 본문 합치기
news_df["combined_text"] = (
    news_df.get("기관", "").fillna("").astype(str) + " " +
    news_df.get("제목", "").fillna("").astype(str) + " " +
    news_df.get("본문", "").fillna("").astype(str)
)

# 6. 뉴스마다 매칭된 모든 기업 찾기
def find_companies(text):
    matches = re.findall(pattern, text)
    unique_matches = list(dict.fromkeys(matches))  # 중복 제거 + 순서 유지
    return ", ".join(unique_matches)

news_df["관련기업"] = news_df["combined_text"].apply(find_companies)

# 7. 관련 기업이 하나라도 있는 뉴스만 남기기
filtered_df = news_df[news_df["관련기업"] != ""].copy()

# 8. 필요한 열만 남기기
columns_needed = ["일자", "제목", "기관", "본문", "url", "관련기업"]
columns_exist = [col for col in columns_needed if col in filtered_df.columns]
filtered_df = filtered_df[columns_exist]

# 9. 저장
filtered_df.to_excel(output_path, index=False, engine="openpyxl")

print(f"완료: {len(filtered_df)}건 저장됨 -> {output_path}")