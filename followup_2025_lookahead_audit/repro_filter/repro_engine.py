"""
재현 엔진 — 이재혁 선반영필터 (룩어헤드 vs causal 정정 통제실험)

1_filter_수정.py 의 공식을 그대로 옮기되:
  · isin 양측 zfill(6) 정규화
  · SCAR(뉴스조정 CAR+BMP)·OLS beta·로그거래량 z 를 1회 계산 (내부 N-루프 벡터화, 수식 동일)
  · 같은 scar_mat 에서 두 rank 산출:
      - scar_pct_la : full-sample .rank(pct=True)  = 룩어헤드 (원본 1_filter.py)
      - scar_pct_ca : causal expanding rolling rank  = 정정 (1_filter_수정.py)
  → 룩어헤드 vs 정정의 유일한 차이가 rank scope 임을 보장하는 통제실험
배출:
  out/signals_all.csv      : (trade_date, matched_isin, signal, avg_return, scar_pct_la, scar_pct_ca, vol_z, +segment)
  out/daily_nofilter.csv / daily_lookahead.csv / daily_causal.csv
  out/removed_kept_{lookahead,causal}.csv : 제거/유지 신호의 방향조정수익률 (t검정용)
  out/engine_meta.json
"""
import pandas as pd, numpy as np, json, time, sys
from pathlib import Path
np.seterr(all='ignore')
import warnings; warnings.filterwarnings('ignore')

t0 = time.time()
# JOIN_MODE:
#   'default'  = 저자 원본 그대로 (pd.read_csv 기본 dtype → object 문자열, zfill 없음)
#                → isin zero-padding 불일치로 ~38% 뉴스쌍 유실 (보고서 89,633 신호의 근거)
#   'zfill6'   = 정정 조인 (양측 zfill(6) → 80.7% 매칭, 유실 없음)
MODE = sys.argv[1] if len(sys.argv) > 1 else 'zfill6'
assert MODE in ('default', 'zfill6')

HERE   = Path(__file__).resolve().parent
DATA   = Path("/private/tmp/claude-501/-Users-imdonghyeon-StockNewsEstimator/2167edae-145c-43f7-b028-45627839109e/scratchpad/data")
OUT    = HERE / "out" / MODE; OUT.mkdir(parents=True, exist_ok=True)
SEGMAP = HERE.parent / "output" / "company_segment_map.csv"

EVENT_W, BASE_W, PCTILE = 5, 120, 80

def log(*a): print(*a, flush=True)

# ── 1. 로드 + isin 정규화 (JOIN_MODE) ────────────────────────────
log(f"데이터 로딩... [JOIN_MODE={MODE}]")
if MODE == 'default':          # 저자 원본 재현: 기본 dtype(object), zfill 없음
    news  = pd.read_csv(DATA/"merged_sentiment_kst.csv",
                        usecols=['published_date','matched_isin','gpt_sentiment','market_time'])
    price = pd.read_csv(DATA/"krx_all_markets_2021_2025.csv",
                        usecols=['date','isin','open','close','volume','market_cap'])
    news  = news.dropna(subset=['matched_isin','market_time'])
    news['matched_isin'] = news['matched_isin'].astype(str)
    price['isin']        = price['isin'].astype(str)
else:                          # 정정 조인: 양측 zfill(6)
    news  = pd.read_csv(DATA/"merged_sentiment_kst.csv",
                        usecols=['published_date','matched_isin','gpt_sentiment','market_time'],
                        dtype={'matched_isin':str})
    price = pd.read_csv(DATA/"krx_all_markets_2021_2025.csv",
                        usecols=['date','isin','open','close','volume','market_cap'],
                        dtype={'isin':str})
    news  = news.dropna(subset=['matched_isin','market_time'])
    news['matched_isin'] = news['matched_isin'].str.zfill(6)
    price['isin']        = price['isin'].str.zfill(6)
news['published_date'] = pd.to_datetime(news['published_date'])
price['date']          = pd.to_datetime(price['date'])
price = price.sort_values(['isin','date']).reset_index(drop=True)
log(f"  news {len(news):,} · price {len(price):,} · stocks {price['isin'].nunique()}")

# ── 2. 거래일 매핑 ───────────────────────────────────────────────
trading_days = sorted(price['date'].unique())
td_set       = set(trading_days)
all_dates    = pd.date_range(price['date'].min(), price['date'].max())
_td = np.array(trading_days)
def next_trading_day(date):
    i = np.searchsorted(_td, np.datetime64(date), side='right')
    return pd.Timestamp(_td[i]) if i < len(_td) else None
next_td_map = {d: next_trading_day(d) for d in all_dates}
price_idx   = price.set_index(['isin','date'])[['open','close','market_cap']]

# ── 3. 뉴스 전처리 (저자 로직 그대로) ────────────────────────────
log("뉴스 전처리...")
news = news[news['gpt_sentiment'] != 0].copy()
news['time_rank'] = news['market_time'].map({'PRE':0,'IN':1,'AFTER':2,'DAY-OFF':3})
news_daily = (news.sort_values('time_rank')
              .groupby(['published_date','matched_isin'])
              .agg(gpt_sentiment=('gpt_sentiment','mean'),
                   market_time=('market_time','first')).reset_index())
news_daily['signal'] = np.sign(news_daily['gpt_sentiment']).astype(int)
news_daily = news_daily[news_daily['signal'] != 0]
news_dates_set = set(zip(news_daily['matched_isin'], news_daily['published_date']))

# ── 4. 매매 시점별 수익률 (캡 ≤100%) ─────────────────────────────
log("수익률 계산...")
def get_entry_exit(isin, pub_date, mt):
    nxt = next_td_map.get(pub_date)
    try:
        if mt == 'PRE':
            row = price_idx.loc[(isin, pub_date)]
            return float(row['open']), float(row['close'])
        elif mt == 'IN':
            if nxt is None: return None, None
            return (float(price_idx.loc[(isin, pub_date)]['close']),
                    float(price_idx.loc[(isin, nxt)]['close']))
        else:
            if nxt is None: return None, None
            r = price_idx.loc[(isin, nxt)]
            return float(r['open']), float(r['close'])
    except KeyError:
        return None, None
ee = [get_entry_exit(r.matched_isin, r.published_date, r.market_time) for r in news_daily.itertuples()]
news_daily['entry'], news_daily['exit'] = zip(*ee)
news_daily = news_daily.dropna(subset=['entry','exit'])
news_daily = news_daily[news_daily['entry'] > 0].copy()
news_daily['raw_return'] = (news_daily['exit']-news_daily['entry'])/news_daily['entry']
news_daily = news_daily[~np.isinf(news_daily['raw_return'])]
news_daily = news_daily[news_daily['raw_return'] <= 1.0].copy()
def get_trade_date(pub_date, mt):
    if mt == 'PRE':
        return pub_date if pub_date in td_set else next_td_map.get(pub_date)
    return next_td_map.get(pub_date)
news_daily['trade_date'] = [get_trade_date(r.published_date, r.market_time) for r in news_daily.itertuples()]
news_daily = news_daily.dropna(subset=['trade_date'])
log(f"  유효 신호: {len(news_daily):,}")

# ── 5. trade_date+종목 재집계 ────────────────────────────────────
news_port = (news_daily.groupby(['trade_date','matched_isin'])
             .agg(avg_sentiment=('gpt_sentiment','mean'),
                  avg_return=('raw_return','mean'),
                  n_signals=('gpt_sentiment','count')).reset_index())
news_port['signal'] = np.sign(news_port['avg_sentiment']).astype(int)
n_pairs_before = len(news_daily.groupby(['trade_date','matched_isin']))
news_port = news_port[news_port['signal'] != 0]
log(f"  재집계: {len(news_port):,} (방향상충 제외 {n_pairs_before-len(news_port):,})")

# ── 6. 선반영 지표 (SCAR·vol_z) — 1회 계산, 내부 N-루프 벡터화 ────
log(f"선반영 지표 계산 (event={EVENT_W}, base={BASE_W})...")
mkt_ret = price.groupby('date')['close'].mean().pct_change().rename('mkt_ret')
price   = price.merge(mkt_ret.reset_index(), on='date', how='left')
dates_all = sorted(price['date'].unique())
isins_all = sorted(price['isin'].unique())
dates_idx = {d:i for i,d in enumerate(dates_all)}
isins_idx = {s:i for i,s in enumerate(isins_all)}
ret_mat = price.pivot(index='date', columns='isin', values='close').pct_change().values
vol_log_mat = np.log(price.pivot(index='date', columns='isin', values='volume').values + 0.000255)
mkt_vec = price.groupby('date')['mkt_ret'].first().values
T, N = ret_mat.shape
total_w = BASE_W + EVENT_W
log(f"  T={T} · N={N}")

news_mask = np.zeros((T,N), dtype=bool)
for isin, date in news_dates_set:
    if isin in isins_idx and date in dates_idx:
        news_mask[dates_idx[date], isins_idx[isin]] = True

scar_mat  = np.full((T,N), np.nan)
vol_z_mat = np.full((T,N), np.nan)
for i in range(total_w, T):
    if (i-total_w) % 300 == 0: log(f"  진행 {i}/{T} ({i/T*100:.0f}%)")
    bt_s, bt_e = i-total_w, i-EVENT_W
    ev_s, ev_e = i-EVENT_W, i
    R_s = ret_mat[bt_s:bt_e, :]; R_m = mkt_vec[bt_s:bt_e]
    m_v = ~np.isnan(R_m)
    R_m_v, R_s_v = R_m[m_v], R_s[m_v, :]
    if len(R_m_v) < 30: continue
    rm_c = R_m_v - R_m_v.mean()
    var_rm = np.sum(rm_c**2)/(len(R_m_v)-1)
    if var_rm == 0: continue
    beta  = (np.nansum(rm_c[:,None]*(R_s_v-np.nanmean(R_s_v,axis=0)),axis=0)/((len(R_m_v)-1)*var_rm))
    alpha = np.nanmean(R_s_v,axis=0) - beta*R_m_v.mean()
    sigma = np.nanstd(R_s_v-(alpha+beta*R_m_v[:,None]),axis=0)
    # 뉴스조정 CAR + BMP SCAR  (내부 for n 벡터화: 수식 동일)
    R_s_ev = ret_mat[ev_s:ev_e, :]; R_m_ev = mkt_vec[ev_s:ev_e]
    news_ev = news_mask[ev_s:ev_e, :]; m_ev = ~np.isnan(R_m_ev)
    AR = R_s_ev - (alpha[None,:] + beta[None,:]*R_m_ev[:,None])          # (EW,N)
    valid = m_ev[:,None] & (~news_ev) & (~np.isnan(AR))                   # (EW,N)
    n_adj = valid.sum(axis=0)                                             # (N,)
    car_adj = np.where(valid, AR, 0.0).sum(axis=0)                        # (N,)
    ok = (~np.isnan(sigma)) & (sigma > 0) & (n_adj >= 2)
    scar_mat[i, ok] = car_adj[ok]/(sigma[ok]*np.sqrt(n_adj[ok]))
    # 로그거래량 z
    V_b = vol_log_mat[bt_s:bt_e, :]; V_e = vol_log_mat[ev_s:ev_e, :]
    mu_v = np.nanmean(V_b,axis=0); sig_v = np.nanstd(V_b,axis=0); mean_ev = np.nanmean(V_e,axis=0)
    vv = (sig_v > 0) & (~np.isnan(sig_v)) & (~np.isnan(mean_ev))
    vol_z_mat[i, vv] = (mean_ev[vv]-mu_v[vv])/sig_v[vv]

# ── 6b. 두 rank ──────────────────────────────────────────────────
log("rank 산출: (A) full-sample=룩어헤드, (B) causal expanding...")
# (A) 룩어헤드 — 원본 1_filter.py 방식
scar_pct_la = pd.DataFrame(scar_mat, index=dates_all, columns=isins_all).rank(axis=0, pct=True)
# (B) causal — 1_filter_수정.py 방식 (Fenwick, 과거+현재만)
def _causal_percentile_rank(values, min_periods=30):
    Tn = len(values); result = np.full(Tn, np.nan)
    valid_idx = np.where(~np.isnan(values))[0]
    if len(valid_idx)==0: return result
    valid_vals = values[valid_idx]
    sorted_unique = np.unique(valid_vals); size = len(sorted_unique)
    tree = np.zeros(size+1, dtype=np.int64)
    def update(pos):
        pos += 1
        while pos <= size: tree[pos]+=1; pos += pos&(-pos)
    def query(pos):
        pos += 1; s=0
        while pos>0: s+=tree[pos]; pos -= pos&(-pos)
        return s
    csf = 0
    for idx, val in zip(valid_idx, valid_vals):
        pos = int(np.searchsorted(sorted_unique, val))
        update(pos); csf += 1; cle = query(pos)
        if csf >= min_periods: result[idx] = cle/csf
    return result
scar_pct_ca_mat = np.full((T,N), np.nan)
for n in range(N):
    scar_pct_ca_mat[:, n] = _causal_percentile_rank(scar_mat[:, n], 30)
scar_pct_ca = pd.DataFrame(scar_pct_ca_mat, index=dates_all, columns=isins_all)
vol_z_df    = pd.DataFrame(vol_z_mat,        index=dates_all, columns=isins_all)

# ── 7. 지표 병합 (published_date 기준 → trade_date 평균) ──────────
log("지표 병합...")
def lookup(dfp, isin, date):
    try: return dfp.loc[date, isin]
    except: return np.nan
news_daily['scar_pct_la'] = [lookup(scar_pct_la, r.matched_isin, r.published_date) for r in news_daily.itertuples()]
news_daily['scar_pct_ca'] = [lookup(scar_pct_ca, r.matched_isin, r.published_date) for r in news_daily.itertuples()]
news_daily['vol_z']       = [lookup(vol_z_df,    r.matched_isin, r.published_date) for r in news_daily.itertuples()]
feat = (news_daily.groupby(['trade_date','matched_isin'])
        .agg(scar_pct_la=('scar_pct_la','mean'), scar_pct_ca=('scar_pct_ca','mean'),
             vol_z=('vol_z','mean')).reset_index())
news_port = news_port.merge(feat, on=['trade_date','matched_isin'], how='left')

# ── 8. segment 조인 ──────────────────────────────────────────────
seg = pd.read_csv(SEGMAP, dtype={'isin':str})
seg['isin'] = seg['isin'].str.zfill(6)
news_port = news_port.merge(
    seg[['isin','sector','size','size3','style']].rename(columns={'isin':'matched_isin'}),
    on='matched_isin', how='left')
news_port.to_csv(OUT/"signals_all.csv", index=False, encoding='utf-8-sig')

# ── 9. 필터 적용 ─────────────────────────────────────────────────
from scipy import stats
def apply_filter(df, scar_col, pctile=PCTILE):
    df = df.copy(); sig = df['signal']; thr = pctile/100.0; zc = stats.norm.ppf(pctile/100.0)
    flag_scar = (((sig==1)&(df[scar_col]>thr)) | ((sig==-1)&(df[scar_col]<1-thr))).astype(int)
    flag_vol  = (df['vol_z']>zc).astype(int)
    df['is_preempted'] = (flag_scar==1)&(flag_vol==1)
    return df, int(df['is_preempted'].sum()), int(flag_scar.sum()), int(flag_vol.sum())

port_la, nrem_la, nsc_la, nvol_la = apply_filter(news_port, 'scar_pct_la')
port_ca, nrem_ca, nsc_ca, nvol_ca = apply_filter(news_port, 'scar_pct_ca')
filt_la = port_la[~port_la['is_preempted']].copy()
filt_ca = port_ca[~port_ca['is_preempted']].copy()
n_total = len(news_port)
log(f"  룩어헤드 제거: {nrem_la:,}/{n_total:,} ({nrem_la/n_total*100:.2f}%)  [scar {nsc_la}, vol {nvol_la}]")
log(f"  정정 제거:     {nrem_ca:,}/{n_total:,} ({nrem_ca/n_total*100:.2f}%)  [scar {nsc_ca}, vol {nvol_ca}]")

# 제거/유지 신호 방향조정 수익률 (t검정용): dir_return = signal*avg_return
for nm, pdf in [('lookahead', port_la), ('causal', port_ca)]:
    d = pdf.copy(); d['dir_return'] = d['signal']*d['avg_return']
    d[['trade_date','matched_isin','signal','avg_return','dir_return','is_preempted']].to_csv(
        OUT/f"removed_kept_{nm}.csv", index=False, encoding='utf-8-sig')

# ── 10. 포트폴리오 (0.5/0.5, 각 측 ≥2) ───────────────────────────
def build_portfolio(df, min_side=2):
    rows=[]
    for td, g in df.groupby('trade_date'):
        L=g[g['signal']==1]; S=g[g['signal']==-1]
        if len(L)<min_side or len(S)<min_side: continue
        rows.append({'trade_date':td,
                     'port':0.5*L['avg_return'].mean()+0.5*(-S['avg_return'].mean()),
                     'long':L['avg_return'].mean(), 'short':-S['avg_return'].mean(),
                     'n_long':len(L),'n_short':len(S)})
    return pd.DataFrame(rows).set_index('trade_date').sort_index()

pb  = build_portfolio(news_port)   # 필터없음
pfl = build_portfolio(filt_la)     # 룩어헤드 필터
pfc = build_portfolio(filt_ca)     # 정정 필터
pb.to_csv(OUT/"daily_nofilter.csv", encoding='utf-8-sig')
pfl.to_csv(OUT/"daily_lookahead.csv", encoding='utf-8-sig')
pfc.to_csv(OUT/"daily_causal.csv", encoding='utf-8-sig')

def perf(r):
    r=r.dropna(); cum=(1+r).cumprod(); tot=cum.iloc[-1]-1
    ann_r=(1+tot)**(252/len(r))-1; ann_v=r.std()*np.sqrt(252)
    dn=r[r<0].std()*np.sqrt(252)
    mdd=((cum-cum.cummax())/cum.cummax()).min()
    return dict(total=float(tot),ann_r=float(ann_r),ann_v=float(ann_v),
                sharpe=float(ann_r/ann_v) if ann_v>0 else 0.0,
                sortino=float(ann_r/dn) if dn>0 else 0.0,
                mdd=float(mdd),n=int(len(r)),
                final_cum=float(cum.iloc[-1]))

meta = dict(
  n_signals_valid=int(len(news_daily)), n_port=int(len(news_port)),
  removed=dict(lookahead=dict(n=nrem_la,pct=nrem_la/n_total*100,scar=nsc_la,vol=nvol_la),
               causal=dict(n=nrem_ca,pct=nrem_ca/n_total*100,scar=nsc_ca,vol=nvol_ca),
               total_signals=n_total),
  perf=dict(
    nofilter=dict(port=perf(pb['port']),long=perf(pb['long']),short=perf(pb['short'])),
    lookahead=dict(port=perf(pfl['port']),long=perf(pfl['long']),short=perf(pfl['short'])),
    causal=dict(port=perf(pfc['port']),long=perf(pfc['long']),short=perf(pfc['short'])),
  ),
  elapsed_sec=round(time.time()-t0,1))
json.dump(meta, open(OUT/"engine_meta.json","w"), ensure_ascii=False, indent=2)

log("\n===== 집계 누적수익률 (L/S) =====")
log(f"  필터없음 : {meta['perf']['nofilter']['port']['total']*100:+.2f}%  SR {meta['perf']['nofilter']['port']['sharpe']:.3f}")
log(f"  룩어헤드 : {meta['perf']['lookahead']['port']['total']*100:+.2f}%  SR {meta['perf']['lookahead']['port']['sharpe']:.3f}")
log(f"  정정     : {meta['perf']['causal']['port']['total']*100:+.2f}%  SR {meta['perf']['causal']['port']['sharpe']:.3f}")
log(f"\n⏱ {meta['elapsed_sec']}s  ✅ 배출: {OUT}")
