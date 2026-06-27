# 세그먼트(섹터·규모·스타일) 분석 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 정정(룩어헤드-세이프) 엔진 위에서 baseline 분류(섹터·규모·스타일)별 롱숏 성과를 재계산하고 CSV·그림·보고서 초안을 산출한다.

**Architecture:** baseline `news_with_{sector,style}.csv`에서 `isin→(sector,size,style)` 정적 매핑을 1회 추출해 커밋(`build_segment_map.py`). 정정 엔진(0_portfolio_raw.py의 함수들)을 `segment_engine.py`로 옮기고 per-trade 레코드에 세그먼트 라벨을 join. 드라이버 `segment_analysis.py`가 차원별 **멤버십 마스크로 행 부분집합을 필터→ungrouped build_daily_portfolio**를 돌려 disjoint(섹터·규모)와 overlap(스타일)을 동일 코드로 처리한다.

**Tech Stack:** Python 3.10, pandas, numpy, scipy, matplotlib, openpyxl, pykrx(다운로드만), pytest.

**Spec:** `docs/superpowers/specs/2026-06-27-segment-breakdown-design.md`

**전제(이미 착수):** `codes/download_signal_ohlcv.py`로 신호 945종목 OHLCV를 백그라운드 다운로드 중 → `output/krx_all_markets_2021_2025.csv`. (market_cap 엔드포인트 차단 환경이라 OHLCV만; 규모는 baseline 라벨 사용으로 market_cap 불필요.) 이후 `python codes/recompute_kst.py`로 `merged_sentiment_kst.xlsx` 생성 필요.

---

## File Structure

| 파일 | 책임 |
|---|---|
| `codes/download_signal_ohlcv.py` | (작성됨) 신호 종목 OHLCV 다운로드 |
| `codes/build_segment_map.py` | baseline 분류 → `isin→sector/size/size3/style` 매핑 추출, 커버리지 출력 |
| `codes/segment_engine.py` | 정정 엔진 함수 + 세그먼트 라벨 join + `calc_performance`(dict 반환) |
| `codes/segment_analysis.py` | 차원 정의·드라이버: 세그먼트별 CSV·그림, reconcile |
| `codes/tests/test_build_segment_map.py` | normalize/mode/size 2단계화 단위테스트 |
| `codes/tests/test_segment_engine.py` | 멤버십·build_daily_portfolio·calc_performance·partition reconcile |
| `output/company_segment_map.csv` | (산출, 커밋) 매핑 |
| `output/segment/{sector,size,style}_{daily,summary}.csv` | (산출) |
| `output/figures/04~07*.png` | (산출, 커밋) |
| `REPORT_세그먼트_분석.md` | (산출, 커밋) 보고서 초안 |

---

## Task 1: build_segment_map.py (매핑 추출)

**Files:**
- Create: `followup_2025_lookahead_audit/codes/build_segment_map.py`
- Create: `followup_2025_lookahead_audit/codes/tests/test_build_segment_map.py`

순수 로직(정규화·최빈값·2단계화)을 먼저 TDD하고, I/O는 그 위에 조립한다.

- [ ] **Step 1: 실패 테스트 작성** — `tests/test_build_segment_map.py`

```python
import pandas as pd
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location(
    "bsm", pathlib.Path(__file__).resolve().parents[1] / "build_segment_map.py")
bsm = importlib.util.module_from_spec(spec); spec.loader.exec_module(bsm)

def test_normalize_text():
    assert bsm.normalize_text("㈜현대차 ") == "현대차"
    assert bsm.normalize_text("(주)NHN") == "NHN"

def test_size_to_2level():
    assert bsm.size_to_2level("대형주") == "대형주"
    assert bsm.size_to_2level("중형주") == "중소형"
    assert bsm.size_to_2level("소형주") == "중소형"
    assert bsm.size_to_2level("중소형") == "중소형"

def test_mode_label_picks_most_frequent():
    s = pd.Series(["화학","화학","건설"])
    assert bsm.mode_label(s) == "화학"
```

- [ ] **Step 2: 실패 확인** — Run: `cd followup_2025_lookahead_audit/codes && python -m pytest tests/test_build_segment_map.py -q` → FAIL(module/함수 없음)

- [ ] **Step 3: 최소 구현** — `build_segment_map.py` (헬퍼 + main)

```python
"""baseline 분류 → isin 매핑 추출 (커밋용 company_segment_map.csv)."""
from pathlib import Path
import sys, re
import pandas as pd
import openpyxl

BASE = Path(__file__).resolve().parents[1]
# 외부 baseline (레포 밖, §4.2)
EXT  = Path("/Users/imdonghyeon/Desktop/hanyang univ./Quantlab/final_수정")
SECTOR_CSV = EXT / "news_with_sector.csv"   # 기업명, Sector, 규모구분(대형/중형/소형)
STYLE_CSV  = EXT / "news_with_style.csv"    # 기업명, 스타일, 규모구분(대형/중소형)
SENT = BASE / "output" / "merged_sentiment.xlsx"
OUT  = BASE / "output" / "company_segment_map.csv"

def normalize_text(t):
    if t is None or (isinstance(t, float)):
        return ""
    t = str(t).strip()
    t = re.sub(r"\(주\)|㈜", "", t)
    t = re.sub(r"\s+", "", t)
    return t

def size_to_2level(v):
    return "대형주" if str(v).strip() == "대형주" else "중소형"

def mode_label(s):
    s = s.dropna()
    return s.mode().iloc[0] if len(s) else None

def _name_to_labels(df, name_col, label_cols):
    df = df.copy()
    df["_k"] = df[name_col].map(normalize_text)
    df = df[df["_k"] != ""]
    out = {}
    for k, g in df.groupby("_k"):
        out[k] = {c: mode_label(g[c]) for c in label_cols}
    return out

def distinct_isin_name(path):
    wb = openpyxl.load_workbook(path, read_only=True); ws = wb.active
    hdr = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    ii, ic = hdr.index("matched_isin"), hdr.index("matched_company")
    seen = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        v = row[ii]
        if v is None: continue
        s = str(v).strip()
        if not s or "," in s: continue
        code = s.zfill(6)
        if code not in seen:
            seen[code] = row[ic]
    wb.close()
    return seen  # isin -> name

def main():
    for p in (SECTOR_CSV, STYLE_CSV):
        if not p.exists():
            sys.exit(f"ERROR: 외부 baseline 파일 없음: {p}")
    sec = pd.read_csv(SECTOR_CSV)
    sty = pd.read_csv(STYLE_CSV)
    sec_map = _name_to_labels(sec, "기업명", ["Sector", "규모구분"])
    sty_map = _name_to_labels(sty, "기업명", ["스타일"])
    isin_name = distinct_isin_name(SENT)

    rows = []
    for code, name in isin_name.items():
        k = normalize_text(name)
        sm = sec_map.get(k, {})
        size3 = sm.get("규모구분")
        rows.append({
            "isin": code, "name": name,
            "sector": sm.get("Sector"),
            "size": size_to_2level(size3) if size3 is not None else None,
            "size3": size3,
            "style": sty_map.get(k, {}).get("스타일"),
        })
    out = pd.DataFrame(rows).sort_values("isin")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False, encoding="utf-8-sig")

    n = len(out)
    print(f"종목 {n}  sector매핑 {out['sector'].notna().sum()}  "
          f"size {out['size'].notna().sum()}  style {out['style'].notna().sum()}")
    print(f"저장: {OUT}")

if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 통과 확인** — Run: `python -m pytest tests/test_build_segment_map.py -q` → PASS
- [ ] **Step 5: 커밋** — `git add codes/build_segment_map.py codes/tests/test_build_segment_map.py && git commit -m "feat(segment): baseline 분류 매핑 추출기 + 테스트"`

> 실제 매핑 CSV 생성·커밋은 Task 6(통합 실행)에서. merged_sentiment.xlsx가 있어 네트워크 없이 실행 가능.

---

## Task 2: segment_engine.py (정정 엔진 + 세그먼트)

**Files:**
- Create: `followup_2025_lookahead_audit/codes/segment_engine.py`
- Create: `followup_2025_lookahead_audit/codes/tests/test_segment_engine.py`

엔진 함수는 `0_portfolio_raw.py`에서 **그대로 복사**: `next_trade_day`(L77-80), `get_price`(L83-89), `calc_return`(L92-95), `build_price_tables`(L69-74), `compute_strategy_returns`(L101-135), `build_daily_portfolio`(L166-189). `load_krx`는 **market_cap 제거**판으로, `calc_performance`는 **dict 반환**판으로 새로 작성.

- [ ] **Step 1: 실패 테스트 작성** — `tests/test_segment_engine.py`

```python
import numpy as np, pandas as pd
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location(
    "se", pathlib.Path(__file__).resolve().parents[1] / "segment_engine.py")
se = importlib.util.module_from_spec(spec); spec.loader.exec_module(se)

def _strat():
    # 2거래일 × 종목들; sentiment ±1; ret_pct 임의
    return pd.DataFrame({
        "trade_date": pd.to_datetime(["2024-01-02"]*4 + ["2024-01-03"]*4),
        "isin": ["A","B","C","D","A","B","C","D"],
        "sentiment": [1,1,-1,-1, 1,1,-1,-1],
        "ret_pct": [2.0,1.0,-1.0,-2.0, 1.0,3.0,2.0,-1.0],
        "sector": ["화학","화학","건설","건설"]*2,
    })

def test_build_daily_portfolio_basic():
    d = se.build_daily_portfolio(_strat(), min_pos=2)
    assert len(d) == 2
    # day1: long mean=1.5, short mean=-1.5 → ls = 1.5*0.5 - (-1.5)*0.5 = 1.5
    assert abs(d.iloc[0]["ls_ret_daily"] - 1.5) < 1e-9
    assert "cum_value" in d.columns

def test_calc_performance_returns_dict():
    d = se.build_daily_portfolio(_strat(), min_pos=2)
    m = se.calc_performance(d)
    for k in ["total_return","sharpe","mdd","win_rate","n_days"]:
        assert k in m
    assert m["n_days"] == 2

def test_min_pos_filters_thin_days():
    s = _strat().copy()
    s = s[~((s.trade_date==s.trade_date.min()) & (s.isin.isin(["B","D"])))]  # day1 long·short 각1개
    d = se.build_daily_portfolio(s, min_pos=2)
    assert (d["trade_date"].dt.day == 2).sum() == 0  # 빈약일 제외

def test_partition_reconcile():
    # 서로소 섹터 행 합집합 == 전체 → 동일 일별 결과
    s = _strat()
    whole = se.build_daily_portfolio(s, min_pos=2).reset_index(drop=True)
    union = se.build_daily_portfolio(
        pd.concat([s[s.sector=="화학"], s[s.sector=="건설"]]), min_pos=2
    ).reset_index(drop=True)
    pd.testing.assert_frame_equal(whole, union)
```

- [ ] **Step 2: 실패 확인** — Run: `python -m pytest tests/test_segment_engine.py -q` → FAIL
- [ ] **Step 3: 구현** — `segment_engine.py`

```python
"""정정 엔진(0_portfolio_raw.py 복사) + 세그먼트 라벨 join + calc_performance(dict)."""
import bisect
import numpy as np
import pandas as pd
from scipy import stats

def load_sentiment(path):
    df = pd.read_excel(path, usecols=["published_date","matched_isin","market_time","gpt_sentiment"])
    df = df.dropna(subset=["published_date","market_time"])
    df["isin"] = df["matched_isin"].astype(str).str.zfill(6)
    df["news_date"] = pd.to_datetime(df["published_date"]).dt.normalize()
    df["final_sentiment"] = df["gpt_sentiment"]
    df = df[df["final_sentiment"] != 0][["news_date","isin","market_time","final_sentiment"]].copy()
    df = (df.groupby(["news_date","isin","market_time"], as_index=False)
            .agg(final_sentiment=("final_sentiment","mean")))
    df["final_sentiment"] = df["final_sentiment"].apply(lambda x: 1 if x>0 else (-1 if x<0 else 0))
    return df[df["final_sentiment"] != 0].copy()

def load_krx(path):
    krx = pd.read_csv(path, usecols=["date","isin","open","close","volume"], dtype={"isin": str})
    krx["isin"] = krx["isin"].str.zfill(6)
    krx["date"] = pd.to_datetime(krx["date"])
    krx = krx.sort_values(["isin","date"]).reset_index(drop=True)
    krx.loc[krx["open"]==0, "open"] = krx.loc[krx["open"]==0, "close"]
    return krx

def build_price_tables(krx):
    open_pv = krx.pivot(index="date", columns="isin", values="open")
    close_pv = krx.pivot(index="date", columns="isin", values="close")
    tdays = sorted(krx["date"].unique()); tdix = {d:i for i,d in enumerate(tdays)}
    return open_pv, close_pv, tdays, tdix

def next_trade_day(date, tdix, tdays, n=1):
    idx = tdix.get(date)
    target = (bisect.bisect_right(tdays, date)+(n-1)) if idx is None else (idx+n)
    return None if target >= len(tdays) else tdays[target]

def get_price(pv, date, isin):
    if date is None or isin not in pv.columns: return np.nan
    try: return pv.at[date, isin]
    except KeyError: return np.nan

def calc_return(ep, xp):
    if pd.isna(ep) or pd.isna(xp) or ep == 0: return np.nan
    return (xp-ep)/ep*100

def compute_strategy_returns(signals, open_pv, close_pv, tdays, tdix):
    recs = []
    for _, row in signals.iterrows():
        isin, nd, mt, s = row["isin"], row["news_date"], row["market_time"], row["final_sentiment"]
        nd2 = next_trade_day(nd, tdix, tdays, 1)
        if mt == "PRE":
            td, sl = nd, "OC"; ep = get_price(open_pv, td, isin); xp = get_price(close_pv, td, isin)
        elif mt == "IN":
            td, sl = nd2, "CC"; ep = get_price(close_pv, nd, isin); xp = get_price(close_pv, td, isin)
        else:
            td, sl = nd2, "OC"; ep = get_price(open_pv, td, isin); xp = get_price(close_pv, td, isin)
        if td is None: continue
        recs.append({"trade_date": td, "slot": sl, "isin": isin,
                     "market_time": mt, "sentiment": s, "ret_pct": calc_return(ep, xp)})
    return pd.DataFrame(recs)

def attach_segments(strat, map_df):
    m = map_df[["isin","sector","size","size3","style"]].copy()
    m["isin"] = m["isin"].astype(str).str.zfill(6)
    return strat.merge(m, on="isin", how="left")

def build_daily_portfolio(strat_ret, min_pos=2):
    valid = strat_ret[strat_ret["ret_pct"].notna()].copy()
    rows = []
    for td, grp in valid.groupby("trade_date"):
        lg = grp[grp["sentiment"]==1]["ret_pct"]; sh = grp[grp["sentiment"]==-1]["ret_pct"]
        if len(lg) < min_pos or len(sh) < min_pos: continue
        lr = lg.mean()*0.5; sr = -sh.mean()*0.5
        rows.append({"trade_date": td, "n_long": len(lg), "n_short": len(sh),
                     "long_ret": round(lr,6), "short_ret": round(sr,6),
                     "ls_ret_daily": round(lr+sr,6)})
    if not rows: return pd.DataFrame(columns=["trade_date","n_long","n_short","long_ret","short_ret","ls_ret_daily","cum_value"])
    d = pd.DataFrame(rows).sort_values("trade_date").reset_index(drop=True)
    d["trade_date"] = pd.to_datetime(d["trade_date"])
    d["cum_value"] = (1 + d["ls_ret_daily"]/100).cumprod()
    return d

def calc_performance(daily, label=""):
    if len(daily) == 0:
        return {"label": label, "n_days": 0, "total_return": np.nan, "ann_return": np.nan,
                "ann_vol": np.nan, "sharpe": np.nan, "sortino": np.nan, "mdd": np.nan,
                "win_rate": np.nan, "t_stat": np.nan, "p": np.nan}
    r = daily["ls_ret_daily"]; ann_r = r.mean()*252; ann_v = r.std()*np.sqrt(252)
    neg = r[r<0]; cum = daily["cum_value"]
    t, p = stats.ttest_1samp(r.dropna(), 0) if r.notna().sum() > 1 else (np.nan, np.nan)
    return {
        "label": label, "n_days": int(len(r)),
        "total_return": round((cum.iloc[-1]-1)*100, 4),
        "ann_return": round(ann_r, 4), "ann_vol": round(ann_v, 4),
        "sharpe": round(ann_r/ann_v, 4) if ann_v>0 else np.nan,
        "sortino": round(ann_r/(neg.std()*np.sqrt(252)), 4) if len(neg)>1 else np.nan,
        "mdd": round(((cum/cum.cummax())-1).min()*100, 4),
        "win_rate": round((r>0).mean()*100, 2),
        "t_stat": round(float(t), 3), "p": float(p),
    }
```

- [ ] **Step 4: 통과 확인** — Run: `python -m pytest tests/test_segment_engine.py -q` → PASS
- [ ] **Step 5: 커밋** — `git add codes/segment_engine.py codes/tests/test_segment_engine.py && git commit -m "feat(segment): 정정 엔진 모듈 + dict 지표 + 테스트"`

---

## Task 3: segment_analysis.py (드라이버) — CSV 산출

**Files:**
- Create: `followup_2025_lookahead_audit/codes/segment_analysis.py`

- [ ] **Step 1: 구현** (차원 정의 + CSV; 그림은 Task 4)

```python
"""세그먼트 드라이버: 차원별 daily/summary CSV + reconcile. (그림은 함수 분리)"""
from pathlib import Path
import pandas as pd
import segment_engine as se

BASE = Path(__file__).resolve().parents[1]
SENT = BASE / "output" / "merged_sentiment_kst.xlsx"
KRX  = BASE / "output" / "krx_all_markets_2021_2025.csv"
MAP  = BASE / "output" / "company_segment_map.csv"
SEG  = BASE / "output" / "segment"; SEG.mkdir(parents=True, exist_ok=True)
MIN_POS = 2; THIN = 20

def dimensions(strat):
    sectors = sorted(strat["sector"].dropna().unique())
    return {
        "sector": [(s, strat["sector"] == s) for s in sectors],
        "size":   [("대형주", strat["size"]=="대형주"), ("중소형", strat["size"]=="중소형")],
        "style":  [("가치주", strat["style"].isin(["가치주","성장주+가치주"])),
                   ("성장주", strat["style"].isin(["성장주","성장주+가치주"]))],
    }

def run_dimension(strat, name, segs):
    daily_rows, summ = [], []
    for seg, mask in segs:
        d = se.build_daily_portfolio(strat[mask], MIN_POS)
        m = se.calc_performance(d, seg); m["segment"] = seg
        m["thin"] = m["n_days"] < THIN
        summ.append(m)
        if len(d):
            dd = d[["trade_date","ls_ret_daily","cum_value"]].copy(); dd["segment"] = seg
            daily_rows.append(dd)
    daily = pd.concat(daily_rows, ignore_index=True) if daily_rows else pd.DataFrame()
    summ = pd.DataFrame(summ).sort_values("total_return", ascending=False)
    daily.to_csv(SEG / f"{name}_daily.csv", index=False, encoding="utf-8-sig")
    summ.to_csv(SEG / f"{name}_summary.csv", index=False, encoding="utf-8-sig")
    return daily, summ

def reconcile(strat):
    mapped = strat[strat["sector"].notna()]
    pooled = se.build_daily_portfolio(mapped, MIN_POS)
    m = se.calc_performance(pooled, "mapped-pooled")
    print(f"[reconcile] mapped-only 누적: {m['total_return']:+.2f}%  (기준선 +12.78% 부근, "
          f"격차=미매핑제외+KRX스냅샷)")
    return m

def main():
    sent = se.load_sentiment(SENT); krx = se.load_krx(KRX)
    mp = pd.read_csv(MAP, dtype={"isin": str})
    op, cp, tdays, tdix = se.build_price_tables(krx)
    strat = se.attach_segments(se.compute_strategy_returns(sent, op, cp, tdays, tdix), mp)
    strat = strat[strat["ret_pct"].notna()].copy()
    cov = strat["sector"].notna().mean()*100
    print(f"per-trade {len(strat):,}건  sector 라벨 커버리지 {cov:.1f}%")
    results = {n: run_dimension(strat, n, segs) for n, segs in dimensions(strat).items()}
    reconcile(strat)
    return results

if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 커밋** — `git add codes/segment_analysis.py && git commit -m "feat(segment): 차원 드라이버(CSV·reconcile)"`

> 실행은 Task 6(데이터 준비 후).

---

## Task 4: 그림 (segment_analysis.py에 시각화 추가)

**Files:** Modify: `codes/segment_analysis.py`

- [ ] **Step 1: 시각화 함수 추가** — `main()` 끝에서 호출

```python
import matplotlib; matplotlib.use("Agg")
import matplotlib.pyplot as plt
FIG = BASE / "output" / "figures"; FIG.mkdir(parents=True, exist_ok=True)
plt.rcParams["font.family"] = ["AppleGothic","NanumGothic","Malgun Gothic","sans-serif"]
plt.rcParams["axes.unicode_minus"] = False
FIGNUM = {"sector":"04","size":"05","style":"06"}

def plot_cumulative(name, daily):
    if daily.empty: return
    fig, ax = plt.subplots(figsize=(11,6))
    for seg, g in daily.groupby("segment"):
        g = g.sort_values("trade_date")
        ax.plot(g["trade_date"], g["cum_value"], label=seg, lw=1.2)
    ax.axhline(1, color="k", lw=.6); ax.set_title(f"{name} 누적자산배수 (정정 엔진)")
    ax.set_ylabel("누적 배수"); ax.legend(fontsize=7, ncol=2); ax.grid(alpha=.3)
    fig.tight_layout(); fig.savefig(FIG / f"{FIGNUM[name]}_{name}_cumulative.png", dpi=120); plt.close(fig)

def plot_final_bar(results):
    rows = []
    for name,(_,summ) in results.items():
        for _,r in summ.iterrows():
            rows.append((f"[{name}] {r['segment']}", r["total_return"]))
    rows.sort(key=lambda x: x[1])
    fig, ax = plt.subplots(figsize=(10, max(6, len(rows)*0.28)))
    ax.barh([r[0] for r in rows], [r[1] for r in rows],
            color=["#c0392b" if v<0 else "#2e6da4" for _,v in rows])
    ax.axvline(0, color="k", lw=.8); ax.set_title("세그먼트별 누적수익률 (정정 엔진)")
    ax.set_xlabel("누적수익률 %"); fig.tight_layout()
    fig.savefig(FIG / "07_segment_final_returns.png", dpi=120); plt.close(fig)
```
`main()`에서 `results` 생성 후: `for n,(daily,_) in results.items(): plot_cumulative(n, daily)` 그리고 `plot_final_bar(results)`.

- [ ] **Step 2: 커밋** — `git add codes/segment_analysis.py && git commit -m "feat(segment): 누적곡선·최종수익률 그림"`

---

## Task 5: 보고서 초안 + README

**Files:** Create `REPORT_세그먼트_분석.md`; Modify `README.md`(요약+링크).

- [ ] **Step 1:** Task 6 실행 결과(summary CSV 수치)를 표로 정리한 `REPORT_세그먼트_분석.md` 작성: 배경/방법(정정 엔진+baseline 분류)/섹터·규모·스타일 표/reconcile/한계(§8). 빈약(thin) 세그먼트 ⚠️ 표기.
- [ ] **Step 2:** README에 "세그먼트 분석" 한 줄 요약 + 링크 추가.
- [ ] **Step 3: 커밋** — `git add followup_2025_lookahead_audit/REPORT_세그먼트_분석.md README.md && git commit -m "docs(segment): 세그먼트 분석 보고서 초안 + README"`

---

## Task 6: 통합 실행 & 검증 (데이터 준비 후)

**선행:** KRX 다운로드 완료(`output/krx_all_markets_2021_2025.csv`).

- [ ] **Step 1:** `python codes/recompute_kst.py` → `merged_sentiment_kst.xlsx` 생성. 검증: market_time 분포 PRE≈8/IN≈30/AFTER≈48/DAY-OFF≈14%.
- [ ] **Step 2:** `python codes/build_segment_map.py` → `output/company_segment_map.csv`. 커버리지 출력 확인(목표 sector ≥ ~80% 신호행). 라벨 스팟체크: 삼성전자(005930)→전기·전자/대형주, 현대차(005380)→운송장비·부품/대형주.
- [ ] **Step 3:** `python codes/segment_analysis.py` → segment/*.csv, figures/04~07. reconcile 출력이 +12.78% 부근인지 확인(격차=미매핑+스냅샷).
- [ ] **Step 4:** 전체 테스트 `python -m pytest codes/tests -q` PASS.
- [ ] **Step 5:** Task 5 보고서를 실제 수치로 작성.
- [ ] **Step 6: 커밋** — `git add followup_2025_lookahead_audit/output/company_segment_map.csv output/segment output/figures/0[4-7]*.png REPORT_세그먼트_분석.md` (daily CSV는 `final_return/*.csv` 관례대로 커밋) `&& git commit -m "feat(segment): 정정 엔진 기준 섹터/규모/스타일 결과 산출"`

---

## 검증 기준 (Definition of Done)
- 단위 테스트 전부 PASS(멤버십·dict 지표·partition reconcile).
- `company_segment_map.csv` 생성·커버리지 보고. 스타일은 가치/성장 **2개 겹침 그룹**으로 산출(3개 disjoint 아님).
- 섹터·규모·스타일 summary/daily CSV + 04~07 그림 생성.
- reconcile: 매핑-only 누적이 +12.78% 부근, 격차 요인 2종 보고.
- 보고서 초안에 한계(KOSPI 한정·정적 라벨·thin·gross) 명시.
