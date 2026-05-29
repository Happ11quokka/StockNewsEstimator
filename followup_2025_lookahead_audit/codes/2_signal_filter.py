"""
신호 필터링 전용 스크립트
──────────────────────────
만장일치 통과 신호에 CAR+VOL 필터를 적용하여 저장.

입력: merged_sentiment.xlsx, krx_all_markets_2021_2025.csv
출력: signals_consensus_filter.csv
      컬럼: news_date, isin, market_time, final_sentiment, count,
             car_pct, vol_ratio, car_filtered, vol_filtered, excluded
"""

import pandas as pd
import numpy as np
from pathlib import Path

# ── 경로 설정 ──────────────────────────────────────────
BASE       = Path(__file__).resolve().parents[1]
SENT_XLSX  = str(BASE / 'output' / 'merged_sentiment_kst.xlsx')   # KST 정정 입력
KRX_CSV    = str(BASE / 'output' / 'krx_all_markets_2021_2025.csv')

OUTPUT_CSV = str(BASE / 'output' / 'final_return' / 'filtered.csv')

# ── 파라미터 ───────────────────────────────────────────
MIN_NEWS_COUNT  = 2

CAR_WINDOW      = 10
CAR_THRESHOLD   = 0.10
VOL_SIGNAL_DAYS = 5
VOL_BASE_START  = 20
VOL_BASE_END    = 6
VOL_THRESHOLD   = 1.5
FILTER_MODE     = 'and'   # 'and': 둘 다 충족 시 제외 / 'or': 하나라도


# ════════════════════════════════════════════════════════
# 데이터 로드
# ════════════════════════════════════════════════════════
def load_sentiment(path):
    df = pd.read_excel(
        path,
        usecols=['published_date', 'matched_isin', 'market_time', 'gpt_sentiment']
    )
    df = df.dropna(subset=['published_date', 'market_time'])
    df['isin']      = df['matched_isin'].astype(str).str.zfill(6)
    df['news_date'] = pd.to_datetime(df['published_date']).dt.normalize()
    df = df.rename(columns={'gpt_sentiment': 'sentiment'})
    df = df[df['sentiment'] != 0][['news_date', 'isin', 'market_time', 'sentiment']].copy()
    return df


def load_krx(path):
    krx = pd.read_csv(
        path,
        usecols=['date', 'isin', 'open', 'close', 'volume', 'market_cap'],
        dtype={'isin': str}
    )
    krx['isin'] = krx['isin'].str.zfill(6)
    krx['date'] = pd.to_datetime(krx['date'])
    krx = krx.sort_values(['isin', 'date']).reset_index(drop=True)
    return krx


# ════════════════════════════════════════════════════════
# 만장일치 필터
# ════════════════════════════════════════════════════════
def apply_consensus_filter(sent, min_count=MIN_NEWS_COUNT):
    agg = (
        sent.groupby(['news_date', 'isin', 'market_time'], as_index=False)
            .agg(count=('sentiment', 'count'), mean_sent=('sentiment', 'mean'))
    )
    consensus = agg[
        (agg['count'] >= min_count) &
        (agg['mean_sent'].abs() == 1)
    ].copy()
    consensus['final_sentiment'] = consensus['mean_sent'].astype(int)
    return consensus[['news_date', 'isin', 'market_time', 'final_sentiment', 'count']].copy()


# ════════════════════════════════════════════════════════
# CAR + VOL 필터
# ════════════════════════════════════════════════════════
def build_filter_flags(signals, krx):
    krx_s = krx.sort_values(['isin', 'date'])
    krx_s['ret'] = krx_s.groupby('isin')['close'].pct_change(fill_method=None)

    def weighted_avg(g):
        v = g[g['ret'].notna()]
        return np.average(v['ret'], weights=v['market_cap']) if len(v) > 0 else np.nan

    bench       = krx_s.groupby('date').apply(weighted_avg, include_groups=False).rename('bench_ret')
    price_close = krx.pivot(index='date', columns='isin', values='close')
    volume_pv   = krx.pivot(index='date', columns='isin', values='volume')
    stock_ret   = price_close.pct_change(fill_method=None)

    def compute_car(isin, news_date):
        if isin not in stock_ret.columns:
            return np.nan
        sr  = stock_ret[isin]
        pre = sr.index[sr.index < news_date]
        if len(pre) < CAR_WINDOW:
            return np.nan
        pre = pre[-CAR_WINDOW:]
        return (sr.loc[pre] - bench.reindex(pre).fillna(0)).sum()

    def compute_vol_ratio(isin, news_date):
        if isin not in volume_pv.columns:
            return np.nan
        vol = volume_pv[isin]
        pre = vol.index[vol.index < news_date]
        if len(pre) < VOL_BASE_START:
            return np.nan
        sig_mean  = vol.loc[pre[-VOL_SIGNAL_DAYS:]].mean()
        base_mean = vol.loc[pre[-VOL_BASE_START:-VOL_BASE_END + 1]].mean()
        return np.nan if (base_mean == 0 or pd.isna(base_mean)) else sig_mean / base_mean

    results = []
    for _, row in signals.iterrows():
        isin      = row['isin']
        date      = row['news_date']
        sentiment = row['final_sentiment']
        car       = compute_car(isin, date)
        vol_ratio = compute_vol_ratio(isin, date)

        car_flag = (
            (not pd.isna(car)) and
            ((sentiment > 0 and car >  CAR_THRESHOLD) or
             (sentiment < 0 and car < -CAR_THRESHOLD))
        )
        vol_flag = (not pd.isna(vol_ratio)) and (vol_ratio > VOL_THRESHOLD)
        excluded = (car_flag or vol_flag) if FILTER_MODE == 'or' else (car_flag and vol_flag)

        results.append({
            'news_date'      : date,
            'isin'           : isin,
            'market_time'    : row['market_time'],
            'final_sentiment': sentiment,
            'count'          : row.get('count', None),
            'car_pct'        : round(car * 100, 4) if not pd.isna(car) else None,
            'vol_ratio'      : round(vol_ratio, 4) if not pd.isna(vol_ratio) else None,
            'car_filtered'   : car_flag,
            'vol_filtered'   : vol_flag,
            'excluded'       : excluded,
        })

    return pd.DataFrame(results)


# ════════════════════════════════════════════════════════
# 메인
# ════════════════════════════════════════════════════════
def main():
    print("▶ 1. 데이터 로드 중...")
    sent = load_sentiment(SENT_XLSX)
    krx  = load_krx(KRX_CSV)
    print(f"   감성: {len(sent):,}건  |  KRX: {len(krx):,}행")

    print(f"\n▶ 2. 만장일치 필터 적용 중... (≥{MIN_NEWS_COUNT}건 & 전부 같은 방향)")
    signals = apply_consensus_filter(sent, MIN_NEWS_COUNT)
    print(f"   원본 {len(sent):,}건  →  통과 {len(signals):,}건 ({len(signals)/len(sent)*100:.1f}%)")

    print(f"\n▶ 3. CAR+VOL 필터 계산 중... "
          f"(CAR≥{CAR_THRESHOLD*100:.0f}% AND VOL≥{VOL_THRESHOLD}배)")
    filter_df = build_filter_flags(signals, krx)

    n_excl = filter_df['excluded'].sum()
    n_pass = (~filter_df['excluded']).sum()
    print(f"   전체 {len(filter_df):,}건  →  제외 {n_excl:,}건 ({n_excl/len(filter_df)*100:.1f}%)")
    print(f"   통과 {n_pass:,}건 ({n_pass/len(filter_df)*100:.1f}%)")

    print("\n▶ 4. 저장 중...")
    out = Path(OUTPUT_CSV)
    out.parent.mkdir(parents=True, exist_ok=True)
    filter_df.to_csv(out, index=False, encoding='utf-8-sig')
    print(f"   {out.name}  ({len(filter_df):,}행)")
    print(f"   컬럼: {filter_df.columns.tolist()}")
    print(f"\n   excluded=False : {n_pass:,}건  → 포트폴리오에 사용할 신호")
    print(f"   excluded=True  : {n_excl:,}건  → 선반영으로 제외된 신호")

    print("\n완료.")


if __name__ == '__main__':
    main()
