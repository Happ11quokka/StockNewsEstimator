"""정정 엔진(0_portfolio_raw.py 복사) + 세그먼트 라벨 join + calc_performance(dict).

룩어헤드-세이프(KST 정정) per-trade 수익률을 계산하고, 세그먼트 라벨을 붙이며,
세그먼트별 성과지표를 dict로 반환한다. market_cap은 쓰지 않는다(규모는 baseline 라벨).
"""
import bisect
import numpy as np
import pandas as pd
from scipy import stats


def load_sentiment(path):
    df = pd.read_excel(
        path, usecols=["published_date", "matched_isin", "market_time", "gpt_sentiment"])
    df = df.dropna(subset=["published_date", "market_time"])
    df["isin"] = df["matched_isin"].astype(str).str.zfill(6)
    df["news_date"] = pd.to_datetime(df["published_date"]).dt.normalize()
    df["final_sentiment"] = df["gpt_sentiment"]
    df = df[df["final_sentiment"] != 0][
        ["news_date", "isin", "market_time", "final_sentiment"]].copy()
    df = (df.groupby(["news_date", "isin", "market_time"], as_index=False)
            .agg(final_sentiment=("final_sentiment", "mean")))
    df["final_sentiment"] = df["final_sentiment"].apply(
        lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    return df[df["final_sentiment"] != 0].copy()


def load_krx(path):
    krx = pd.read_csv(path, usecols=["date", "isin", "open", "close", "volume"],
                      dtype={"isin": str})
    krx["isin"] = krx["isin"].str.zfill(6)
    krx["date"] = pd.to_datetime(krx["date"])
    krx = krx.sort_values(["isin", "date"]).reset_index(drop=True)
    krx.loc[krx["open"] == 0, "open"] = krx.loc[krx["open"] == 0, "close"]
    return krx


def build_price_tables(krx):
    open_pv = krx.pivot(index="date", columns="isin", values="open")
    close_pv = krx.pivot(index="date", columns="isin", values="close")
    tdays = sorted(krx["date"].unique())
    tdix = {d: i for i, d in enumerate(tdays)}
    return open_pv, close_pv, tdays, tdix


def next_trade_day(date, tdix, tdays, n=1):
    idx = tdix.get(date)
    target = (bisect.bisect_right(tdays, date) + (n - 1)) if idx is None else (idx + n)
    return None if target >= len(tdays) else tdays[target]


def get_price(pv, date, isin):
    if date is None or isin not in pv.columns:
        return np.nan
    try:
        return pv.at[date, isin]
    except KeyError:
        return np.nan


def calc_return(ep, xp):
    if pd.isna(ep) or pd.isna(xp) or ep == 0:
        return np.nan
    return (xp - ep) / ep * 100


def compute_strategy_returns(signals, open_pv, close_pv, tdays, tdix):
    recs = []
    for _, row in signals.iterrows():
        isin, nd, mt, s = row["isin"], row["news_date"], row["market_time"], row["final_sentiment"]
        nd2 = next_trade_day(nd, tdix, tdays, 1)
        if mt == "PRE":
            td, sl = nd, "OC"
            ep = get_price(open_pv, td, isin)
            xp = get_price(close_pv, td, isin)
        elif mt == "IN":
            td, sl = nd2, "CC"
            ep = get_price(close_pv, nd, isin)
            xp = get_price(close_pv, td, isin)
        else:
            td, sl = nd2, "OC"
            ep = get_price(open_pv, td, isin)
            xp = get_price(close_pv, td, isin)
        if td is None:
            continue
        recs.append({"trade_date": td, "slot": sl, "isin": isin,
                     "market_time": mt, "sentiment": s, "ret_pct": calc_return(ep, xp)})
    return pd.DataFrame(recs)


def attach_segments(strat, map_df):
    m = map_df[["isin", "sector", "size", "size3", "style"]].copy()
    m["isin"] = m["isin"].astype(str).str.zfill(6)
    return strat.merge(m, on="isin", how="left")


def build_daily_portfolio(strat_ret, min_pos=2):
    valid = strat_ret[strat_ret["ret_pct"].notna()].copy()
    rows = []
    for td, grp in valid.groupby("trade_date"):
        lg = grp[grp["sentiment"] == 1]["ret_pct"]
        sh = grp[grp["sentiment"] == -1]["ret_pct"]
        if len(lg) < min_pos or len(sh) < min_pos:
            continue
        lr = lg.mean() * 0.5
        sr = -sh.mean() * 0.5
        rows.append({"trade_date": td, "n_long": len(lg), "n_short": len(sh),
                     "long_ret": round(lr, 6), "short_ret": round(sr, 6),
                     "ls_ret_daily": round(lr + sr, 6)})
    if not rows:
        return pd.DataFrame(columns=["trade_date", "n_long", "n_short", "long_ret",
                                     "short_ret", "ls_ret_daily", "cum_value"])
    d = pd.DataFrame(rows).sort_values("trade_date").reset_index(drop=True)
    d["trade_date"] = pd.to_datetime(d["trade_date"])
    d["cum_value"] = (1 + d["ls_ret_daily"] / 100).cumprod()
    return d


def calc_performance(daily, label=""):
    if len(daily) == 0:
        return {"label": label, "n_days": 0, "total_return": np.nan, "ann_return": np.nan,
                "ann_vol": np.nan, "sharpe": np.nan, "sortino": np.nan, "mdd": np.nan,
                "win_rate": np.nan, "t_stat": np.nan, "p": np.nan}
    r = daily["ls_ret_daily"]
    ann_r = r.mean() * 252
    ann_v = r.std() * np.sqrt(252)
    neg = r[r < 0]
    cum = daily["cum_value"]
    t, p = stats.ttest_1samp(r.dropna(), 0) if r.notna().sum() > 1 else (np.nan, np.nan)
    return {
        "label": label, "n_days": int(len(r)),
        "total_return": round((cum.iloc[-1] - 1) * 100, 4),
        "ann_return": round(ann_r, 4), "ann_vol": round(ann_v, 4),
        "sharpe": round(ann_r / ann_v, 4) if ann_v > 0 else np.nan,
        "sortino": round(ann_r / (neg.std() * np.sqrt(252)), 4) if len(neg) > 1 else np.nan,
        "mdd": round(((cum / cum.cummax()) - 1).min() * 100, 4),
        "win_rate": round((r > 0).mean() * 100, 2),
        "t_stat": round(float(t), 3), "p": float(p),
    }
