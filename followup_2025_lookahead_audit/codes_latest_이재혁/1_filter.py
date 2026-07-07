"""
GPT 뉴스 감성 기반 롱-숏 전략 — 최종 완성 버전

수정사항 전체 반영:
  1. PRE/IN/AFTER/DAY-OFF 매매 규칙
  2. trade_date + 종목 기준 재집계 (감성점수 평균 → 롱/숏 결정)
     → 같은 날 같은 종목 중복 진입 방지
     → 방향 상충(롱+숏) 케이스 중립 처리
  3. 롱/숏 각 2종목 이상, 5:5 자금중립
  4. 선반영 필터: 뉴스 조정 CAR + 로그 거래량 z-score (AND, 80th)
     - OLS 베타 추정 (MacKinlay 1997)
     - 이벤트 기간 내 뉴스 있는 날 AR 제외 (News-Adjusted CAR)
     - BMP 표준화 SCAR (Boehmer et al. 1991)
     - 로그 거래량 변환 (Campbell & Wasley 1996)
  5. 시장 수익률: 데이터 전체 종목 단순 평균 (KOSPI 근사)
"""

import pandas as pd
import numpy as np
from scipy import stats
import warnings
from isin_utils import normalize_krx_code
warnings.filterwarnings('ignore')

# ─────────────────────────────────────────
# ★ 파일 경로 수정
# ─────────────────────────────────────────
NEWS_PATH  = '/Users/tigon2/Downloads/비즈랩/data/final_data/merged_sentiment_kst.csv'
PRICE_PATH = '/Users/tigon2/Downloads/비즈랩/data/final_data/krx_all_markets_2021_2025.csv'

# ─────────────────────────────────────────
# 파라미터
# ─────────────────────────────────────────
EVENT_W  = 5     # 이벤트 윈도우 (거래일)
BASE_W   = 120   # OLS 베타 추정 기간 (MacKinlay 1997 표준)
PCTILE   = 80    # 분위수 임계값 (80th percentile)

# ─────────────────────────────────────────
# 1. 데이터 로드
# ─────────────────────────────────────────
print("데이터 로딩 중...")
news  = pd.read_csv(NEWS_PATH)
price = pd.read_csv(PRICE_PATH)

news['matched_isin'] = normalize_krx_code(news['matched_isin'])
price['isin']        = normalize_krx_code(price['isin'])
news['published_date'] = pd.to_datetime(news['published_date'])
price['date']          = pd.to_datetime(price['date'])
price = price.sort_values(['isin', 'date']).reset_index(drop=True)

# ─────────────────────────────────────────
# 2. 거래일 목록 & 다음 거래일 매핑
# ─────────────────────────────────────────
trading_days = sorted(price['date'].unique())
td_set       = set(trading_days)
all_dates    = pd.date_range(price['date'].min(), price['date'].max())

def next_trading_day(date):
    for d in trading_days:
        if d > date: return d
    return None

next_td_map = {d: next_trading_day(d) for d in all_dates}
price_idx   = price.set_index(['isin', 'date'])[['open', 'close', 'market_cap']]

# ─────────────────────────────────────────
# 3. 뉴스 전처리: (published_date, isin) 기준 집계
# ─────────────────────────────────────────
print("뉴스 전처리 중...")
news = news[news['gpt_sentiment'] != 0].copy()
time_priority = {'PRE': 0, 'IN': 1, 'AFTER': 2, 'DAY-OFF': 3}
news['time_rank'] = news['market_time'].map(time_priority)

news_daily = (
    news.sort_values('time_rank')
    .groupby(['published_date', 'matched_isin'])
    .agg(gpt_sentiment=('gpt_sentiment', 'mean'),
         market_time=('market_time', 'first'))
    .reset_index()
)
news_daily['signal'] = np.sign(news_daily['gpt_sentiment']).astype(int)
news_daily = news_daily[news_daily['signal'] != 0]

# 선반영 필터용: 뉴스 존재 여부 집합 (isin, date)
news_dates_set = set(zip(news_daily['matched_isin'], news_daily['published_date']))

# ─────────────────────────────────────────
# 4. 매매 시점별 수익률 계산
# ─────────────────────────────────────────
print("수익률 계산 중...")

def get_entry_exit(isin, pub_date, market_time):
    """
    PRE     : 당일 시가 → 당일 종가
    IN      : 당일 종가 → 다음 거래일 종가
    AFTER   : 다음 거래일 시가 → 다음 거래일 종가
    DAY-OFF : 다음 거래일 시가 → 다음 거래일 종가
    """
    nxt = next_td_map.get(pub_date)
    try:
        if market_time == 'PRE':
            row = price_idx.loc[(isin, pub_date)]
            return float(row['open']), float(row['close'])
        elif market_time == 'IN':
            if nxt is None: return None, None
            return (float(price_idx.loc[(isin, pub_date)]['close']),
                    float(price_idx.loc[(isin, nxt)]['close']))
        else:
            if nxt is None: return None, None
            row_nxt = price_idx.loc[(isin, nxt)]
            return float(row_nxt['open']), float(row_nxt['close'])
    except KeyError:
        return None, None

entries, exits = zip(*[
    get_entry_exit(r.matched_isin, r.published_date, r.market_time)
    for r in news_daily.itertuples()
])
news_daily['entry'] = entries
news_daily['exit']  = exits
news_daily = news_daily.dropna(subset=['entry', 'exit'])
news_daily = news_daily[news_daily['entry'] > 0].copy()
news_daily['raw_return'] = (news_daily['exit'] - news_daily['entry']) / news_daily['entry']
news_daily = news_daily[~np.isinf(news_daily['raw_return'])]
news_daily = news_daily[news_daily['raw_return'] <= 1.0].copy()

def get_trade_date(pub_date, market_time):
    if market_time == 'PRE':
        return pub_date if pub_date in td_set else next_td_map.get(pub_date)
    return next_td_map.get(pub_date)

news_daily['trade_date'] = [
    get_trade_date(r.published_date, r.market_time)
    for r in news_daily.itertuples()
]
news_daily = news_daily.dropna(subset=['trade_date'])
print(f"  유효 신호: {len(news_daily):,}건")

# ─────────────────────────────────────────
# 5. trade_date + 종목 기준 재집계
#    같은 날 같은 종목 → 감성점수 평균 → 롱/숏 결정
#    방향 상충(롱+숏) → 중립(0) 처리 → 제외
# ─────────────────────────────────────────
print("포트폴리오 신호 재집계 중...")

news_port = (
    news_daily
    .groupby(['trade_date', 'matched_isin'])
    .agg(
        avg_sentiment=('gpt_sentiment', 'mean'),
        avg_return   =('raw_return',    'mean'),
        n_signals    =('gpt_sentiment', 'count'),
    )
    .reset_index()
)
news_port['signal'] = np.sign(news_port['avg_sentiment']).astype(int)
news_port = news_port[news_port['signal'] != 0]   # 상충 중립 제외

n_removed = len(news_daily.groupby(['trade_date','matched_isin'])) - len(news_port)
print(f"  재집계 후: {len(news_port):,}건 (방향상충 제외: {n_removed:,}건)")

# ─────────────────────────────────────────
# 6. 선반영 지표 계산 (행렬 연산)
#    ① OLS 베타 추정 → SCAR (뉴스 조정)
#    ② 로그 거래량 z-score
# ─────────────────────────────────────────
print(f"\n선반영 지표 계산 중 (event={EVENT_W}일, base={BASE_W}일)...")

mkt_ret = price.groupby('date')['close'].mean().pct_change().rename('mkt_ret')
price   = price.merge(mkt_ret.reset_index(), on='date', how='left')

dates_all = sorted(price['date'].unique())
isins_all = sorted(price['isin'].unique())
dates_idx = {d: i for i, d in enumerate(dates_all)}
isins_idx = {s: i for i, s in enumerate(isins_all)}

ret_mat     = price.pivot(index='date', columns='isin', values='close').pct_change().values
# 로그 거래량 변환 (Campbell & Wasley 1996; Ajinkya & Jain 1989)
# V_it = log(volume_it + 0.000255): 0 거래량 방지 상수 가산
vol_log_mat = np.log(
    price.pivot(index='date', columns='isin', values='volume').values + 0.000255
)
mkt_vec = price.groupby('date')['mkt_ret'].first().values
T, N    = ret_mat.shape
total_w = BASE_W + EVENT_W

# 뉴스 존재 여부 행렬 (T × N)
print("  뉴스 존재 행렬 생성 중...")
news_mask = np.zeros((T, N), dtype=bool)
for isin, date in news_dates_set:
    if isin in isins_idx and date in dates_idx:
        news_mask[dates_idx[date], isins_idx[isin]] = True

scar_mat  = np.full((T, N), np.nan)
vol_z_mat = np.full((T, N), np.nan)

for i in range(total_w, T):
    if (i - total_w) % 200 == 0:
        print(f"  진행: {i}/{T} ({i/T*100:.0f}%)")

    bt_s, bt_e = i - total_w, i - EVENT_W
    ev_s, ev_e = i - EVENT_W, i

    # ── OLS 베타 추정 (MacKinlay 1997) ──────────────────────
    R_s = ret_mat[bt_s:bt_e, :]
    R_m = mkt_vec[bt_s:bt_e]
    m_v = ~np.isnan(R_m)
    R_m_v, R_s_v = R_m[m_v], R_s[m_v, :]
    if len(R_m_v) < 30: continue

    rm_c   = R_m_v - R_m_v.mean()
    var_rm = np.sum(rm_c**2) / (len(R_m_v) - 1)
    if var_rm == 0: continue

    beta  = (np.nansum(rm_c[:, np.newaxis] *
              (R_s_v - np.nanmean(R_s_v, axis=0)), axis=0) /
             ((len(R_m_v) - 1) * var_rm))
    alpha = np.nanmean(R_s_v, axis=0) - beta * R_m_v.mean()
    sigma = np.nanstd(R_s_v - (alpha + beta * R_m_v[:, np.newaxis]), axis=0)

    # ── 뉴스 조정 CAR + BMP 표준화 SCAR ──────────────────────
    # News-Adjusted CAR: 이벤트 기간 내 뉴스 있는 날의 AR 제외
    # → 뉴스로 인한 정당한 가격 반응을 선반영으로 오분류 방지
    R_s_ev  = ret_mat[ev_s:ev_e, :]
    R_m_ev  = mkt_vec[ev_s:ev_e]
    news_ev = news_mask[ev_s:ev_e, :]
    m_ev    = ~np.isnan(R_m_ev)

    for n in range(N):
        if np.isnan(sigma[n]) or sigma[n] == 0: continue

        ar_ev_n    = R_s_ev[:, n] - (alpha[n] + beta[n] * R_m_ev)
        # 뉴스 없는 날 + 시장수익률 유효한 날만 사용
        valid_mask = m_ev & ~news_ev[:, n] & ~np.isnan(ar_ev_n)
        n_adj      = valid_mask.sum()

        if n_adj < 2:
            # 유효 날 2 미만 → 판단 불가 → nan 유지 (보수적)
            continue

        car_adj          = ar_ev_n[valid_mask].sum()
        scar_mat[i, n]   = car_adj / (sigma[n] * np.sqrt(n_adj))

    # ── 로그 거래량 z-score (Campbell & Wasley 1996) ──────────
    V_b     = vol_log_mat[bt_s:bt_e, :]
    V_e     = vol_log_mat[ev_s:ev_e, :]
    mu_v    = np.nanmean(V_b, axis=0)
    sig_v   = np.nanstd(V_b, axis=0)
    mean_ev = np.nanmean(V_e, axis=0)
    valid_v = (sig_v > 0) & ~np.isnan(sig_v) & ~np.isnan(mean_ev)
    vol_z_mat[i, valid_v] = (mean_ev[valid_v] - mu_v[valid_v]) / sig_v[valid_v]

# SCAR 경험적 분위수 (Corrado 1989) — Expanding Rolling Rank (look-ahead 완전 제거)
# 시점 i의 SCAR 값을, i 시점까지(과거 데이터만) 관측된 같은 종목 SCAR 분포 내
# 백분위(percentile)로 환산. 미래 시점 값은 절대 사용하지 않음.
# Fenwick Tree(BIT) 기반으로 종목별 O(T log T)에 처리.

def _causal_percentile_rank(values, min_periods=30):
    """
    values: 1D np.array (nan 포함 가능), 시간순 정렬되어 있어야 함
    각 시점 i의 값을 values[0:i+1] 중 non-nan 값들만으로 계산한
    백분위(0~1)로 변환. 미래 데이터는 전혀 사용하지 않음.
    min_periods 미만이면 판단 불가로 보고 nan 유지 (보수적).
    """
    T = len(values)
    result = np.full(T, np.nan)

    valid_idx = np.where(~np.isnan(values))[0]
    if len(valid_idx) == 0:
        return result

    valid_vals = values[valid_idx]
    sorted_unique = np.unique(valid_vals)
    size = len(sorted_unique)
    tree = np.zeros(size + 1, dtype=np.int64)

    def update(pos):
        pos += 1
        while pos <= size:
            tree[pos] += 1
            pos += pos & (-pos)

    def query(pos):
        pos += 1
        s = 0
        while pos > 0:
            s += tree[pos]
            pos -= pos & (-pos)
        return s

    count_so_far = 0
    for idx, val in zip(valid_idx, valid_vals):
        pos = np.searchsorted(sorted_unique, val)
        update(pos)                     # 현재 값 포함해서 삽입 (과거+현재만)
        count_so_far += 1
        count_le = query(pos)           # 지금까지(과거+현재) 중 val 이하 개수
        if count_so_far >= min_periods:
            result[idx] = count_le / count_so_far
    return result

print("  SCAR 백분위 계산 중 (expanding rolling rank, causal)...")
scar_pct_mat = np.full((T, N), np.nan)
for n in range(N):
    scar_pct_mat[:, n] = _causal_percentile_rank(scar_mat[:, n], min_periods=30)

scar_pct_df = pd.DataFrame(scar_pct_mat, index=dates_all, columns=isins_all)
vol_z_df    = pd.DataFrame(vol_z_mat, index=dates_all, columns=isins_all)
print("  계산 완료!")

# ─────────────────────────────────────────
# 7. 뉴스 데이터에 지표 병합
# ─────────────────────────────────────────
print("지표 병합 중...")

def lookup(df_piv, isin, date):
    try: return df_piv.loc[date, isin]
    except: return np.nan

news_daily['scar_pct'] = [lookup(scar_pct_df, r.matched_isin, r.published_date)
                           for r in news_daily.itertuples()]
news_daily['vol_z']    = [lookup(vol_z_df, r.matched_isin, r.published_date)
                           for r in news_daily.itertuples()]

# trade_date + 종목 기준 지표 평균 → news_port에 병합
feat = (news_daily.groupby(['trade_date', 'matched_isin'])
        .agg(scar_pct=('scar_pct', 'mean'), vol_z=('vol_z', 'mean'))
        .reset_index())
news_port = news_port.merge(feat, on=['trade_date', 'matched_isin'], how='left')

print(f"  scar_pct 유효: {news_port['scar_pct'].notna().sum():,}건")
print(f"  vol_z 유효:    {news_port['vol_z'].notna().sum():,}건")

# ─────────────────────────────────────────
# 8. 선반영 필터 적용 (AND 조건)
# ─────────────────────────────────────────
def apply_filter(df, pctile=PCTILE):
    """
    선반영 판단 — AND 조건 (두 조건 모두 충족 시 제외):

      ① 뉴스 조정 SCAR 분위수:
         - 긍정 뉴스: scar_pct > pctile/100
         - 부정 뉴스: scar_pct < 1 - pctile/100
         → 뉴스 없는 날만으로 계산한 SCAR이 상위/하위 pctile에 해당
         → 연속 뉴스로 인한 정당한 가격 반응을 선반영으로 오분류하지 않음

      ② 로그 거래량 z-score:
         - vol_z > z_crit (표준정규 pctile 분위수)
         → 비정상적 거래량 급증 = 정보 거래자 선매매 시사 (Kyle 1985)

    AND: 가격+거래량 두 독립 채널 동시 이상 → 선반영으로 판단
    """
    df     = df.copy()
    sig    = df['signal']
    thresh = pctile / 100.0
    z_crit = stats.norm.ppf(pctile / 100.0)

    flag_scar = (
        ((sig ==  1) & (df['scar_pct'] > thresh)) |
        ((sig == -1) & (df['scar_pct'] < 1 - thresh))
    ).astype(int)
    flag_vol = (df['vol_z'] > z_crit).astype(int)

    df['flag_scar']    = flag_scar
    df['flag_vol']     = flag_vol
    df['is_preempted'] = (flag_scar == 1) & (flag_vol == 1)

    n  = len(df)
    nr = df['is_preempted'].sum()
    print(f"\n  [선반영 필터 | {pctile}th percentile, AND]")
    print(f"  ① 뉴스조정 SCAR 분위수: {flag_scar.sum():,}건 ({flag_scar.sum()/n*100:.1f}%)")
    print(f"  ② 로그거래량 z-score:   {flag_vol.sum():,}건 ({flag_vol.sum()/n*100:.1f}%)")
    print(f"  AND 제거:               {nr:,}건 ({nr/n*100:.1f}%)")
    return df[~df['is_preempted']].copy()

print("\n선반영 필터 적용 중...")
filtered = apply_filter(news_port)

# ─────────────────────────────────────────
# 9. 포트폴리오 구성 (5:5 자금중립, 각 측 2종목 이상)
# ─────────────────────────────────────────
def build_portfolio(df):
    results = []
    for trade_date, group in df.groupby('trade_date'):
        longs  = group[group['signal'] ==  1]
        shorts = group[group['signal'] == -1]
        if len(longs) < 2 or len(shorts) < 2:
            continue
        results.append({
            'trade_date': trade_date,
            'port':  0.5 * longs['avg_return'].mean() + 0.5 * (-shorts['avg_return'].mean()),
            'long':  longs['avg_return'].mean(),
            'short': -shorts['avg_return'].mean(),
            'n_long':  len(longs),
            'n_short': len(shorts),
        })
    return pd.DataFrame(results).set_index('trade_date').sort_index()

# ─────────────────────────────────────────
# 10. 성과 지표
# ─────────────────────────────────────────
def perf(returns, name):
    r   = returns.dropna()
    cum = (1 + r).cumprod()
    tot = cum.iloc[-1] - 1
    ann_r = (1 + tot) ** (252 / len(r)) - 1
    ann_v = r.std() * np.sqrt(252)
    sh    = ann_r / ann_v if ann_v > 0 else 0
    so    = ann_r / (r[r<0].std() * np.sqrt(252)) if r[r<0].std() > 0 else 0
    mdd   = ((cum - cum.cummax()) / cum.cummax()).min()
    print(f"\n{'='*52}")
    print(f"  {name}")
    print(f"{'='*52}")
    print(f"  누적 수익률  : {tot*100:>8.2f}%")
    print(f"  연율화 수익률: {ann_r*100:>8.2f}%")
    print(f"  연율화 변동성: {ann_v*100:>8.2f}%")
    print(f"  샤프 비율    : {sh:>8.3f}")
    print(f"  소르티노 비율: {so:>8.3f}")
    print(f"  최대 낙폭    : {mdd*100:>8.2f}%")
    print(f"  왜도         : {r.skew():>8.3f}")
    print(f"  첨도         : {r.kurt():>8.3f}")
    print(f"  거래일 수    : {len(r):>8,}일")
    return dict(total=tot, ann_r=ann_r, ann_v=ann_v,
                sharpe=sh, sortino=so, mdd=mdd,
                skew=r.skew(), kurt=r.kurt(), n=len(r), cum=cum)

# ─────────────────────────────────────────
# 11. 결과 출력
# ─────────────────────────────────────────
print("\n포트폴리오 계산 중...")
pb = build_portfolio(news_port)
pf = build_portfolio(filtered)

print("\n\n📊 성과 결과")
for col, tag in [('port', 'LongShort'), ('long', 'Long'), ('short', 'Short')]:
    perf(pb[col], f'필터없음 — {tag}')
    perf(pf[col], f'선반영필터(80th) — {tag}')


pb.to_csv('/Users/tigon2/Downloads/비즈랩/data/final_return/filter_raw_portfolio.csv',
          encoding='utf-8-sig')

pf.to_csv('/Users/tigon2/Downloads/비즈랩/data/final_return/filter_applied_portfolio.csv',
          encoding='utf-8-sig')

news_port.to_csv('/Users/tigon2/Downloads/비즈랩/data/final_return/filter_raw_signals.csv',
                 index=False, encoding='utf-8-sig')

filtered.to_csv('/Users/tigon2/Downloads/비즈랩/data/final_return/filter_applied_signals.csv',
                index=False, encoding='utf-8-sig')

print("\n\n✅ 완료!")
