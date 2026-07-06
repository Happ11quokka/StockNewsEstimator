"""차트 생성 — 3자비교 보고서용 PNG (light surface, 직접라벨, dataviz 팔레트)."""
import json, numpy as np, pandas as pd
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm

# 한글 폰트
for cand in ['AppleSDGothicNeo','Apple SD Gothic Neo','AppleGothic','NanumGothic','Malgun Gothic']:
    if any(cand.lower() in f.name.lower() for f in fm.fontManager.ttflist):
        plt.rcParams['font.family']=cand; break
plt.rcParams['axes.unicode_minus']=False

HERE=Path(__file__).resolve().parent; OUT=HERE/'out'; FIG=HERE/'figures'; FIG.mkdir(exist_ok=True)
SURF='#fcfcfb'; INK='#0b0b0b'; INK2='#52514e'; MUT='#898781'; GRID='#e1e0d9'
BLUE='#2a78d6'; ORANGE='#eb6834'; VIOLET='#4a3aa7'; AQUA='#1baf7a'; RED='#e34948'; GRAY='#b9b8b2'

ana=json.load(open(OUT/'analysis.json'))
meta={m:json.load(open(OUT/m/'engine_meta.json')) for m in ['default','zfill6']}
def T(mode,var,leg='port'): return ana[mode]['aggregate'][var][leg]['total']*100
def SR(mode,var,leg='port'): return ana[mode]['aggregate'][var][leg]['sharpe']

def style_ax(ax, title=None, ylabel=None):
    ax.set_facecolor(SURF)
    for s in ['top','right']: ax.spines[s].set_visible(False)
    for s in ['left','bottom']: ax.spines[s].set_color('#c3c2b7')
    ax.tick_params(colors=MUT, labelsize=9)
    ax.yaxis.grid(True, color=GRID, lw=0.8); ax.set_axisbelow(True)
    if title: ax.set_title(title, color=INK, fontsize=12.5, fontweight='bold', pad=12, loc='left')
    if ylabel: ax.set_ylabel(ylabel, color=INK2, fontsize=10)

def barlabels(ax, bars, vals, fmt='{:+.1f}%', dy=0.6, fs=9.5, color=None):
    for b,v in zip(bars,vals):
        ax.text(b.get_x()+b.get_width()/2, v+(dy if v>=0 else -dy), fmt.format(v),
                ha='center', va='bottom' if v>=0 else 'top', fontsize=fs,
                color=color or INK, fontweight='bold')

def save(fig,name):
    fig.patch.set_facecolor(SURF); fig.tight_layout()
    fig.savefig(FIG/name, dpi=160, facecolor=SURF, bbox_inches='tight'); plt.close(fig)
    print('  saved', name)

# ── FIG 1: 3자 집계 헤드라인 ────────────────────────────────────
fig,ax=plt.subplots(figsize=(8.6,4.6))
labels=['논문\n(Park·Lim·Kang)','이재혁 docx\n필터없음','이재혁 docx\n필터적용',
        '재현·정정조인\n필터없음','재현·정정조인\n정정필터']
vals=[11.91, 31.56, 40.95, T('zfill6','nofilter'), T('zfill6','causal')]
cols=[VIOLET, ORANGE, ORANGE, GRAY, BLUE]
alphas=[1,0.55,1,0.7,1]
bars=ax.bar(range(5), vals, color=cols, width=0.62)
for b,a in zip(bars,alphas): b.set_alpha(a)
barlabels(ax,bars,vals)
ax.axhline(11.91, color=VIOLET, lw=1.1, ls='--', alpha=0.6)
ax.text(4.45, 12.6, '논문 +11.91%', color=VIOLET, fontsize=8.5, ha='right', va='bottom')
style_ax(ax,'집계 롱숏 누적수익률 — 3자 비교','누적수익률')
ax.set_xticks(range(5)); ax.set_xticklabels(labels, fontsize=8.6, color=INK2)
ax.set_ylim(0,46)
save(fig,'fig1_3way_aggregate.png')

# ── FIG 2: 통제 2×3 그리드 (조인 × 변형) ────────────────────────
fig,ax=plt.subplots(figsize=(8.8,4.8))
variants=['필터없음','룩어헤드필터','정정(causal)필터']
vkey=['nofilter','lookahead','causal']
x=np.arange(3); w=0.38
d=[T('default',k) for k in vkey]; z=[T('zfill6',k) for k in vkey]
b1=ax.bar(x-w/2, d, w, color=ORANGE, label='default 조인 (저자·유실 24%)')
b2=ax.bar(x+w/2, z, w, color=AQUA, label='zfill6 조인 (정정·유실 0%)')
barlabels(ax,b1,d,fs=9); barlabels(ax,b2,z,fs=9)
ax.axhline(11.91,color=VIOLET,lw=1.1,ls='--',alpha=0.6); ax.text(2.5,12.4,'논문 +11.91%',color=VIOLET,fontsize=8.3,ha='right')
style_ax(ax,'통제실험 — 조인(가로) × 필터변형','누적수익률')
ax.set_xticks(x); ax.set_xticklabels(variants,fontsize=10,color=INK2)
ax.set_ylim(0,46); ax.legend(frameon=False,fontsize=9,loc='upper left')
save(fig,'fig2_decomp_grid.png')

# ── FIG 3: 룩어헤드 효과 격리 (dumbbell) ────────────────────────
fig,ax=plt.subplots(figsize=(8.0,3.6))
rows=[('default 조인', T('default','lookahead'), T('default','causal')),
      ('zfill6 조인',  T('zfill6','lookahead'),  T('zfill6','causal'))]
for i,(lab,la,ca) in enumerate(rows):
    ax.plot([la,ca],[i,i], color=MUT, lw=2, zorder=1)
    ax.scatter([la],[i], s=150, color=ORANGE, zorder=2, label='룩어헤드 rank' if i==0 else None)
    ax.scatter([ca],[i], s=150, color=BLUE, zorder=2, label='정정 causal rank' if i==0 else None)
    ax.text(la, i+0.16, f'{la:+.2f}%', color=ORANGE, fontsize=9, ha='center', fontweight='bold')
    ax.text(ca, i-0.24, f'{ca:+.2f}%', color=BLUE, fontsize=9, ha='center', fontweight='bold')
    ax.text(min(la,ca)-0.6, i, f'Δ={ca-la:+.2f}%p', color=INK2, fontsize=8.6, ha='right', va='center')
ax.set_yticks([0,1]); ax.set_yticklabels([r[0] for r in rows], fontsize=10, color=INK2)
style_ax(ax,'룩어헤드 rank → causal rank 정정 효과 (거의 0)','')
ax.set_xlabel('필터 후 L/S 누적수익률', color=INK2, fontsize=10)
ax.set_ylim(-0.6,1.6); ax.legend(frameon=False,fontsize=9,loc='lower right')
ax.set_xlim(23,44)
save(fig,'fig3_lookahead_isolation.png')

# ── FIG 4: 누적수익 곡선 (zfill6) ───────────────────────────────
fig,ax=plt.subplots(figsize=(9.0,4.6))
for var,c,lab in [('nofilter',GRAY,'필터없음'),('lookahead',ORANGE,'룩어헤드필터'),('causal',BLUE,'정정필터')]:
    dd=pd.read_csv(OUT/'zfill6'/f'daily_{var}.csv', parse_dates=['trade_date']).set_index('trade_date')
    cum=(1+dd['port']).cumprod()
    ax.plot(cum.index, (cum-1)*100, color=c, lw=2.0, label=lab)
    ax.text(cum.index[-1], (cum.iloc[-1]-1)*100, f' {(cum.iloc[-1]-1)*100:+.1f}%', color=c, fontsize=9.5, fontweight='bold', va='center')
style_ax(ax,'누적수익 곡선 (정정조인 zfill6)','누적수익률')
ax.legend(frameon=False,fontsize=9.5,loc='upper left'); ax.axhline(0,color='#c3c2b7',lw=0.8)
save(fig,'fig4_cumulative.png')

# ── FIG 5: 제거 vs 유지 방향조정수익률 ──────────────────────────
fig,ax=plt.subplots(figsize=(7.4,4.0))
tt=ana['zfill6']['ttests']['causal']
vals=[tt['removed_mean']*100, tt['kept_mean']*100]
bars=ax.bar(['제거 신호\n(선반영 판정)','유지 신호'], vals, color=[RED,BLUE], width=0.5)
for b,v in zip(bars,vals):
    ax.text(b.get_x()+b.get_width()/2, v+(0.01 if v>=0 else -0.01), f'{v:+.3f}%',
            ha='center', va='bottom' if v>=0 else 'top', fontsize=11, fontweight='bold', color=INK)
style_ax(ax,'제거 vs 유지 신호 — 방향조정 수익률 (정정필터)','평균 방향조정수익률')
ax.axhline(0,color='#c3c2b7',lw=0.8)
ax.text(0.5,0.92,f"t={tt['t']:.2f},  p={tt['p']:.1e}\n(제거 n={tt['removed_n']:,} · 유지 n={tt['kept_n']:,})",
        transform=ax.transAxes, ha='center', va='top', fontsize=9, color=INK2)
ax.set_ylim(min(vals)*1.5, max(vals)*1.8)
save(fig,'fig5_removed_kept.png')

# ── FIG 6: 유의성 (JK Sharpe, 4셀) ──────────────────────────────
fig,ax=plt.subplots(figsize=(8.4,4.2))
cells=[('default·룩어헤드','default','lookahead'),('default·정정','default','causal'),
       ('zfill6·룩어헤드','zfill6','lookahead'),('zfill6·정정','zfill6','causal')]
zs=[ana[m]['jk_sharpe'][r]['z'] for _,m,r in cells]
ps=[ana[m]['jk_sharpe'][r]['p_one_sided'] for _,m,r in cells]
cols=[ORANGE if 'default' in c[1] else AQUA for c in cells]
bars=ax.bar(range(4), zs, color=cols, width=0.6)
for b,z,p in zip(bars,zs,ps):
    ax.text(b.get_x()+b.get_width()/2, z+0.05, f'z={z:.2f}\np={p:.3f}', ha='center', va='bottom', fontsize=9, fontweight='bold', color=INK)
ax.axhline(1.645,color=RED,lw=1.2,ls='--'); ax.text(3.5,1.7,'p=0.05 (z=1.645)',color=RED,fontsize=8.5,ha='right')
ax.axhline(1.28,color=MUT,lw=1.0,ls=':'); ax.text(3.5,1.31,'p=0.10',color=MUT,fontsize=8,ha='right')
style_ax(ax,'Sharpe 개선 유의성 (JK·Memmel, 필터 vs 무필터, 단측)','z 통계량')
ax.set_xticks(range(4)); ax.set_xticklabels([c[0] for c in cells], fontsize=9, color=INK2)
ax.set_ylim(0,4.0)
save(fig,'fig6_significance.png')

# ── FIG 7: 규모·스타일 세그먼트 (no vs 정정필터) ────────────────
fig,axes=plt.subplots(1,2,figsize=(10.4,4.3))
def seg_panel(ax,seg,order,title):
    S=ana['zfill6']['segments'][seg]; order=[o for o in order if o in S]
    x=np.arange(len(order)); w=0.38
    no=[S[o]['nofilter']['total']*100 for o in order]
    fl=[S[o]['causal_filter']['total']*100 if S[o]['causal_filter'] else 0 for o in order]
    tl=[S[o]['causal_filter']['tstat'] if S[o]['causal_filter'] else 0 for o in order]
    b1=ax.bar(x-w/2,no,w,color=GRAY,label='필터없음')
    b2=ax.bar(x+w/2,fl,w,color=BLUE,label='정정필터')
    for xi,v,t in zip(x,fl,tl):
        mark='★' if abs(t)>=1.96 else ('†' if abs(t)>=1.645 else '')
        ax.text(xi+w/2, v+(1 if v>=0 else -1), f'{v:+.0f}{mark}', ha='center', va='bottom' if v>=0 else 'top', fontsize=8.5, color=INK, fontweight='bold')
    for xi,v in zip(x,no):
        ax.text(xi-w/2, v+(1 if v>=0 else -1), f'{v:+.0f}', ha='center', va='bottom' if v>=0 else 'top', fontsize=8, color=INK2)
    style_ax(ax,title,'누적수익률' if seg=='size' else '')
    ax.set_xticks(x); ax.set_xticklabels(order, fontsize=9.5, color=INK2)
    ax.axhline(0,color='#c3c2b7',lw=0.8); ax.legend(frameon=False,fontsize=8.5,loc='upper right')
seg_panel(axes[0],'size',['대형주','중소형'],'규모별 (★p<.05 †p<.10)')
seg_panel(axes[1],'style',['성장주','가치주','성장주+가치주'],'스타일별')
save(fig,'fig7_segment_size_style.png')

# ── FIG 8: 섹터 발산 (논문 vs 재현 정정필터) ────────────────────
paper_sec={'화학':106.74,'섬유·의류':69.94,'보험':62.34,'건설':58.05,'유통':32.48,
           '전기·전자':9.54,'제약':-2.96,'증권':-8.17,'운송·창고':-9.11}
S=ana['zfill6']['segments']['sector']
order=[s for s in paper_sec if s in S]
fig,ax=plt.subplots(figsize=(9.4,5.0))
y=np.arange(len(order)); h=0.38
pv=[paper_sec[s] for s in order]
mv=[S[s]['causal_filter']['total']*100 if S[s]['causal_filter'] else 0 for s in order]
ax.barh(y+h/2,pv,h,color=VIOLET,label='논문 (FnGuide KOSPI+KOSDAQ 2025)')
ax.barh(y-h/2,mv,h,color=BLUE,label='재현·정정필터 (이재혁 KOSPI 2026)')
for yi,v in zip(y,pv): ax.text(v+(2 if v>=0 else -2),yi+h/2,f'{v:+.0f}',va='center',ha='left' if v>=0 else 'right',fontsize=8,color=VIOLET)
for yi,v in zip(y,mv): ax.text(v+(2 if v>=0 else -2),yi-h/2,f'{v:+.0f}',va='center',ha='left' if v>=0 else 'right',fontsize=8,color=BLUE)
style_ax(ax,'섹터 알파는 스냅샷·유니버스에 불안정 — 논문 vs 재현','')
ax.set_yticks(y); ax.set_yticklabels(order,fontsize=9.5,color=INK2); ax.invert_yaxis()
ax.axvline(0,color='#c3c2b7',lw=0.8); ax.set_xlabel('누적수익률',color=INK2,fontsize=10)
ax.legend(frameon=False,fontsize=8.8,loc='lower right')
save(fig,'fig8_segment_sector.png')

# ── FIG 9: 연도별 (default, docx 대조) ──────────────────────────
fig,ax=plt.subplots(figsize=(8.6,4.2))
yby=ana['default']['year_by_year']; years=sorted(yby['nofilter'])
x=np.arange(len(years)); w=0.38
no=[yby['nofilter'][y]*100 for y in years]; ca=[yby['causal'][y]*100 for y in years]
b1=ax.bar(x-w/2,no,w,color=GRAY,label='필터없음'); b2=ax.bar(x+w/2,ca,w,color=BLUE,label='정정필터')
barlabels(ax,b1,no,fs=8.4,dy=0.25,color=INK2); barlabels(ax,b2,ca,fs=8.4,dy=0.25)
style_ax(ax,'연도별 L/S (default 조인, docx 대조)','수익률')
ax.set_xticks(x); ax.set_xticklabels(years,fontsize=10,color=INK2); ax.axhline(0,color='#c3c2b7',lw=0.8)
ax.legend(frameon=False,fontsize=9,loc='upper left')
save(fig,'fig9_year_by_year.png')

print('\n✅ 모든 차트 생성 완료:', FIG)
