"""
신호 종목 OHLCV 다운로드 (세그먼트 분석용)
──────────────────────────────────────────
merged_sentiment.xlsx 의 matched_isin(단일 6자리)에 등장하는 종목만 pykrx로
일별 OHLCV를 받아 krx_all_markets_2021_2025.csv 로 저장한다.

원본 download_krx.py 대비 차이:
- get_market_ticker_list / get_market_cap 의존 제거(일부 환경에서 차단됨).
  세그먼트 분석은 규모를 baseline 라벨로 분류하므로 market_cap이 필요 없다.
- 신호에 실제 등장하는 종목만 받아 더 빠르고, 엔진이 쓰는 가격만 포함.

생성 컬럼: date, isin, open, high, low, close, volume
"""
from pathlib import Path
import sys
import time
import openpyxl
import pandas as pd
from pykrx import stock

BASE  = Path(__file__).resolve().parents[1]
SENT  = BASE / "output" / "merged_sentiment.xlsx"
OUT   = BASE / "output" / "krx_all_markets_2021_2025.csv"
START = "20210101"
END   = "20251231"
SLEEP = 0.15


def distinct_signal_isins(path):
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb.active
    hdr = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    col = hdr.index("matched_isin")
    out = set()
    for row in ws.iter_rows(min_row=2, values_only=True):
        v = row[col]
        if v is None:
            continue
        s = str(v).strip()
        if s and "," not in s:
            out.add(s.zfill(6))
    wb.close()
    return sorted(out)


def main():
    print("▶ 1. 신호 종목 추출...", flush=True)
    tickers = distinct_signal_isins(SENT)
    print(f"   고유 종목 {len(tickers)}개", flush=True)

    print("▶ 2. OHLCV 다운로드...", flush=True)
    frames, fail = [], []
    for i, t in enumerate(tickers, 1):
        try:
            ohlcv = stock.get_market_ohlcv_by_date(START, END, t)
        except Exception as e:
            fail.append((t, repr(e)))
            time.sleep(0.4)
            continue
        if ohlcv is None or ohlcv.empty:
            fail.append((t, "empty"))
            continue
        df = ohlcv.rename(columns={
            "시가": "open", "고가": "high", "저가": "low",
            "종가": "close", "거래량": "volume",
        })[["open", "high", "low", "close", "volume"]].copy()
        df["isin"] = t
        df = df.reset_index().rename(columns={"날짜": "date"})
        frames.append(df)
        if i % 50 == 0:
            print(f"   {i}/{len(tickers)}  (fail {len(fail)})", flush=True)
        time.sleep(SLEEP)

    if not frames:
        print("ERROR: 받은 데이터 없음", flush=True)
        sys.exit(1)

    out = pd.concat(frames, ignore_index=True)
    out = out[["date", "isin", "open", "high", "low", "close", "volume"]]
    out["date"] = pd.to_datetime(out["date"]).dt.strftime("%Y-%m-%d")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False, encoding="utf-8-sig")
    print(f"▶ 3. 저장 완료: {OUT}  ({len(out):,}행, {out['isin'].nunique()}종목, 실패 {len(fail)})",
          flush=True)
    if fail:
        print("   실패 예시:", fail[:5], flush=True)


if __name__ == "__main__":
    main()
