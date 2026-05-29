"""
KRX(KOSPI) 일별 OHLCV + 시가총액 다운로드 → krx_all_markets_2021_2025.csv
─────────────────────────────────────────────────────────────────────
pykrx 사용. 종목 수백 개 × 5년이라 수십 분 소요될 수 있습니다.

생성 컬럼: date, isin, name, market_name, open, high, low, close,
           volume, value, market_cap, listed_shares, FLUC_RT
(백테스트 파이프라인이 실제로 쓰는 컬럼: date, isin, open, close, volume, market_cap)

주의: get_market_ticker_list(END)는 END 시점 상장 종목만 반환하므로,
      기간 중 상장폐지된 종목은 누락될 수 있습니다(필요 시 여러 기준일의 합집합으로 보완).
"""
from pathlib import Path
import time
import pandas as pd
from pykrx import stock

OUT   = Path(__file__).resolve().parent / "krx_all_markets_2021_2025.csv"
START = "20210101"
END   = "20251231"
SLEEP = 0.2   # API rate-limit 완화


def main():
    tickers = stock.get_market_ticker_list(END, market="KOSPI")
    print(f"KOSPI 종목 {len(tickers)}개 다운로드 시작 (예상 수십 분)...")
    frames = []
    for i, t in enumerate(tickers, 1):
        try:
            ohlcv = stock.get_market_ohlcv_by_date(START, END, t)
            cap   = stock.get_market_cap_by_date(START, END, t)
        except Exception as e:
            print(f"  [skip] {t}: {e}")
            time.sleep(0.5)
            continue
        if ohlcv is None or ohlcv.empty:
            continue
        df = ohlcv.rename(columns={
            "시가": "open", "고가": "high", "저가": "low", "종가": "close",
            "거래량": "volume", "거래대금": "value", "등락률": "FLUC_RT",
        })
        if cap is not None and not cap.empty:
            df["market_cap"]    = cap["시가총액"].reindex(df.index)
            df["listed_shares"] = cap["상장주식수"].reindex(df.index)
        df["isin"]        = t           # pykrx 티커 = 6자리 단축코드 (파이프라인 join 키)
        df["name"]        = stock.get_market_ticker_name(t)
        df["market_name"] = "KOSPI"
        df = df.reset_index().rename(columns={"날짜": "date"})
        frames.append(df)
        if i % 50 == 0:
            print(f"  {i}/{len(tickers)} ...")
        time.sleep(SLEEP)

    out = pd.concat(frames, ignore_index=True)
    cols = ["date", "isin", "name", "market_name", "open", "high", "low",
            "close", "volume", "value", "market_cap", "listed_shares", "FLUC_RT"]
    out = out[[c for c in cols if c in out.columns]]
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    out.to_csv(OUT, index=False, encoding="utf-8-sig")
    print(f"저장 완료: {OUT}  ({len(out):,}행, {out['isin'].nunique()}종목)")


if __name__ == "__main__":
    main()
