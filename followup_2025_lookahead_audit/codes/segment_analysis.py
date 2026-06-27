"""세그먼트 드라이버: 정정 엔진 위에서 섹터/규모/스타일별 성과 산출.

차원별 멤버십 마스크로 per-trade 행을 부분집합 필터 → ungrouped build_daily_portfolio.
disjoint(섹터·규모)와 overlap(스타일)을 동일 코드로 처리한다.
출력: output/segment/<dim>_{daily,summary}.csv, output/figures/04~07*.png
"""
from pathlib import Path
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import segment_engine as se

BASE = Path(__file__).resolve().parents[1]
SENT = BASE / "output" / "merged_sentiment_kst.xlsx"
KRX = BASE / "output" / "krx_all_markets_2021_2025.csv"
MAP = BASE / "output" / "company_segment_map.csv"
SEG = BASE / "output" / "segment"
FIG = BASE / "output" / "figures"
SEG.mkdir(parents=True, exist_ok=True)
FIG.mkdir(parents=True, exist_ok=True)

MIN_POS = 2
THIN = 20
FIGNUM = {"sector": "04", "size": "05", "style": "06"}

plt.rcParams["font.family"] = ["AppleGothic", "NanumGothic", "Malgun Gothic", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False


def dimensions(strat):
    sectors = sorted(strat["sector"].dropna().unique())
    return {
        "sector": [(s, strat["sector"] == s) for s in sectors],
        "size": [("대형주", strat["size"] == "대형주"),
                 ("중소형", strat["size"] == "중소형")],
        "style": [("가치주", strat["style"].isin(["가치주", "성장주+가치주"])),
                  ("성장주", strat["style"].isin(["성장주", "성장주+가치주"]))],
    }


def run_dimension(strat, name, segs):
    daily_rows, summ = [], []
    for seg, mask in segs:
        d = se.build_daily_portfolio(strat[mask], MIN_POS)
        m = se.calc_performance(d, seg)
        m["segment"] = seg
        m["thin"] = m["n_days"] < THIN
        summ.append(m)
        if len(d):
            dd = d[["trade_date", "ls_ret_daily", "cum_value"]].copy()
            dd["segment"] = seg
            daily_rows.append(dd)
    daily = pd.concat(daily_rows, ignore_index=True) if daily_rows else pd.DataFrame()
    summ = pd.DataFrame(summ).sort_values("total_return", ascending=False)
    cols = ["segment", "n_days", "thin", "total_return", "ann_return", "ann_vol",
            "sharpe", "sortino", "mdd", "win_rate", "t_stat", "p"]
    summ = summ[[c for c in cols if c in summ.columns]]
    daily.to_csv(SEG / f"{name}_daily.csv", index=False, encoding="utf-8-sig")
    summ.to_csv(SEG / f"{name}_summary.csv", index=False, encoding="utf-8-sig")
    print(f"\n[{name}]")
    print(summ.to_string(index=False))
    return daily, summ


def plot_cumulative(name, daily):
    if daily.empty:
        return
    fig, ax = plt.subplots(figsize=(11, 6))
    for seg, g in daily.groupby("segment"):
        g = g.sort_values("trade_date")
        ax.plot(g["trade_date"], g["cum_value"], label=seg, lw=1.2)
    ax.axhline(1, color="k", lw=.6)
    ax.set_title(f"{name} 누적자산배수 (정정 엔진, 룩어헤드-세이프)")
    ax.set_ylabel("누적 배수")
    ax.legend(fontsize=7, ncol=2)
    ax.grid(alpha=.3)
    fig.tight_layout()
    fig.savefig(FIG / f"{FIGNUM[name]}_{name}_cumulative.png", dpi=120)
    plt.close(fig)
    print(f"saved {FIGNUM[name]}_{name}_cumulative.png")


def plot_final_bar(results):
    rows = []
    for name, (_, summ) in results.items():
        for _, r in summ.iterrows():
            if pd.notna(r["total_return"]):
                rows.append((f"[{name}] {r['segment']}", r["total_return"]))
    rows.sort(key=lambda x: x[1])
    fig, ax = plt.subplots(figsize=(10, max(6, len(rows) * 0.28)))
    ax.barh([r[0] for r in rows], [r[1] for r in rows],
            color=["#c0392b" if v < 0 else "#2e6da4" for _, v in rows])
    ax.axvline(0, color="k", lw=.8)
    ax.set_title("세그먼트별 누적수익률 (정정 엔진)")
    ax.set_xlabel("누적수익률 %")
    fig.tight_layout()
    fig.savefig(FIG / "07_segment_final_returns.png", dpi=120)
    plt.close(fig)
    print("saved 07_segment_final_returns.png")


def reconcile(strat):
    mapped = strat[strat["sector"].notna()]
    pooled = se.build_daily_portfolio(mapped, MIN_POS)
    m = se.calc_performance(pooled, "mapped-pooled")
    print(f"\n[reconcile] mapped-only 누적: {m['total_return']:+.2f}%  "
          f"(기준선 +12.78% 부근; 격차=미매핑제외+KRX스냅샷)  거래일 {m['n_days']}")
    return m


def main():
    print("▶ 데이터 로드...")
    sent = se.load_sentiment(SENT)
    krx = se.load_krx(KRX)
    mp = pd.read_csv(MAP, dtype={"isin": str})
    op, cp, tdays, tdix = se.build_price_tables(krx)
    print("▶ per-trade 수익률 계산...")
    strat = se.attach_segments(se.compute_strategy_returns(sent, op, cp, tdays, tdix), mp)
    strat = strat[strat["ret_pct"].notna()].copy()
    cov = strat["sector"].notna().mean() * 100
    print(f"per-trade {len(strat):,}건  sector 라벨 커버리지 {cov:.1f}%")

    results = {n: run_dimension(strat, n, segs) for n, segs in dimensions(strat).items()}
    for n, (daily, _) in results.items():
        plot_cumulative(n, daily)
    plot_final_bar(results)
    reconcile(strat)
    return results


if __name__ == "__main__":
    main()
