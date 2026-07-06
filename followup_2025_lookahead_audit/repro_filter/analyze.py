"""
분석 — 재현 산출물(out/{default,zfill6}/)에서:
  · 집계 표 (port/long/short × nofilter/lookahead/causal)
  · 연도별 L/S (docx 연도별 표 대조)
  · 통계 재검정: 제거 vs 유지 방향조정수익률 t검정 / JK(Memmel) Sharpe 차이 검정
  · 세그먼트(규모 size·size3, 스타일 style, 섹터 sector) 델타뉴트럴: no-filter vs 정정필터
결과 → out/analysis.json  (+ 콘솔 요약)
"""
import pandas as pd, numpy as np, json
from pathlib import Path
from scipy import stats
HERE = Path(__file__).resolve().parent
OUT  = HERE / "out"
PCTILE = 80

def recompute_flags(df):
    thr = PCTILE/100.0; zc = stats.norm.ppf(PCTILE/100.0); sig = df['signal']
    def flag(scar_col):
        fs = (((sig==1)&(df[scar_col]>thr)) | ((sig==-1)&(df[scar_col]<1-thr))).astype(int)
        fv = (df['vol_z']>zc).astype(int)
        return (fs==1)&(fv==1)
    df = df.copy()
    df['pre_la'] = flag('scar_pct_la')
    df['pre_ca'] = flag('scar_pct_ca')
    return df

def build_daily(df, min_side=2):
    rows=[]
    for td,g in df.groupby('trade_date'):
        L=g[g['signal']==1]; S=g[g['signal']==-1]
        if len(L)<min_side or len(S)<min_side: continue
        rows.append((td, 0.5*L['avg_return'].mean()+0.5*(-S['avg_return'].mean()),
                     L['avg_return'].mean(), -S['avg_return'].mean(), len(L), len(S)))
    r=pd.DataFrame(rows, columns=['trade_date','port','long','short','n_long','n_short'])
    return r.set_index('trade_date').sort_index()

def perf(r):
    r=r.dropna();
    if len(r)==0: return None
    cum=(1+r).cumprod(); tot=cum.iloc[-1]-1
    ann_r=(1+tot)**(252/len(r))-1; ann_v=r.std()*np.sqrt(252)
    dn=r[r<0].std()*np.sqrt(252)
    mdd=((cum-cum.cummax())/cum.cummax()).min()
    # t-stat on daily mean (per-period)
    tstat = r.mean()/(r.std()/np.sqrt(len(r))) if r.std()>0 else 0
    return dict(total=float(tot), ann_r=float(ann_r), ann_v=float(ann_v),
                sharpe=float(ann_r/ann_v) if ann_v>0 else 0.0,
                sortino=float(ann_r/dn) if dn>0 else 0.0, mdd=float(mdd),
                tstat=float(tstat), n=int(len(r)))

def jk_memmel(a, b):
    """JK(1981)+Memmel(2003) Sharpe 차이 검정. a,b: 같은 날짜 정렬된 일별수익 (a=필터, b=무필터).
       H0: SR_a=SR_b, H1(단측): SR_a>SR_b. per-period SR 사용."""
    df = pd.concat([a.rename('a'), b.rename('b')], axis=1).dropna()
    if len(df)<30: return None
    ra, rb = df['a'].values, df['b'].values
    n=len(df); mu1,mu2=ra.mean(),rb.mean(); s1,s2=ra.std(ddof=1),rb.std(ddof=1)
    sr1,sr2=mu1/s1,mu2/s2; rho=np.corrcoef(ra,rb)[0,1]
    V=(1/n)*(2-2*rho+0.5*(sr1**2+sr2**2-2*sr1*sr2*rho**2))
    z=(sr1-sr2)/np.sqrt(V)
    p_one=1-stats.norm.cdf(z)
    return dict(sr_filter_daily=float(sr1), sr_nofilter_daily=float(sr2),
                sr_filter_ann=float(sr1*np.sqrt(252)), sr_nofilter_ann=float(sr2*np.sqrt(252)),
                z=float(z), p_one_sided=float(p_one), rho=float(rho), n=int(n))

def year_by_year(daily):
    d=daily.copy(); d.index=pd.to_datetime(d.index); out={}
    for y,g in d.groupby(d.index.year):
        out[int(y)]=float((1+g['port']).prod()-1)
    return out

def seg_analysis(df, seg_col, min_side=1):
    """세그먼트별 델타뉴트럴 L/S: no-filter vs 정정필터(causal). 각 세그먼트값 within-segment 0.5/n."""
    res={}
    vals=[v for v in df[seg_col].dropna().unique() if str(v).strip()!='']
    for v in vals:
        sub_all=df[df[seg_col]==v]
        sub_flt=sub_all[~sub_all['pre_ca']]
        d_all=build_daily(sub_all, min_side); d_flt=build_daily(sub_flt, min_side)
        pa=perf(d_all['port']) if len(d_all)>0 else None
        pf=perf(d_flt['port']) if len(d_flt)>0 else None
        res[str(v)]=dict(n_signals=int(len(sub_all)),
                         nofilter=pa, causal_filter=pf,
                         n_days_nofilter=int(len(d_all)), n_days_filter=int(len(d_flt)))
    return res

RESULT={}
for mode in ['default','zfill6']:
    sig=pd.read_csv(OUT/mode/'signals_all.csv')
    sig=recompute_flags(sig)
    n=len(sig)
    variants={'nofilter':sig, 'lookahead':sig[~sig['pre_la']], 'causal':sig[~sig['pre_ca']]}
    daily={k:build_daily(v) for k,v in variants.items()}
    agg={}
    for k,dd in daily.items():
        agg[k]={col:perf(dd[col]) for col in ['port','long','short']}
    # 제거 vs 유지 방향조정수익률 t검정
    sig['dir']=sig['signal']*sig['avg_return']
    ttests={}
    for rk,flag in [('lookahead','pre_la'),('causal','pre_ca')]:
        rem=sig.loc[sig[flag],'dir']; kep=sig.loc[~sig[flag],'dir']
        t,p=stats.ttest_ind(rem,kep,equal_var=False)
        ttests[rk]=dict(removed_mean=float(rem.mean()), kept_mean=float(kep.mean()),
                        removed_n=int(len(rem)), kept_n=int(len(kep)),
                        t=float(t), p=float(p))
    # JK Sharpe 검정 (필터 vs 무필터)
    jk={'lookahead':jk_memmel(daily['lookahead']['port'], daily['nofilter']['port']),
        'causal':   jk_memmel(daily['causal']['port'],    daily['nofilter']['port'])}
    # 연도별
    yby={k:year_by_year(daily[k]) for k in ['nofilter','lookahead','causal']}
    # 세그먼트 (정정필터 기준)
    seg={c:seg_analysis(sig, c) for c in ['size','size3','style','sector']}
    # 제거율
    removed=dict(lookahead=dict(n=int(sig['pre_la'].sum()), pct=float(sig['pre_la'].mean()*100)),
                 causal=dict(n=int(sig['pre_ca'].sum()), pct=float(sig['pre_ca'].mean()*100)),
                 total=int(n))
    RESULT[mode]=dict(n_signals=int(n), removed=removed, aggregate=agg,
                      ttests=ttests, jk_sharpe=jk, year_by_year=yby, segments=seg)

json.dump(RESULT, open(OUT/'analysis.json','w'), ensure_ascii=False, indent=2)

# ── 콘솔 요약 ──
def pc(x): return f"{x*100:+.2f}%" if x is not None else "—"
for mode in ['default','zfill6']:
    R=RESULT[mode]; A=R['aggregate']
    print(f"\n{'='*66}\nMODE={mode}  (신호 {R['n_signals']:,})\n{'='*66}")
    print(f"{'변형':<12}{'L/S 누적':>12}{'SR':>8}{'Long':>10}{'Short':>10}")
    for k,lbl in [('nofilter','필터없음'),('lookahead','룩어헤드필터'),('causal','정정필터')]:
        p=A[k]
        print(f"{lbl:<12}{pc(p['port']['total']):>12}{p['port']['sharpe']:>8.3f}"
              f"{pc(p['long']['total']):>10}{pc(p['short']['total']):>10}")
    print(f"제거율: 룩어헤드 {R['removed']['lookahead']['n']:,}({R['removed']['lookahead']['pct']:.2f}%) · "
          f"정정 {R['removed']['causal']['n']:,}({R['removed']['causal']['pct']:.2f}%)")
    for rk in ['lookahead','causal']:
        t=R['ttests'][rk]
        print(f"제거vs유지 t검정[{rk}]: 제거 {t['removed_mean']*100:+.3f}% vs 유지 {t['kept_mean']*100:+.3f}% "
              f"(t={t['t']:.2f}, p={t['p']:.2e})")
        j=R['jk_sharpe'][rk]
        if j: print(f"JK Sharpe[{rk} vs 무필터]: SR_ann {j['sr_filter_ann']:.3f} vs {j['sr_nofilter_ann']:.3f}, "
                    f"z={j['z']:.3f}, p(단측)={j['p_one_sided']:.3f}")
    print("연도별 L/S (필터없음 / 정정필터):")
    for y in sorted(R['year_by_year']['nofilter']):
        nf=R['year_by_year']['nofilter'][y]; ca=R['year_by_year']['causal'][y]
        print(f"  {y}: {nf*100:+.1f}%  /  {ca*100:+.1f}%")

# 세그먼트 (zfill6, 정정 기준) 주요값
print(f"\n{'='*66}\n세그먼트 (MODE=zfill6, 정정필터 기준, 델타뉴트럴)\n{'='*66}")
S=RESULT['zfill6']['segments']
for c in ['size','style','sector']:
    print(f"\n[{c}]  (세그먼트: no-filter → 정정필터, 누적/샤프/t)")
    items=sorted(S[c].items(), key=lambda kv:-(kv[1]['nofilter']['total'] if kv[1]['nofilter'] else -9))
    for v,d in items:
        a=d['nofilter']; f=d['causal_filter']
        if a is None: continue
        fs=f'{pc(f["total"])}/{f["sharpe"]:.2f}/t{f["tstat"]:.2f}' if f else '—'
        print(f"  {v:<16} n={d['n_signals']:>5}  no:{pc(a['total'])}/{a['sharpe']:.2f}/t{a['tstat']:.2f}  →  flt:{fs}")
print("\n✅ analysis.json 저장")
