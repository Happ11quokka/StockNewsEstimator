"""
KST 타임존 정정 입력 생성 (CSV 저장, 비파괴)
──────────────────────────────────
merged_sentiment.xlsx 의 published_datetime_raw(+09:00, 한국시간)에서
published_datetime / published_date / published_time / market_time 을
한국시간(KST) 기준으로 재계산하여 merged_sentiment_kst.csv 로 저장한다.
"""

import pandas as pd
from pathlib import Path

# ─────────────────────────────────────────
# 파일 경로
# ─────────────────────────────────────────
SENT_IN = Path("/Users/tigon2/Downloads/비즈랩/data/final_data/merged_sentiment.xlsx")
KRX_CSV = Path("/Users/tigon2/Downloads/비즈랩/data/final_data/krx_all_markets_2021_2025.csv")
SENT_OUT = Path("/Users/tigon2/Downloads/비즈랩/data/final_data/merged_sentiment_kst.csv")

KEEP = [
    "일자", "제목", "matched_company", "matched_isin", "URL",
    "published_datetime_raw", "published_datetime", "published_date",
    "published_time", "market_time", "gpt_sentiment",
]

OPEN_T = "09:00:00"
CLOSE_T = "15:30:00"


def main():
    print("▶ 1. merged_sentiment 로드...")
    df = pd.read_excel(SENT_IN)
    print(f"   {len(df):,}행 / 컬럼 {len(df.columns)}개")

    print("▶ 2. KRX 거래일 로드...")
    krx_dates = pd.read_csv(KRX_CSV, usecols=["date"])
    valid_dates = set(pd.to_datetime(krx_dates["date"]).dt.strftime("%Y-%m-%d"))
    print(f"   거래일 {len(valid_dates):,}일")

    print("▶ 3. KST 기준 재계산...")
    before = df["market_time"].value_counts(dropna=False)

    raw = pd.to_datetime(
        df["published_datetime_raw"],
        utc=True,
        errors="coerce"
    )

    kst = raw.dt.tz_convert("Asia/Seoul").dt.tz_localize(None)

    df["published_datetime"] = kst.dt.strftime("%Y-%m-%d %H:%M:%S")
    df["published_date"] = kst.dt.normalize()
    df["published_time"] = kst.dt.strftime("%H:%M:%S")

    date_str = kst.dt.strftime("%Y-%m-%d")
    time_str = kst.dt.strftime("%H:%M:%S")

    ok = kst.notna()
    trading = date_str.isin(valid_dates)

    mt = pd.Series(pd.NA, index=df.index, dtype="object")

    mt[ok & ~trading] = "DAY-OFF"

    trade = ok & trading
    mt[trade & (time_str < OPEN_T)] = "PRE"
    mt[trade & (time_str >= OPEN_T) & (time_str <= CLOSE_T)] = "IN"
    mt[trade & (time_str > CLOSE_T)] = "AFTER"

    df["market_time"] = mt

    print("\n[변경 전] market_time 분포")
    print(before.to_string())

    print("\n[변경 후] market_time 분포")
    print(df["market_time"].value_counts(dropna=False).to_string())

    print("\n▶ 4. CSV 저장...")
    out = df[[c for c in KEEP if c in df.columns]].copy()

    SENT_OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(SENT_OUT, index=False, encoding="utf-8-sig")

    print(f"   저장 완료: {SENT_OUT}")
    print(f"   저장 행 수: {len(out):,}행 / 컬럼 {len(out.columns)}개")


if __name__ == "__main__":
    main()