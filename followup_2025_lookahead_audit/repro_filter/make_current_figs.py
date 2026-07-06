"""현재 코드(repro_filter zfill6, no-filter) 기준 그래프 — 템플릿(2026 정정 엔진) 스타일 매칭.
   + 2025|2026|현재 3자 세그먼트 비교 바."""
import json, numpy as np, pandas as pd
from pathlib import Path
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.ticker import FuncFormatter
for cand in ['AppleSDGothicNeo','Apple SD Gothic Neo','AppleGothic','NanumGothic']:
    if any(cand.lower() in f.name.lower() for f in fm.fontManager.ttflist):
        plt.rcParams['font.family']=cand; break
plt.rcParams['axes.unicode_minus']=False

HERE=Path(__file__).resolve().parent; OUT=HERE/'out'/'zfill6'; FIG=HERE/'figures_current'; FIG.mkdir(exist_ok=True)
sig=pd.read_csv(OUT/'signals_all.csv', parse_dates=['trade_date'])
pct=FuncFormatter(lambda v,_:f'{v*100:.0f}%')

def build_daily(df, min_side=2):
    rows=[]
    for td,g in df.groupby('trade_date'):
        L=g[g['signal']==1]; S=g[g['signal']==-1]
        if len(L)<min_side or len(S)<min_side: continue
        rows.append((td, L['avg_return'].mean(), -S['avg_return'].mean(),
                     0.5*L['avg_return'].mean()+0.5*(-S['avg_return'].mean())))
    r=pd.DataFrame(rows,columns=['trade_date','long','short','port']).set_index('trade_date').sort_index()
    return r
def cum(s): return (1+s).cumprod()-1

def style_ax(ax,title):
    ax.set_title(title,fontsize=13); ax.grid(True,color='#e6e6e6',lw=0.7); ax.set_axisbelow(True)
    for s in ['top','right']: ax.spines[s].set_visible(False)
    ax.axhline(0,color='#999',lw=0.8); ax.yaxis.set_major_formatter(pct)
    ax.set_xlabel('Date',fontsize=10); ax.tick_params(labelsize=9)

# ── 1. 현재 aggregate (Long/Short/L+S delta-neutral) ──
d=build_daily(sig)
fig,ax=plt.subplots(figsize=(9,5))
ax.plot(d.index,cum(d['long']),color='#1f6fe0',lw=1.3,label='Long (50%)')
ax.plot(d.index,cum(d['short']),color='#e02b2b',lw=1.3,label='Short (50%)')
ax.plot(d.index,cum(d['port']),color='#1a9e4b',lw=1.6,ls='--',label='Long+Short (Delta-Neutral)')
style_ax(ax,'현재 코드 — Delta-Neutral 누적수익 (L/S 최종 +13.72%)'); ax.legend(fontsize=9,loc='upper left')
fig.tight_layout(); fig.savefig(FIG/'cur_aggregate.png',dpi=155,facecolor='white'); plt.close(fig)

# ── 2. 세그먼트 누적곡선 (규모/스타일/섹터) ──
def seg_curve(col, order, title, fname, colors):
    fig,ax=plt.subplots(figsize=(9,5))
    dall=build_daily(sig)
    ax.plot(dall.index,cum(dall['port']),color='black',lw=1.4,ls='--',label='전체')
    for v,c in zip(order,colors):
        sub=sig[sig[col]==v]
        d=build_daily(sub,min_side=1)
        if len(d)<20: continue
        ax.plot(d.index,cum(d['port']),color=c,lw=1.2,label=v)
    style_ax(ax,title); ax.legend(fontsize=8.5,loc='upper left',ncol=1)
    fig.tight_layout(); fig.savefig(FIG/fname,dpi=155,facecolor='white'); plt.close(fig)

seg_curve('size',['대형주','중소형'],'현재 코드 — 규모별 누적수익 (Delta-Neutral)','cur_size.png',['#1f6fe0','#e08a1f'])
seg_curve('style',['성장주','가치주','성장주+가치주'],'현재 코드 — 스타일별 누적수익 (Delta-Neutral)','cur_style.png',['#1a9e4b','#1f6fe0','#e08a1f'])
# sector: top/bottom notable only (가독성)
sec_order=['일반서비스','화학','건설','유통','전기·전자','보험','증권','제약','운송·창고','기타금융']
seg_curve('sector',sec_order,'현재 코드 — 주요 섹터 누적수익 (Delta-Neutral)','cur_sector.png',
          plt.cm.tab10(np.linspace(0,1,len(sec_order))))

# ── 3. 2025|2026|현재 3자 세그먼트 비교 바 ──
ana=json.load(open(HERE/'out'/'analysis.json'))
S=ana['zfill6']['segments']
def cur_val(seg,v):
    d=S[seg].get(v); return d['nofilter']['total']*100 if d and d['nofilter'] else None
# (라벨, 2025논문, 2026정정, 현재키(seg,val))
rows=[
 ('화학',106.74,-1.46,('sector','화학')),('보험',62.34,5.97,('sector','보험')),
 ('건설',58.05,-1.76,('sector','건설')),('유통',32.48,19.42,('sector','유통')),
 ('전기·전자',9.54,-20.60,('sector','전기·전자')),('제약',-2.96,-8.96,('sector','제약')),
 ('증권',-8.17,-8.74,('sector','증권')),('운송·창고',-9.11,-27.07,('sector','운송·창고')),
 ('기타금융',-15.58,-21.11,('sector','기타금융')),
 ('대형주',26.13,7.62,('size','대형주')),('중소형',7.85,-10.87,('size','중소형')),
 ('성장주',58.28,22.35,('style','성장주')),('가치주',23.03,1.28,('style','가치주')),
]
labels=[r[0] for r in rows]; v25=[r[1] for r in rows]; v26=[r[2] for r in rows]
vcur=[cur_val(*r[3]) for r in rows]
y=np.arange(len(rows)); h=0.26
fig,ax=plt.subplots(figsize=(9.6,6.4))
ax.barh(y+h,v25,h,color='#c0392b',label='2025 논문')
ax.barh(y,   v26,h,color='#2c3e9e',label='2026 정정(pykrx)')
ax.barh(y-h,vcur,h,color='#1a9e4b',label='현재(이재혁 KRX)')
ax.axvline(0,color='#888',lw=0.9); ax.set_yticks(y); ax.set_yticklabels(labels,fontsize=9.5); ax.invert_yaxis()
ax.set_title('세그먼트 누적수익률 — 2025 / 2026 / 현재 (스냅샷 3점)',fontsize=13)
ax.set_xlabel('누적수익률 %',fontsize=10); ax.grid(True,axis='x',color='#eee',lw=0.7); ax.set_axisbelow(True)
for s in ['top','right']: ax.spines[s].set_visible(False)
ax.legend(fontsize=9,loc='lower right')
fig.tight_layout(); fig.savefig(FIG/'cmp_3way_segment.png',dpi=155,facecolor='white'); plt.close(fig)

# ── 4. 집계 3자 바 ──
fig,ax=plt.subplots(figsize=(6.4,3.8))
vals=[11.91,12.78,13.72]; cols=['#c0392b','#2c3e9e','#1a9e4b']; labs=['2025 논문','2026 정정','현재']
b=ax.bar(labs,vals,color=cols,width=0.6)
for bar,v in zip(b,vals): ax.text(bar.get_x()+bar.get_width()/2,v+0.3,f'+{v:.2f}%',ha='center',fontsize=11,fontweight='bold')
ax.set_title('집계 롱숏 누적수익률 — 3점 정합',fontsize=12.5); ax.set_ylim(0,16)
ax.grid(True,axis='y',color='#eee',lw=0.7); ax.set_axisbelow(True)
for s in ['top','right']: ax.spines[s].set_visible(False)
ax.yaxis.set_major_formatter(FuncFormatter(lambda v,_:f'{v:.0f}%'))
fig.tight_layout(); fig.savefig(FIG/'cmp_3way_aggregate.png',dpi=155,facecolor='white'); plt.close(fig)

print("현재 그래프 생성 완료:", FIG)
print("현재 세그먼트 no-filter 값:")
for seg in ['size','style']:
    for v,d in S[seg].items():
        if d['nofilter']: print(f"  {seg} {v}: {d['nofilter']['total']*100:+.2f}%")
