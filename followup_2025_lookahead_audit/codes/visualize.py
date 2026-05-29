"""
타임존 버그 vs KST 정정 결과 시각화
─────────────────────────────────
출력: output/figures/01_cumulative.png   (누적수익 곡선)
      output/figures/02_market_time.png  (장세션 분류 분포)
      output/figures/03_final_returns.png(최종 누적수익률 비교)
"""
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
FR   = BASE / "output" / "final_return"
BUG  = FR / "_buggy"
FIG  = BASE / "output" / "figures"
FIG.mkdir(parents=True, exist_ok=True)

# 한글 폰트 (macOS: AppleGothic)
plt.rcParams["font.family"] = ["AppleGothic", "NanumGothic", "Malgun Gothic", "sans-serif"]
plt.rcParams["axes.unicode_minus"] = False

VARIANTS = [
    ("raw_daily",                  "Raw (필터 없음)"),
    ("no_filter_daily",            "만장일치"),
    ("ls_consensus_filter_daily",  "만장일치 + CAR/VOL"),
]
RED, BLUE = "#c0392b", "#2e6da4"


def final_pct(df):
    return (df["cum_value"].iloc[-1] - 1) * 100


# ── (1) 누적수익 곡선 (log y) ────────────────────────────
fig, axes = plt.subplots(1, 3, figsize=(18, 5))
for ax, (key, title) in zip(axes, VARIANTS):
    b = pd.read_csv(BUG / f"{key}.csv", parse_dates=["trade_date"])
    c = pd.read_csv(FR  / f"{key}.csv", parse_dates=["trade_date"])
    ax.plot(b["trade_date"], b["cum_value"], color=RED,
            label=f"버그(룩어헤드)  {final_pct(b):+.0f}%")
    ax.plot(c["trade_date"], c["cum_value"], color=BLUE,
            label=f"KST 정정  {final_pct(c):+.1f}%")
    ax.set_yscale("log")
    ax.set_title(title)
    ax.set_ylabel("누적 자산배수 (log)")
    ax.legend()
    ax.grid(alpha=.3)
fig.suptitle("누적수익 곡선: 타임존 버그 vs KST 정정", fontsize=15, fontweight="bold")
fig.tight_layout()
fig.savefig(FIG / "01_cumulative.png", dpi=120)
plt.close(fig)
print("saved 01_cumulative.png")

# ── (2) 장세션(market_time) 분류 분포 ────────────────────
print("market_time 분포 로드 중 (원본 xlsx 읽기, 다소 소요)...")
orig = pd.read_excel(BASE / "output" / "merged_sentiment.xlsx",
                     usecols=["market_time"])["market_time"].value_counts()
kst  = pd.read_excel(BASE / "output" / "merged_sentiment_kst.xlsx",
                     usecols=["market_time"])["market_time"].value_counts()
order = ["PRE", "IN", "AFTER", "DAY-OFF"]
ob = [int(orig.get(k, 0)) for k in order]
kb = [int(kst.get(k, 0))  for k in order]
x, w = np.arange(len(order)), 0.38
fig, ax = plt.subplots(figsize=(8.5, 5))
ax.bar(x - w/2, ob, w, color=RED,  label="버그 (UTC 변환)")
ax.bar(x + w/2, kb, w, color=BLUE, label="KST 정정")
ax.set_xticks(x); ax.set_xticklabels(order)
ax.set_ylabel("뉴스 건수")
ax.set_title("장세션(market_time) 분류 분포: 버그 vs 정정", fontweight="bold")
ax.legend()
for i, (a, b2) in enumerate(zip(ob, kb)):
    ax.text(i - w/2, a, f"{a:,}", ha="center", va="bottom", fontsize=8)
    ax.text(i + w/2, b2, f"{b2:,}", ha="center", va="bottom", fontsize=8)
fig.tight_layout()
fig.savefig(FIG / "02_market_time.png", dpi=120)
plt.close(fig)
print("saved 02_market_time.png")

# ── (3) 최종 누적수익률 비교 (symlog) ────────────────────
labels = [t for _, t in VARIANTS]
bug_f = [final_pct(pd.read_csv(BUG / f"{k}.csv")) for k, _ in VARIANTS]
cor_f = [final_pct(pd.read_csv(FR  / f"{k}.csv")) for k, _ in VARIANTS]
x, w = np.arange(len(labels)), 0.38
fig, ax = plt.subplots(figsize=(9, 5.5))
ax.bar(x - w/2, bug_f, w, color=RED,  label="버그(룩어헤드)")
ax.bar(x + w/2, cor_f, w, color=BLUE, label="KST 정정")
ax.set_yscale("symlog")
ax.axhline(0, color="k", lw=.8)
ax.set_xticks(x); ax.set_xticklabels(labels)
ax.set_ylabel("누적수익률 % (symlog)")
ax.set_title("누적수익률 비교: 타임존 버그 vs KST 정정", fontweight="bold")
ax.legend()
for i, v in enumerate(bug_f):
    ax.text(i - w/2, v, f"{v:+.0f}%", ha="center", va="bottom", fontsize=9)
for i, v in enumerate(cor_f):
    ax.text(i + w/2, v, f"{v:+.1f}%", ha="center",
            va="bottom" if v >= 0 else "top", fontsize=9)
fig.tight_layout()
fig.savefig(FIG / "03_final_returns.png", dpi=120)
plt.close(fig)
print("saved 03_final_returns.png")

print("\n완료 → 그림 저장 위치:", FIG)
