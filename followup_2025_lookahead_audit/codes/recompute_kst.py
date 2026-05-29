"""
KST 타임존 정정 입력 생성 (비파괴)
──────────────────────────────────
merged_sentiment.xlsx 의 published_datetime_raw(+09:00, 한국시간)에서
published_datetime / published_date / published_time 및 market_time 을
한국시간(KST) 기준으로 재계산하여 merged_sentiment_kst.xlsx 로 저장한다.
gpt_sentiment 등 나머지 값은 그대로 보존하며, 원본 파일은 건드리지 않는다.

배경: 기존 파이프라인(news_context_dates.py / fill_missing_dates.py)이 KST를
      UTC로 변환(-9h)해 저장 → 장중/장후 뉴스가 PRE로 오분류 → 룩어헤드 편향.
"""
import pandas as pd
from pathlib import Path

BASE     = Path(__file__).resolve().parents[1]          # 프로젝트 루트
SENT_IN  = BASE / "output" / "merged_sentiment.xlsx"
KRX_CSV  = BASE / "output" / "krx_all_markets_2021_2025.csv"
SENT_OUT = BASE / "output" / "merged_sentiment_kst.xlsx"

# 다운스트림(포트폴리오) 및 유용성을 위해 유지할 컬럼
KEEP = [
    "일자", "제목", "matched_company", "matched_isin", "URL",
    "published_datetime_raw", "published_datetime", "published_date",
    "published_time", "market_time", "gpt_sentiment",
]

OPEN_T  = "09:00:00"   # 장 시작
CLOSE_T = "15:30:00"   # 장 마감


def main():
    print("▶ 1. merged_sentiment 로드...")
    df = pd.read_excel(SENT_IN)
    print(f"   {len(df):,}행  컬럼 {len(df.columns)}개")

    print("▶ 2. KRX 거래일 로드 (휴장 판단용)...")
    krx_dates = pd.read_csv(KRX_CSV, usecols=["date"])
    valid_dates = set(pd.to_datetime(krx_dates["date"]).dt.strftime("%Y-%m-%d"))
    print(f"   거래일 {len(valid_dates):,}일")

    print("▶ 3. 한국시간(KST) 재계산...")
    before = df["market_time"].value_counts(dropna=False)

    # +09:00 원본을 UTC로 파싱 후 KST로 변환 → 한국시간 벽시계(naive)
    raw = pd.to_datetime(df["published_datetime_raw"], utc=True, errors="coerce")
    kst = raw.dt.tz_convert("Asia/Seoul").dt.tz_localize(None)

    df["published_datetime"] = kst.dt.strftime("%Y-%m-%d %H:%M:%S")
    df["published_date"]     = kst.dt.normalize()
    df["published_time"]     = kst.dt.strftime("%H:%M:%S")

    # market_time 재분류 (pre_in_after_dayoff.classify_market_time 규칙과 동일)
    date_str = kst.dt.strftime("%Y-%m-%d")
    time_str = kst.dt.strftime("%H:%M:%S")
    ok       = kst.notna()
    trading  = date_str.isin(valid_dates)

    mt = pd.Series(pd.NA, index=df.index, dtype="object")
    mt[ok & ~trading] = "DAY-OFF"
    trade = ok & trading
    mt[trade & (time_str <  OPEN_T)]                          = "PRE"
    mt[trade & (time_str >= OPEN_T) & (time_str <= CLOSE_T)]  = "IN"
    mt[trade & (time_str >  CLOSE_T)]                         = "AFTER"
    df["market_time"] = mt

    print("\n   [변경 전] market_time 분포")
    print(before.to_string())
    print("\n   [변경 후] market_time 분포 (KST)")
    print(df["market_time"].value_counts(dropna=False).to_string())

    print("\n▶ 4. 저장...")
    out = df[[c for c in KEEP if c in df.columns]].copy()
    SENT_OUT.parent.mkdir(parents=True, exist_ok=True)
    # strings_to_urls=False: URL 컬럼을 하이퍼링크로 자동변환하지 않음(엑셀 65,530개 제한 경고 방지)
    with pd.ExcelWriter(
        SENT_OUT, engine="xlsxwriter",
        engine_kwargs={"options": {"strings_to_urls": False}},
    ) as xw:
        out.to_excel(xw, index=False)
    print(f"   저장 완료: {SENT_OUT}  ({len(out):,}행, {len(out.columns)}컬럼)")


if __name__ == "__main__":
    main()
