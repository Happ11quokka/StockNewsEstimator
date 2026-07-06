import pandas as pd

input_path = "/Users/tigon2/Downloads/비즈랩/codes/krx_all_markets_2021_2025.csv"
output_path = "/Users/tigon2/Downloads/비즈랩/codes/company_isin.csv"

df = pd.read_csv(input_path)

# 필요한 컬럼만 선택
df = df[['isin', 'name']]

# 중복 제거 (같은 기업 여러 날짜 있음)
df = df.drop_duplicates()

# 컬럼 이름 변경 (선택)
df.columns = ['isin', '기업명']

# 저장
df.to_csv(output_path, index=False, encoding="utf-8-sig")

print("완료:", output_path)