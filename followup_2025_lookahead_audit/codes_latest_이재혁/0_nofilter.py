"""
GPT 뉴스 감성 기반 롱-숏 전략 v2
수정사항:
  1. 롱/숏 각각 2종목 이상인 날만 포트폴리오 구성
  2. 익일 → 다음 거래일 (주말/공휴일 건너뜀)
  3. 롱:숏 = 5:5 자금중립 (각 0.5 동일비중)
"""

import pandas as pd
import numpy as np
import warnings
from isin_utils import normalize_krx_code
warnings.filterwarnings('ignore')

# ─────────────────────────────────────────
# 1. 데이터 로드
# ─────────────────────────────────────────
print("데이터 로딩 중...")
news  = pd.read_csv('/Users/tigon2/Downloads/비즈랩/data/final_data/merged_sentiment_kst.csv')
price = pd.read_csv('/Users/tigon2/Downloads/비즈랩/data/final_data/krx_all_markets_2021_2025.csv')

news['matched_isin'] = normalize_krx_code(news['matched_isin'])
price['isin']        = normalize_krx_code(price['isin'])
news['published_date'] = pd.to_datetime(news['published_date'])
price['date']          = pd.to_datetime(price['date'])
price = price.sort_values(['isin', 'date']).reset_index(drop=True)

# ─────────────────────────────────────────
# 2. 다음 거래일 매핑 (주말/공휴일 건너뜀)
# ─────────────────────────────────────────
trading_days = sorted(price['date'].unique())
td_set       = set(trading_days)
td_list      = trading_days  # sorted list

def next_trading_day(date):
    """date 이후 첫 번째 거래일 반환"""
    for d in td_list:
        if d > date:
            return d
    return None

# 전체 날짜 범위에 대해 사전 생성 (속도)
all_dates = pd.date_range(price['date'].min(), price['date'].max())
next_td_map = {d: next_trading_day(d) for d in all_dates}

# ─────────────────────────────────────────
# 3. 주가 인덱스 생성 (isin+date → open/close)
# ─────────────────────────────────────────
price_idx = price.set_index(['isin', 'date'])[['open', 'close']]

# ─────────────────────────────────────────
# 4. 뉴스 전처리: 일별 종목 감성 집계
# ─────────────────────────────────────────
news = news[news['gpt_sentiment'] != 0].copy()

# 하루에 동일 기업 뉴스 여러 건 → 평균, market_time은 우선순위 높은 것
time_priority = {'PRE': 0, 'IN': 1, 'AFTER': 2, 'DAY-OFF': 3}
news['time_rank'] = news['market_time'].map(time_priority)
news_daily = (
    news.sort_values('time_rank')
    .groupby(['published_date', 'matched_isin'])
    .agg(
        gpt_sentiment=('gpt_sentiment', 'mean'),
        market_time=('market_time', 'first')   # 가장 빠른 market_time
    )
    .reset_index()
)
# 감성 부호 결정 (평균값 기준)
news_daily['signal'] = np.sign(news_daily['gpt_sentiment']).astype(int)
news_daily = news_daily[news_daily['signal'] != 0]

print(f"일별 종목 감성 신호 수: {len(news_daily):,}건")

# ─────────────────────────────────────────
# 5. 매매 시점별 수익률 계산
# ─────────────────────────────────────────
def get_entry_exit(isin, pub_date, market_time):
    """
    논문 매매 규칙 (다음 거래일 기준):
      PRE     : 당일 시가 → 당일 종가
      IN      : 당일 종가 → 다음 거래일 종가
      AFTER   : 다음 거래일 시가 → 다음 거래일 종가
      DAY-OFF : 다음 거래일 시가 → 다음 거래일 종가
    반환: (entry_price, exit_price) or (None, None)
    """
    nxt = next_td_map.get(pub_date)

    try:
        if market_time == 'PRE':
            row = price_idx.loc[(isin, pub_date)]
            entry, exit_ = row['open'], row['close']
        elif market_time == 'IN':
            row_today = price_idx.loc[(isin, pub_date)]
            if nxt is None:
                return None, None
            row_next = price_idx.loc[(isin, nxt)]
            entry, exit_ = row_today['close'], row_next['close']
        else:  # AFTER, DAY-OFF
            if nxt is None:
                return None, None
            row_next = price_idx.loc[(isin, nxt)]
            entry, exit_ = row_next['open'], row_next['close']
    except KeyError:
        return None, None

    if entry is None or entry == 0:
        return None, None
    return float(entry), float(exit_)

print("수익률 계산 중...")
entries, exits = zip(*[
    get_entry_exit(row.matched_isin, row.published_date, row.market_time)
    for row in news_daily.itertuples()
])
news_daily['entry'] = entries
news_daily['exit']  = exits
news_daily = news_daily.dropna(subset=['entry', 'exit'])
news_daily['raw_return'] = (news_daily['exit'] - news_daily['entry']) / news_daily['entry']

# 매매 실행 날짜 (포트폴리오 귀속 거래일)
def get_trade_date(pub_date, market_time):
    if market_time == 'PRE':
        return pub_date if pub_date in td_set else next_td_map.get(pub_date)
    else:
        return next_td_map.get(pub_date)

news_daily['trade_date'] = [
    get_trade_date(row.published_date, row.market_time)
    for row in news_daily.itertuples()
]
news_daily = news_daily.dropna(subset=['trade_date'])

print(f"유효 신호: {len(news_daily):,}건")

# ─────────────────────────────────────────
# 6. 포트폴리오 구성: 5:5 자금중립, 각 측 2종목 이상
# ─────────────────────────────────────────
portfolio_returns = []

for trade_date, group in news_daily.groupby('trade_date'):
    longs  = group[group['signal'] ==  1]
    shorts = group[group['signal'] == -1]

    # 조건: 각 측 2종목 이상
    if len(longs) < 2 or len(shorts) < 2:
        continue

    # 동일비중: 롱 각 종목 = 0.5/N_long, 숏 각 종목 = 0.5/N_short
    long_ret  =  longs['raw_return'].mean()   # 동일비중 평균 × 0.5 → 최종 롱 수익
    short_ret = -shorts['raw_return'].mean()  # 숏은 수익 반전 × 0.5

    # 자금중립 포트폴리오 수익 = (롱 0.5 + 숏 0.5) 합산
    port_ret = 0.5 * long_ret + 0.5 * short_ret

    portfolio_returns.append({
        'trade_date':  trade_date,
        'port_return': port_ret,
        'long_return': long_ret,
        'short_return': short_ret,
        'n_long':  len(longs),
        'n_short': len(shorts),
    })

result = pd.DataFrame(portfolio_returns).set_index('trade_date').sort_index()
print(f"\n포트폴리오 구성 거래일 수: {len(result):,}일")
print(f"제외된 거래일 (2종목 미만): {len(news_daily['trade_date'].unique()) - len(result):,}일")

# ─────────────────────────────────────────
# 7. 성과 지표
# ─────────────────────────────────────────
def performance_stats(returns, name='전략', freq=252):
    r = returns.dropna()
    cum = (1 + r).cumprod()
    total  = cum.iloc[-1] - 1
    ann_r  = (1 + total) ** (freq / len(r)) - 1
    ann_v  = r.std() * np.sqrt(freq)
    sharpe = ann_r / ann_v if ann_v > 0 else 0
    down   = r[r < 0].std() * np.sqrt(freq)
    sortino = ann_r / down if down > 0 else 0
    mdd    = ((cum - cum.cummax()) / cum.cummax()).min()

    print(f"\n{'='*48}")
    print(f"  {name}")
    print(f"{'='*48}")
    print(f"  최종 누적 수익률 : {total*100:>8.2f}%")
    print(f"  연율화 수익률    : {ann_r*100:>8.2f}%")
    print(f"  연율화 변동성    : {ann_v*100:>8.2f}%")
    print(f"  샤프 비율        : {sharpe:>8.3f}")
    print(f"  소르티노 비율    : {sortino:>8.3f}")
    print(f"  최대 낙폭(MDD)   : {mdd*100:>8.2f}%")
    print(f"  왜도             : {r.skew():>8.3f}")
    print(f"  첨도             : {r.kurt():>8.3f}")
    print(f"  거래일 수        : {len(r):>8,}일")
    return {'total': total, 'ann_r': ann_r, 'ann_v': ann_v,
            'sharpe': sharpe, 'sortino': sortino, 'mdd': mdd, 'cum': cum}

print("\n\n📊 전체 전략 성과")
s_ls = performance_stats(result['port_return'],  'GPT LongShort (전체)')
s_l  = performance_stats(result['long_return'],  'GPT Long     (전체)')
s_s  = performance_stats(result['short_return'], 'GPT Short    (전체)')

# ─────────────────────────────────────────
# 8. 결과 저장
# ─────────────────────────────────────────
result.to_csv('/Users/tigon2/Downloads/비즈랩/daily_returns_v2.csv')

cum_df = pd.DataFrame({
    'LongShort': s_ls['cum'],
    'Long':      s_l['cum'],
    'Short':     s_s['cum'],
})
cum_df.to_csv('/Users/tigon2/Downloads/비즈랩/cumulative_returns_v2.csv')
print("\n✅ 저장 완료: daily_returns_v2.csv / cumulative_returns_v2.csv")
