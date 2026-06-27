"""reconcile 검증: 내 데이터로 (1) 전체 유니버스, (2) 매핑 종목만 누적수익률 비교.

전체 유니버스가 커밋된 +12.78%(raw_daily.csv)를 재현하는지 확인 → 엔진/데이터 타당성.
매핑-only와의 차이는 (미매핑 제외 + 일별 등가중 구성 변화)로 해석.
strat을 output/segment/_strat_cache.csv 로 캐시(재사용/보고용).
"""
from pathlib import Path
import pandas as pd
import segment_engine as se

BASE = Path(__file__).resolve().parents[1]
SENT = BASE / "output" / "merged_sentiment_kst.xlsx"
KRX = BASE / "output" / "krx_all_markets_2021_2025.csv"
MAP = BASE / "output" / "company_segment_map.csv"
CACHE = BASE / "output" / "segment" / "_strat_cache.csv"
COMMITTED = BASE / "output" / "final_return" / "raw_daily.csv"


def main():
    sent = se.load_sentiment(SENT)
    krx = se.load_krx(KRX)
    mp = pd.read_csv(MAP, dtype={"isin": str})
    op, cp, tdays, tdix = se.build_price_tables(krx)
    strat = se.attach_segments(se.compute_strategy_returns(sent, op, cp, tdays, tdix), mp)
    strat = strat[strat["ret_pct"].notna()].copy()
    strat.to_csv(CACHE, index=False, encoding="utf-8-sig")

    full = se.build_daily_portfolio(strat, 2)
    mf = se.calc_performance(full, "full")
    mapped = se.build_daily_portfolio(strat[strat["sector"].notna()], 2)
    mm = se.calc_performance(mapped, "mapped")

    committed = None
    if COMMITTED.exists():
        c = pd.read_csv(COMMITTED)
        committed = (c["cum_value"].iloc[-1] - 1) * 100

    print("================ RECONCILE ================")
    print(f"전체 유니버스(내 데이터)  : {mf['total_return']:+.2f}%  "
          f"Sharpe {mf['sharpe']}  거래일 {mf['n_days']}")
    print(f"매핑 종목만               : {mm['total_return']:+.2f}%  "
          f"Sharpe {mm['sharpe']}  거래일 {mm['n_days']}")
    if committed is not None:
        print(f"커밋된 raw_daily.csv      : {committed:+.2f}%  (원 스냅샷)")
        print(f"전체 vs 커밋 차이          : {mf['total_return']-committed:+.2f}%p")
    print(f"per-trade 총 {len(strat):,}  매핑(sector) {strat['sector'].notna().mean()*100:.1f}%")
    print("===========================================")


if __name__ == "__main__":
    main()
