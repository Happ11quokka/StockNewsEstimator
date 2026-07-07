import os
import pandas as pd
from pykrx import stock

# =========================
# 파일 경로
# =========================
input_file = '/Users/tigon2/Downloads/비즈랩/cleaned_context/2510.xlsx'
output_file = '/Users/tigon2/Downloads/비즈랩/stocktime/2510_labeled.xlsx'

os.makedirs(os.path.dirname(output_file), exist_ok=True)

# =========================
# KRX 실제 거래일 가져오기
# =========================
trading_days = stock.get_market_ohlcv_by_date("20210101", "20251231", "005930")
valid_dates = set(pd.to_datetime(trading_days.index).strftime('%Y-%m-%d'))

# =========================
# 장전/장중/장후/휴일 판단 함수
# =========================
def classify_market_time(dt_value):
    if pd.isna(dt_value):
        return None

    try:
        dt = pd.to_datetime(dt_value)
        date_str = dt.strftime('%Y-%m-%d')
        time_str = dt.strftime('%H:%M:%S')

        # 거래일 아니면 휴일
        if date_str not in valid_dates:
            return 'DAY-OFF'
        # 거래일 + 시간 구분
        elif time_str < '09:00:00':
            return 'PRE'
        elif time_str <= '15:30:00':
            return 'IN'
        else:
            return 'AFTER'

    except Exception:
        return None

# =========================
# 엑셀 읽기
# =========================
df = pd.read_excel(input_file, engine='openpyxl')

# =========================
# published_datetime 만들기
# 1순위: published_datetime 컬럼 있으면 그거 사용
# 2순위: published_date + published_time 합치기
# =========================
if 'published_datetime' in df.columns:
    dt_series = df['published_datetime']

elif 'published_date' in df.columns and 'published_time' in df.columns:
    dt_series = df['published_date'].astype(str).str.strip() + ' ' + df['published_time'].astype(str).str.strip()

else:
    raise ValueError("published_datetime 컬럼이 없고, published_date / published_time 컬럼도 없습니다.")

# =========================
# N열에 결과 넣기
# =========================
df['market_time'] = dt_series.apply(classify_market_time)

# N열 위치로 강제 이동
cols = df.columns.tolist()
cols.remove('market_time')
cols.insert(13, 'market_time')   # N열 = 14번째 = index 13
df = df[cols]

# =========================
# 저장
# =========================
df.to_excel(output_file, index=False, engine='openpyxl')

print(f'완료: {output_file}')