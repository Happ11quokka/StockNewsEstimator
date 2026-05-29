"""
포트폴리오 구성 — 필터 없음 (만장일치만)
──────────────────────────────────────────
입력: merged_sentiment.xlsx, krx_all_markets_2021_2025.csv
출력: ls_consensus_no_filter_slots.csv
      ls_consensus_no_filter_daily.csv
"""

import bisect
import pandas as pd
import numpy as np
from scipy import stats
from pathlib import Path

# ── 경로 설정 ──────────────────────────────────────────
BASE       = Path(__file__).resolve().parents[1]
SENT_XLSX  = str(BASE / 'output' / 'merged_sentiment_kst.xlsx')   # KST 정정 입력
KRX_CSV    = str(BASE / 'output' / 'krx_all_markets_2021_2025.csv')

SLOT_CSV   = str(BASE / 'output' / 'final_return' / 'no_filter_slot.csv')
DAILY_CSV  = str(BASE / 'output' / 'final_return' / 'no_filter_daily.csv')

# ── 파라미터 ───────────────────────────────────────────
MIN_POSITIONS  = 2
MIN_NEWS_COUNT = 2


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
    krx.loc[krx['open'] == 0, 'open'] = krx.loc[krx['open'] == 0, 'close']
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
    return consensus[['news_date', 'isin', 'market_time', 'final_sentiment']].copy()


# ════════════════════════════════════════════════════════
# 주가 테이블 & 거래일 유틸
# ════════════════════════════════════════════════════════
def build_price_tables(krx):
    open_pv  = krx.pivot(index='date', columns='isin', values='open')
    close_pv = krx.pivot(index='date', columns='isin', values='close')
    tdays    = sorted(krx['date'].unique())
    tdix     = {d: i for i, d in enumerate(tdays)}
    return open_pv, close_pv, tdays, tdix


def next_trade_day(date, tdix, tdays, n=1):
    idx    = tdix.get(date)
    target = (bisect.bisect_right(tdays, date) + (n - 1)) if idx is None else (idx + n)
    return None if target >= len(tdays) else tdays[target]


def get_price(pv, date, isin):
    if date is None or isin not in pv.columns:
        return np.nan
    try:
        return pv.at[date, isin]
    except KeyError:
        return np.nan


def calc_return(entry_px, exit_px):
    if pd.isna(entry_px) or pd.isna(exit_px) or entry_px == 0:
        return np.nan
    return (exit_px - entry_px) / entry_px * 100


# ════════════════════════════════════════════════════════
# 전략 수익률 계산
# ════════════════════════════════════════════════════════
def compute_strategy_returns(signals, open_pv, close_pv, tdays, tdix):
    records = []
    for _, row in signals.iterrows():
        isin = row['isin']
        nd   = row['news_date']
        mt   = row['market_time']
        s    = row['final_sentiment']
        nd2  = next_trade_day(nd, tdix, tdays, n=1)

        if mt == 'PRE':
            td, sl = nd,  'OC'
            ep = get_price(open_pv,  td,  isin)
            xp = get_price(close_pv, td,  isin)
        elif mt == 'IN':
            td, sl = nd2, 'CC'
            ep = get_price(close_pv, nd,  isin)
            xp = get_price(close_pv, td,  isin)
        else:
            td, sl = nd2, 'OC'
            ep = get_price(open_pv,  td,  isin)
            xp = get_price(close_pv, td,  isin)

        if td is None:
            continue

        records.append({
            'trade_date' : td,
            'slot'       : sl,
            'isin'       : isin,
            'market_time': mt,
            'sentiment'  : s,
            'ret_pct'    : calc_return(ep, xp),
        })

    return pd.DataFrame(records)


# ════════════════════════════════════════════════════════
# 포트폴리오 구성
# ════════════════════════════════════════════════════════
def build_slot_summary(strat_ret, min_pos=MIN_POSITIONS):
    valid = strat_ret[strat_ret['ret_pct'].notna()].copy()
    rows  = []
    for (td, slot), grp in valid.groupby(['trade_date', 'slot']):
        lg = grp[grp['sentiment'] ==  1]['ret_pct']
        sh = grp[grp['sentiment'] == -1]['ret_pct']
        if len(lg) < min_pos or len(sh) < min_pos:
            continue
        rows.append({
            'trade_date'   : td,
            'slot'         : slot,
            'n_long'       : len(lg),
            'n_short'      : len(sh),
            'long_avg_ret' : round(lg.mean(), 6),
            'short_avg_ret': round(sh.mean(), 6),
            'ls_ret'       : round((lg.mean() - sh.mean()) / 2, 6),
        })
    if not rows:
        return pd.DataFrame(columns=['trade_date','slot','n_long','n_short',
                                     'long_avg_ret','short_avg_ret','ls_ret'])
    df = pd.DataFrame(rows).sort_values(['trade_date','slot']).reset_index(drop=True)
    df['trade_date'] = pd.to_datetime(df['trade_date'])
    return df


def build_daily_portfolio(strat_ret, min_pos=MIN_POSITIONS):
    valid = strat_ret[strat_ret['ret_pct'].notna()].copy()
    rows  = []
    for td, grp in valid.groupby('trade_date'):
        lg = grp[grp['sentiment'] ==  1]['ret_pct']
        sh = grp[grp['sentiment'] == -1]['ret_pct']
        if len(lg) < min_pos or len(sh) < min_pos:
            continue
        long_ret  =  lg.mean() * 0.5
        short_ret = -sh.mean() * 0.5
        rows.append({
            'trade_date'  : td,
            'n_long'      : len(lg),
            'n_short'     : len(sh),
            'long_ret'    : round(long_ret,  6),
            'short_ret'   : round(short_ret, 6),
            'ls_ret_daily': round(long_ret + short_ret, 6),
        })
    if not rows:
        return pd.DataFrame()
    d = pd.DataFrame(rows).sort_values('trade_date').reset_index(drop=True)
    d['trade_date'] = pd.to_datetime(d['trade_date'])
    d['cum_value']  = (1 + d['ls_ret_daily'] / 100).cumprod()
    return d


# ════════════════════════════════════════════════════════
# 성과 지표
# ════════════════════════════════════════════════════════
def calc_performance(daily, label=''):
    r     = daily['ls_ret_daily']
    ann_r = r.mean() * 252
    ann_v = r.std()  * np.sqrt(252)
    sr    = ann_r / ann_v if ann_v > 0 else np.nan
    neg   = r[r < 0]
    sor   = ann_r / (neg.std() * np.sqrt(252)) if len(neg) > 1 else np.nan
    cum   = daily['cum_value']
    mdd   = ((cum / cum.cummax()) - 1).min() * 100
    tot   = (cum.iloc[-1] - 1) * 100
    wr    = (r > 0).mean() * 100
    t, p  = stats.ttest_1samp(r.dropna(), 0)

    print(f"\n{'─'*55}")
    print(f"  [{label}]  {len(r)}일  "
          f"({daily['trade_date'].min().date()} ~ "
          f"{daily['trade_date'].max().date()})")
    print(f"{'─'*55}")
    print(f"  누적 수익률   : {tot:+.2f}%")
    print(f"  연율화 수익률 : {ann_r:+.2f}%")
    print(f"  연율화 변동성 : {ann_v:.2f}%")
    print(f"  샤프 비율     : {sr:.3f}")
    print(f"  소티노 비율   : {sor:.3f}")
    print(f"  MDD           : {mdd:.2f}%")
    print(f"  승률          : {wr:.1f}%")
    print(f"  t-stat / p    : {t:.3f}  /  {p:.2e}")

    # 연도별
    daily2 = daily.copy()
    daily2['year'] = daily2['trade_date'].dt.year
    print(f"\n  연도별 성과")
    print(f"  {'연도':>4}  {'거래일':>5}  {'연간':>8}  {'연율화':>8}  "
          f"{'변동성':>7}  {'샤프':>6}  {'MDD':>7}  {'승률':>6}")
    for yr, g in daily2.groupby('year'):
        rv  = g['ls_ret_daily']
        yc  = (1 + rv / 100).prod() - 1
        ya  = rv.mean() * 252
        yv  = rv.std()  * np.sqrt(252)
        ysr = ya / yv if yv > 0 else 0
        yw  = (rv > 0).mean() * 100
        yc2 = (1 + rv / 100).cumprod()
        ym  = ((yc2 / yc2.cummax()) - 1).min() * 100
        print(f"  {yr:>4}  {len(rv):>5}일  {yc*100:>+7.2f}%  {ya:>+7.2f}%  "
              f"{yv:>6.2f}%  {ysr:>6.3f}  {ym:>6.2f}%  {yw:>5.1f}%")


def slot_performance(slot_df, label=''):
    print(f"\n  슬롯별 성과 [{label}]")
    print(f"  {'슬롯':>4}  {'건수':>5}  {'누적':>9}  {'연수익':>8}  "
          f"{'변동성':>7}  {'샤프':>6}  {'MDD':>7}  {'승률':>6}  {'p':>9}")
    for slot in ['OC', 'CC']:
        s = slot_df[slot_df['slot'] == slot].copy()
        if len(s) < 20:
            print(f"  {slot:>4}  데이터 부족")
            continue
        s['cum'] = (1 + s['ls_ret'] / 100).cumprod()
        r   = s['ls_ret']
        ann = r.mean() * 252
        vol = r.std()  * np.sqrt(252)
        sr  = ann / vol if vol > 0 else 0
        tot = (s['cum'].iloc[-1] - 1) * 100
        mdd = ((s['cum'] / s['cum'].cummax()) - 1).min() * 100
        wr  = (r > 0).mean() * 100
        t, p = stats.ttest_1samp(r, 0)
        print(f"  {slot:>4}  {len(s):>5}건  {tot:>+8.1f}%  {ann:>+7.2f}%  "
              f"{vol:>6.2f}%  {sr:>6.3f}  {mdd:>6.2f}%  {wr:>5.1f}%  {p:.2e}")


# ════════════════════════════════════════════════════════
# 메인
# ════════════════════════════════════════════════════════
def main():
    print("▶ 1. 데이터 로드 중...")
    sent = load_sentiment(SENT_XLSX)
    krx  = load_krx(KRX_CSV)
    print(f"   감성: {len(sent):,}건  |  KRX: {len(krx):,}행")

    print("▶ 2. 주가 테이블 구성 중...")
    open_pv, close_pv, tdays, tdix = build_price_tables(krx)

    print(f"▶ 3. 만장일치 필터 적용 중... (≥{MIN_NEWS_COUNT}건 & 전부 같은 방향)")
    signals = apply_consensus_filter(sent, MIN_NEWS_COUNT)
    print(f"   원본 {len(sent):,}건  →  통과 {len(signals):,}건 ({len(signals)/len(sent)*100:.1f}%)")
    dl = signals[signals['final_sentiment']==1].groupby('news_date')['isin'].count()
    ds = signals[signals['final_sentiment']==-1].groupby('news_date')['isin'].count()
    print(f"   날짜별 평균 — long: {dl.mean():.1f}종목  short: {ds.mean():.1f}종목")

    print("▶ 4. 포트폴리오 구성 중...")
    strat   = compute_strategy_returns(signals, open_pv, close_pv, tdays, tdix)
    slots   = build_slot_summary(strat, MIN_POSITIONS)
    daily   = build_daily_portfolio(strat, MIN_POSITIONS)
    print(f"   슬롯요약 {len(slots)}개  →  거래일 {len(daily)}일")

    print("\n▶ 5. 성과 분석")
    calc_performance(daily, '만장일치 (필터없음)')
    slot_performance(slots, '만장일치 (필터없음)')

    print("\n▶ 6. 저장 중...")
    for path, df in [(SLOT_CSV, slots), (DAILY_CSV, daily)]:
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(out, index=False, encoding='utf-8-sig')
        print(f"   {out.name}  ({len(df):,}행)")

    print("\n완료.")


if __name__ == '__main__':
    main()
