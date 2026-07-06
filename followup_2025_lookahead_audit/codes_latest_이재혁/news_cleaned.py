import pandas as pd
import re

# =========================
# 1. 파일 로드
# =========================
news_df = pd.read_excel("/Users/tigon2/Downloads/비즈랩/data/news_raw/NewsResult_20210101-20210331.xlsx")
company_df = pd.read_csv("/Users/tigon2/Downloads/비즈랩/data/final_data/company_isin.csv")
output_path = "/Users/tigon2/Downloads/비즈랩/cleaned_2510.xlsx"


# =========================
# 2. 기업명 정리
# =========================
company_df = company_df.rename(columns={"기업명": "company_name"})
company_df = company_df.dropna()

# 문자열 정규화 함수
def normalize_text(text):
    if pd.isna(text):
        return ""
    text = str(text).strip()
    text = re.sub(r"\(주\)|㈜", "", text)  # (주), ㈜ 제거
    text = re.sub(r"\s+", "", text)       # 공백 제거
    return text

company_df["company_name_norm"] = company_df["company_name"].apply(normalize_text)

# 기업 dict 생성
company_map = {}
for _, row in company_df.iterrows():
    company_map[row["company_name_norm"]] = {
        "company_name": row["company_name"],
        "isin": row["isin"]
    }

company_names_norm = list(company_map.keys())

# =========================
# 3. 기관 → 기업 매칭
# =========================
def match_companies(org_text):
    if pd.isna(org_text):
        return []

    org_list = [x.strip() for x in str(org_text).split(",") if x.strip()]
    matched = []

    for org in org_list:
        org_norm = normalize_text(org)

        # 1) 완전일치
        if org_norm in company_map:
            matched.append(company_map[org_norm])
            continue

        # 2) 부분일치
        for comp_norm in company_names_norm:
            if comp_norm in org_norm or org_norm in comp_norm:
                matched.append(company_map[comp_norm])
                break

    # 중복 제거
    unique = {}
    for item in matched:
        key = (item["company_name"], item["isin"])
        unique[key] = item

    return list(unique.values())

# =========================
# 4. 적용
# =========================
news_df["matched"] = news_df["기관"].apply(match_companies)

news_df["matched_company"] = news_df["matched"].apply(
    lambda x: ", ".join([d["company_name"] for d in x])
)

news_df["matched_isin"] = news_df["matched"].apply(
    lambda x: ", ".join([str(d["isin"]) for d in x])
)

news_df["matched_count"] = news_df["matched"].apply(len)

# =========================
# 5. 필터링 + 저장
# =========================
result_df = news_df[news_df["matched_count"] > 0][
    ["일자", "제목", "기관", "matched_company", "matched_isin", "URL", "본문"]
]

result_df.to_excel(output_path, index=False)

print("완료 ✅")
print("전체 뉴스:", len(news_df))
print("매칭된 뉴스:", len(result_df))