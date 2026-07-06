"""2025 논문 vs 현재 2자 비교 바 (메인 비교용). 3자 발산 바는 문제 섹션에서 재사용."""
import json, numpy as np
from pathlib import Path
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib import font_manager as fm
from matplotlib.ticker import FuncFormatter
for c in ['AppleSDGothicNeo','Apple SD Gothic Neo','AppleGothic','NanumGothic']:
    if any(c.lower() in f.name.lower() for f in fm.fontManager.ttflist): plt.rcParams['font.family']=c; break
plt.rcParams['axes.unicode_minus']=False
HERE=Path(__file__).resolve().parent; FIG=HERE/'figures_current'
ana=json.load(open(HERE/'out'/'analysis.json')); S=ana['zfill6']['segments']
RED='#c0392b'; GREEN='#1a9e4b'
def cur(seg,v):
    d=S[seg].get(v); return d['nofilter']['total']*100 if d and d['nofilter'] else None

# ── 집계 2자 ──
fig,ax=plt.subplots(figsize=(5.6,3.7))
vals=[11.91,13.72]; b=ax.bar(['2025 논문','현재'],vals,color=[RED,GREEN],width=0.55)
for bar,v in zip(b,vals): ax.text(bar.get_x()+bar.get_width()/2,v+0.3,f'+{v:.2f}%',ha='center',fontsize=12,fontweight='bold')
ax.set_title('집계 롱숏 누적수익률 — 2025 vs 현재',fontsize=12.5); ax.set_ylim(0,16)
ax.grid(True,axis='y',color='#eee',lw=0.7); ax.set_axisbelow(True)
for s in ['top','right']: ax.spines[s].set_visible(False)
ax.yaxis.set_major_formatter(FuncFormatter(lambda v,_:f'{v:.0f}%'))
ax.axhline(12.78,color='#2c3e9e',lw=1,ls=':'); ax.text(1.45,12.9,'2026 정정 +12.78%',color='#2c3e9e',fontsize=8,ha='right')
fig.tight_layout(); fig.savefig(FIG/'cmp_2way_aggregate.png',dpi=155,facecolor='white'); plt.close(fig)

# ── 세그먼트 2자 (2025 vs 현재) ──
rows=[('화학',106.74,('sector','화학')),('보험',62.34,('sector','보험')),('건설',58.05,('sector','건설')),
 ('유통',32.48,('sector','유통')),('전기·전자',9.54,('sector','전기·전자')),('제약',-2.96,('sector','제약')),
 ('증권',-8.17,('sector','증권')),('운송·창고',-9.11,('sector','운송·창고')),('기타금융',-15.58,('sector','기타금융')),
 ('대형주',26.13,('size','대형주')),('중소형',7.85,('size','중소형')),
 ('성장주',58.28,('style','성장주')),('가치주',23.03,('style','가치주'))]
labels=[r[0] for r in rows]; v25=[r[1] for r in rows]; vcur=[cur(*r[2]) for r in rows]
y=np.arange(len(rows)); h=0.38
fig,ax=plt.subplots(figsize=(9.2,6.2))
ax.barh(y+h/2,v25,h,color=RED,label='2025 논문')
ax.barh(y-h/2,vcur,h,color=GREEN,label='현재 (이재혁 KRX)')
for yi,v in zip(y,v25): ax.text(v+(2 if v>=0 else -2),yi+h/2,f'{v:+.0f}',va='center',ha='left' if v>=0 else 'right',fontsize=8,color=RED)
for yi,v in zip(y,vcur): ax.text(v+(2 if v>=0 else -2),yi-h/2,f'{v:+.0f}',va='center',ha='left' if v>=0 else 'right',fontsize=8,color=GREEN)
ax.axvline(0,color='#888',lw=0.9); ax.set_yticks(y); ax.set_yticklabels(labels,fontsize=9.5); ax.invert_yaxis()
ax.set_title('세그먼트 누적수익률 — 2025 논문 vs 현재',fontsize=13)
ax.set_xlabel('누적수익률 %',fontsize=10); ax.grid(True,axis='x',color='#eee',lw=0.7); ax.set_axisbelow(True)
for s in ['top','right']: ax.spines[s].set_visible(False)
ax.legend(fontsize=9,loc='lower right')
fig.tight_layout(); fig.savefig(FIG/'cmp_2way_segment.png',dpi=155,facecolor='white'); plt.close(fig)
print("2자 비교 그래프 생성:", FIG)
