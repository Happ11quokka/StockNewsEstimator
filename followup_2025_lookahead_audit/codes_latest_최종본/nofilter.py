"""
GPT 감성 기반 롱숏 포트폴리오 백테스팅
=========================================
사용 예:
  python backtest.py
  python backtest.py --px_file krx.csv --senti_file sentiment.xlsx
"""

import argparse
import os
import pandas as pd
import numpy as np
from scipy import stats
import warnings
from isin_utils import normalize_krx_code
warnings.filterwarnings('ignore')

MIN_POSITIONS = 2

# ─────────────────────────────────────────
# 인자 파싱
# ─────────────────────────────────────────
parser = argparse.ArgumentParser()
parser.add_argument('--px_file',    default='/Users/tigon2/Downloads/비즈랩/data/final_data/krx_all_markets_2021_2025.csv')
parser.add_argument('--senti_file', default='/Users/tigon2/Downloads/비즈랩/data/final_data/merged_sentiment_kst.csv')
parser.add_argument('--out_dir',    default='/Users/tigon2/Downloads/비즈랩/data/final_data')
args = parser.parse_args()

out_dir = args.out_dir if args.out_dir else os.path.dirname(os.path.abspath(__file__))

SEP = "=" * 60

# ─────────────────────────────────────────
# 1. 데이터 로드
# ─────────────────────────────────────────
print("데이터 로딩 중...")

px = pd.read_csv(args.px_file, parse_dates=['date'])
px['isin'] = normalize_krx_code(px['isin'])
px = px.sort_values(['isin', 'date']).reset_index(drop=True)

senti_path = args.senti_file
if senti_path.endswith('.xlsx') or senti_path.endswith('.xls'):
    _cache_name = os.path.splitext(os.path.basename(senti_path))[0] + '_cache.csv'
    csv_cache   = os.path.join(out_dir, _cache_name)
    if os.path.exists(csv_cache):
        print(f"  감성 캐시 발견: {csv_cache}")
        senti = pd.read_csv(csv_cache)
    else:
        print(f"  xlsx 읽는 중 (처음 한 번만, 이후 캐시 사용)...")
        senti = pd.read_excel(senti_path)
        senti.to_csv(csv_cache, index=False)
        print(f"  캐시 저장: {csv_cache}")
else:
    senti = pd.read_csv(senti_path)

senti['published_date'] = pd.to_datetime(senti['published_date']).dt.normalize()
senti['isin'] = normalize_krx_code(senti['matched_isin'])
senti = senti[senti['gpt_sentiment'].isin([1, -1])].copy()

# ─────────────────────────────────────────
# 2. 거래일 매핑 및 수익률 계산
# ─────────────────────────────────────────
px = px[(px['open'] > 0) & (px['volume'] > 0)].copy()
px['date'] = pd.to_datetime(px['date'])

trading_days = sorted(px['date'].unique())
next_day_map = {d: trading_days[i+1] for i, d in enumerate(trading_days[:-1])}

open_px  = px.pivot(index='date', columns='isin', values='open')
close_px = px.pivot(index='date', columns='isin', values='close')

def get_px(df, date, isin):
    try:
        v = df.loc[date, isin]
        return float(v) if pd.notna(v) else np.nan
    except KeyError:
        return np.nan

senti_agg = (
    senti
    .groupby(['published_date', 'isin', 'market_time'])['gpt_sentiment']
    .mean()
    .reset_index()
)
senti_agg = senti_agg[senti_agg['gpt_sentiment'] != 0].copy()
senti_agg['signal'] = senti_agg['gpt_sentiment'].apply(lambda x: 1 if x > 0 else -1)

print(f"감성 데이터: {len(senti_agg):,}건")
print("수익률 계산 중...")

rows = []
for _, row in senti_agg.iterrows():
    pub  = row['published_date']
    isin = row['isin']
    mt   = row['market_time']
    sig  = row['signal']
    nxt  = next_day_map.get(pub, None)

    if mt == 'PRE':
        ep, xp, slot = get_px(open_px, pub, isin), get_px(close_px, pub, isin), 'OC'
    elif mt == 'IN':
        if nxt is None: continue
        ep, xp, slot = get_px(close_px, pub, isin), get_px(close_px, nxt, isin), 'CC'
    elif mt in ('AFTER', 'DAY-OFF'):
        if nxt is None: continue
        ep, xp, slot = get_px(open_px, nxt, isin), get_px(close_px, nxt, isin), 'OC'
    else:
        continue

    if np.isnan(ep) or np.isnan(xp) or ep <= 0 or xp <= 0:
        continue

    rows.append({
        'published_date': pub,
        'isin':           isin,
        'market_time':    mt,
        'slot':           slot,
        'signal':         sig,
        'ret_pct':        np.clip((xp / ep - 1) * 100, -30, 30),
    })

trades = pd.DataFrame(rows)
print(f"유효 거래: {len(trades):,}건")

# ─────────────────────────────────────────
# 3. 롱숏 수익률 계산 함수
# ─────────────────────────────────────────
def calc_ls(g):
    l = g[g['signal'] ==  1]['ret_pct']
    s = g[g['signal'] == -1]['ret_pct']
    if len(l) < MIN_POSITIONS or len(s) < MIN_POSITIONS:
        return np.nan
    return (l.mean() - s.mean()) / 2

def calc_ls_full(g):
    l = g[g['signal'] ==  1]['ret_pct']
    s = g[g['signal'] == -1]['ret_pct']
    if len(l) < MIN_POSITIONS or len(s) < MIN_POSITIONS:
        return pd.Series({'n_long': len(l), 'n_short': len(s),
                          'long_avg_ret': np.nan, 'short_avg_ret': np.nan, 'ls_ret': np.nan})
    return pd.Series({
        'n_long':        len(l),
        'n_short':       len(s),
        'long_avg_ret':  l.mean(),
        'short_avg_ret': s.mean(),
        'ls_ret':        (l.mean() - s.mean()) / 2,
    })

# ─────────────────────────────────────────
# 4. 슬롯별 집계 및 daily 수익률
# ─────────────────────────────────────────
slots_df = (
    trades
    .groupby(['published_date', 'slot'])
    .apply(calc_ls_full)
    .reset_index()
    .dropna(subset=['ls_ret'])
)
slots_df.columns = ['trade_date', 'slot', 'n_long', 'n_short',
                    'long_avg_ret', 'short_avg_ret', 'ls_ret']

daily = (
    slots_df
    .groupby('trade_date')['ls_ret']
    .mean()
    .reset_index()
    .sort_values('trade_date')
    .reset_index(drop=True)
)
daily.columns = ['trade_date', 'ls_ret_daily']
daily['trade_date'] = pd.to_datetime(daily['trade_date'])
daily['cum_value']  = (1 + daily['ls_ret_daily'] / 100).cumprod()

print(f"포트폴리오 집계 완료: {len(daily)}일")

# ─────────────────────────────────────────
# 성과 지표 함수
# ─────────────────────────────────────────
def performance(s):
    r = np.array(s.dropna(), dtype=float)
    r = r[np.isfinite(r)] / 100
    if len(r) < 5:
        return None
    ann_ret = r.mean() * 252
    ann_vol = r.std() * np.sqrt(252)
    sharpe  = ann_ret / ann_vol if ann_vol > 0 else np.nan
    down    = r[r < 0].std() * np.sqrt(252)
    sortino = ann_ret / down if down > 0 else np.nan
    cum     = (1 + r).cumprod()
    mdd     = ((cum - np.maximum.accumulate(cum)) / np.maximum.accumulate(cum)).min()
    return {
        'total':   cum[-1] - 1,
        'ann_ret': ann_ret,
        'ann_vol': ann_vol,
        'sharpe':  sharpe,
        'sortino': sortino,
        'mdd':     mdd,
        'skew':    pd.Series(r).skew(),
        'kurt':    pd.Series(r).kurt(),
        'n':       len(r),
        'r':       r,
    }

def perf_summary(s, label):
    p = performance(s)
    if p is None:
        print(f"  [{label}] 데이터 부족")
        return
    r     = p['r']
    _, p2 = stats.ttest_1samp(r, 0)
    binom = stats.binomtest(int((r > 0).sum()), len(r), 0.5, alternative='greater')
    win   = (r > 0).mean()

    print(f"\n  [{label}]  n={p['n']}일")
    print(f"  연율화 수익 : {p['ann_ret']*100:+.2f}%")
    print(f"  연율화 변동 : {p['ann_vol']*100:.2f}%")
    print(f"  샤프 비율   : {p['sharpe']:.3f}")
    print(f"  소르티노    : {p['sortino']:.3f}")
    print(f"  최대낙폭    : {p['mdd']*100:.2f}%")
    print(f"  승률        : {win:.1%}")
    print(f"  왜도 / 첨도 : {p['skew']:.3f} / {p['kurt']:.3f}")
    print(f"  t-test p    : {p2/2:.4e}  {'✅' if p2/2 < 0.05 else '❌'}")
    print(f"  이항검정 p  : {binom.pvalue:.4e}  {'✅' if binom.pvalue < 0.05 else '❌'}")

# ─────────────────────────────────────────
# 5. 전체 성과 출력
# ─────────────────────────────────────────
p = performance(daily['ls_ret_daily'])

print()
print("=" * 52)
print("【 GPT 감성 롱숏 전략 성과 】")
print("=" * 52)
print(f"분석 기간    : {daily['trade_date'].min().date()} ~ {daily['trade_date'].max().date()}")
print(f"총 거래 건수 : {len(trades):,}건  |  운용 일수: {len(daily)}일")
print(f"포트폴리오 조건: 롱 {MIN_POSITIONS}개 이상, 숏 {MIN_POSITIONS}개 이상")
print(f"롱숏 계산    : (long_avg_ret - short_avg_ret) / 2")
print("-" * 52)
print(f"누적 수익률  : {p['total']*100:.2f}%")
print(f"연율화 수익률: {p['ann_ret']*100:.2f}%")
print(f"연율화 변동성: {p['ann_vol']*100:.2f}%")
print(f"샤프 비율    : {p['sharpe']:.3f}")
print(f"소르티노 비율: {p['sortino']:.3f}")
print(f"최대 낙폭    : {p['mdd']*100:.2f}%")
print(f"왜도         : {p['skew']:.3f}")
print(f"첨도         : {p['kurt']:.3f}")
print("=" * 52)

# ─────────────────────────────────────────
# 6. 슬롯별 성과
# ─────────────────────────────────────────
print("\n【 슬롯별 성과 】")

for slot in ['OC', 'CC']:
    sub = slots_df[slots_df['slot'] == slot]['ls_ret']
    if len(sub) == 0: continue
    pf = performance(sub)
    if pf is None: continue
    print(f"  {slot:<8}: 누적 {pf['total']*100:>+8.2f}%  연율 {pf['ann_ret']*100:>+7.2f}%  Sharpe {pf['sharpe']:>6.3f}")

for mt in ['PRE', 'IN', 'AFTER', 'DAY-OFF']:
    sub_t = trades[trades['market_time'] == mt]
    if len(sub_t) == 0: continue
    sub = sub_t.groupby('published_date').apply(calc_ls).dropna()
    if len(sub) == 0: continue
    pf = performance(sub)
    if pf is None: continue
    print(f"  {mt:<8}: 누적 {pf['total']*100:>+8.2f}%  연율 {pf['ann_ret']*100:>+7.2f}%  Sharpe {pf['sharpe']:>6.3f}")

# ─────────────────────────────────────────
# 7. 연도별 성과
# ─────────────────────────────────────────
print()
print(SEP)
print("연도별 성과")
print(SEP)
daily['year'] = daily['trade_date'].dt.year
for yr, grp in daily.groupby('year'):
    r = grp['ls_ret_daily'].dropna().values
    r = r[np.isfinite(r)]
    if len(r) < 5: continue
    ann_ret = r.mean() * 252
    sharpe  = ann_ret / (r.std() * np.sqrt(252))
    win     = (r > 0).mean()
    _, p2   = stats.ttest_1samp(r, 0)
    sig     = '✅' if p2 / 2 < 0.05 else '  '
    print(f"  {yr}: {len(r):3d}일 | 연율 {ann_ret:+.1f}% | Sharpe {sharpe:+.2f} | 승률 {win:.1%} | p={p2/2:.3f} {sig}")

# ─────────────────────────────────────────
# 8. 극값 제거 후 재검증
# ─────────────────────────────────────────
print()
print(SEP)
print("극값 제거 후 재검증")
print(SEP)
r_f = daily['ls_ret_daily'].dropna().values
r_f = r_f[np.isfinite(r_f)]
for k in [1, 5, 10, 20]:
    if k >= len(r_f): continue
    thresh = np.sort(r_f)[::-1][k - 1]
    r_k    = r_f[r_f < thresh]
    _, p2  = stats.ttest_1samp(r_k, 0)
    sr     = r_k.mean() * 252 / (r_k.std() * np.sqrt(252))
    flag   = '✅' if p2 / 2 < 0.05 else '❌'
    print(f"  상위 {k:2d}일 제거 → {len(r_k)}일 | Sharpe {sr:.3f} | p={p2/2:.4e} {flag}")

# ─────────────────────────────────────────
# 9. 저장
# ─────────────────────────────────────────
daily.drop(columns='year').to_csv(
    os.path.join(out_dir, 'ls_nofilter_daily.csv'), index=False)
slots_df['trade_date'] = slots_df['trade_date'].astype(str)
slots_df.to_csv(
    os.path.join(out_dir, 'ls_nofilter_slots.csv'), index=False)

print(f"\n저장: {out_dir}/ls_nofilter_daily.csv")
print(SEP)
