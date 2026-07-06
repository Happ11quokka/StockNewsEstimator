"""집계 누적수익 곡선 (논문 이미지 스타일) — 재현 2개: 기본조인(docx수준) / 정정조인(현재)."""
import pandas as pd, numpy as np
from pathlib import Path
import matplotlib; matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
FIG=Path(__file__).resolve().parent/'figures_current'
def draw(csv, out):
    d=pd.read_csv(csv, parse_dates=['trade_date']).set_index('trade_date').sort_index()
    cum=lambda s:(1+s).cumprod()-1
    fig,ax=plt.subplots(figsize=(10,6.2))
    ax.plot(d.index, cum(d['long']),  color='blue',  lw=1.3, label='Long (50%)')
    ax.plot(d.index, cum(d['short']), color='red',   lw=1.3, label='Short (50%)')
    ax.plot(d.index, cum(d['port']),  color='green', lw=1.4, ls='--', label='Long+Short (Delta-Neutral)')
    ax.set_title('Delta-Neutral Portfolio Cumulative Returns', fontsize=13)
    ax.set_xlabel('Date'); ax.set_ylabel('Cumulative Return')
    ax.yaxis.set_major_formatter(PercentFormatter(1.0, decimals=0))
    ax.grid(True, color='#cccccc', alpha=0.6, lw=0.7); ax.axhline(0, color='#888', lw=0.6)
    ax.legend(loc='upper left', frameon=True, fontsize=10)
    fig.tight_layout(); fig.savefig(FIG/out, dpi=150, facecolor='white'); plt.close(fig)
    print(f"  {out}: L+S {cum(d['port']).iloc[-1]*100:+.2f}%")
draw('out/default/daily_nofilter.csv','repro_default_curve.png')
draw('out/zfill6/daily_nofilter.csv','repro_zfill6_curve.png')
