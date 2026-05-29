# 백테스트 수익률 과대계상 원인분석 보고서

> 뉴스 감성 기반 KRX 롱숏 전략(후속 연구)의 백테스트 수익률이 비정상적으로 높게(+640% ~ +2183%) 나온 원인을 분석하고 수정한 결과 보고서.
> 작성일: 2026-05-28

---

## 1. 요약 (한 줄 결론)

**발행시각 타임존 처리 버그(KST→UTC, −9시간)** 로 인해 장중·장후 뉴스가 대량으로 `PRE(장전)`로 오분류되었고,
`PRE` 신호는 **뉴스 당일 시가→종가**로 거래되도록 설계돼 있어 **아직 공개되지 않은 뉴스의 가격반응을 미리 먹는 룩어헤드 편향(look-ahead bias)** 이 발생했다.
이 버그를 바로잡자 누적수익률이 **+640% → +12.8%** (Raw 기준)로 정상화되었으며, 이는 작년 reference 논문의 GPT 롱숏 성과(+11.91%)와 거의 일치한다.

즉, **"수익률이 너무 극대하게 나온" 현상은 전략의 실력이 아니라 단일 데이터 버그가 원인이다.**

---

## 2. 배경

- `reference/` : 작년 연구(논문 *"Can ChatGPT Forecast Returns in the Korean Stock Market — News-Based Long-Short"*). 기준선(baseline).
- `codes/` + `output/` : 올해 후속 연구(이재혁). BigKinds 뉴스 → GPT 감성점수 → 장세션 분류 → KRX 주가 결합 → 롱숏 포트폴리오 백테스트.
- 파이프라인 산출물(`output/final_return/*.csv`)의 누적수익률이 비현실적으로 높아 원인 규명이 필요했다.

전략 거래 규칙(`compute_strategy_returns`, 0/1/3_portfolio_*.py 공통):

| market_time | 거래일 | 진입→청산 |
|---|---|---|
| **PRE** (장전, <09:00) | 당일 | **시가 → 종가** |
| IN (장중, 09:00–15:30) | 익일 | 종가 → 종가 |
| AFTER (장후, >15:30) | 익일 | 시가 → 종가 |
| DAY-OFF (휴장) | 익일 | 시가 → 종가 |

이 규칙 자체는 룩어헤드를 피하도록 설계돼 있다(뉴스 공개 이후 시점에 거래). **문제는 `market_time`을 잘못 분류한 데이터에 있었다.**

---

## 3. 근본 원인

### 3.1 타임존 버그
뉴스 발행시각 원본(`published_datetime_raw`)은 한국시간(`+09:00`)으로 보존되어 있으나, 파싱 과정에서 **UTC로 변환(−9시간)** 한 뒤 타임존을 떼어내 저장했다.

| `published_datetime_raw` (원본, KST) | 저장된 `published_datetime` | 차이 |
|---|---|---|
| 2023-12-31T23:41:34**+09:00** | 2023-12-31 **14:41:34** | −9h |
| 2023-12-31T17:29:33**+09:00** | 2023-12-31 **08:29:33** | −9h |

**버그 위치**
- `codes/news_context_dates.py` `parse_datetime_safe()` — `pd.to_datetime(raw, utc=True)` 후 `dt.tz_convert(None)` (UTC 그대로 떼어냄)
- `codes/fill_missing_dates.py` `parse_date()` — `dt.astimezone(UTC)` (UTC로 변환), tz 없는 값은 UTC로 가정

### 3.2 결과: 장세션 오분류
−9시간 때문에 실제 **장중(09:00–15:30 KST)** 뉴스는 UTC 00:00–06:30 → `<09:00` → **전부 PRE**,
실제 **장 마감 직후(15:30–18:00 KST)** 뉴스도 UTC 06:30–09:00 → **PRE** 로 분류됐다.

![장세션 분포](output/figures/02_market_time.png)

| 세션 | 버그(UTC) | 정정(KST) |
|---|---|---|
| **PRE** | 216,008 (68%) | 23,849 (8%) |
| IN | 32,833 (10%) | 95,311 (30%) |
| **AFTER** | 19,049 (6%) | 152,040 (48%) |
| DAY-OFF | 47,437 | 43,776 |

전체의 약 19만 건이 "당일 시가→종가(PRE)"로 거래돼야 할 이유 없이 그렇게 거래됐다. (추가로 28,726건은 달력 날짜 자체도 하루 어긋남)

### 3.3 룩어헤드 메커니즘 (왜 수익이 폭증하나)
장중 11시에 나온 호재 뉴스가 `PRE`로 분류되면 → **그날 09:00 시가에 매수해 종가까지 보유**한 것으로 계산된다.
즉 11시 뉴스가 일으킨 가격 상승을 09:00 시점에 "미리" 포착한 셈이라, 매 거래가 구조적으로 이익이 난다.

거래 1건당 부호수익률(감성×수익률, %)을 세션별로 보면 버그본의 PRE가 압도적이다:

| market_time | 버그본 1건당 | 정정본 1건당 |
|---|---|---|
| **PRE** | **+0.2529%** (101,391건) | +0.0159% (18,182건) |
| IN | +0.1003% | +0.0751% |
| AFTER | −0.0019% | **−0.0544%** |
| DAY-OFF | −0.0192% | −0.0239% |

정정 후 가장 큰 비중을 차지하는 AFTER(공개된 뉴스로 익일 거래)는 **음(−)** 의 수익을 보인다. 공개된 뉴스로는 초과수익이 사라진다는 합리적 결과다.

---

## 4. 수정 내용

원본 시각이 `published_datetime_raw`에 보존돼 있어 **재크롤링·GPT 재호출 없이** 다운스트림 재계산만으로 정정 가능했다.

1. **소스 수정** (향후 재실행 정상화)
   - `news_context_dates.py`: `dt.tz_convert(None)` → `dt.tz_convert("Asia/Seoul").tz_localize(None)`
   - `fill_missing_dates.py`: `astimezone(UTC)` → `astimezone(ZoneInfo("Asia/Seoul"))`, tz 없는 값은 KST로 가정
2. **정정 입력 생성** (비파괴): `codes/recompute_kst.py` — `merged_sentiment.xlsx`의 raw 시각에서 `market_time`을 KST로 재계산 → `merged_sentiment_kst.xlsx` (원본 보존)
3. **결과 재생성**: `0~3_portfolio_*.py`를 정정 입력·로컬 경로로 재실행 → `output/final_return/*.csv` 갱신 (버그본은 `output/final_return/_buggy/`에 백업)

> 참고: 코드 수정 전 원본 상태를 git으로 스냅샷 커밋(`baseline: 타임존 수정 전 원본 코드/결과 스냅샷`)하여 모든 변경을 추적 가능하게 했다.

---

## 5. 정정 결과

![누적수익 곡선](output/figures/01_cumulative.png)

![누적수익률 비교](output/figures/03_final_returns.png)

| 변형 | 버그(룩어헤드) | KST 정정 | 비고 |
|---|---|---|---|
| **Raw (필터 없음)** | +640% | **+12.78%** | Sharpe 0.46, 승률 51.7% |
| 만장일치 (no_filter) | +2183% | **−26.74%** | Sharpe −0.54 |
| 만장일치 + CAR/VOL | +1854% | **−13.04%** | Sharpe −0.24 |

- 정정 후 Raw 변형(+12.78%)은 작년 reference 논문의 GPT 롱숏 성과(**+11.91%**)와 정합 → 방법론 자체는 타당함이 교차검증됨.
- 슬롯별(Raw 정정): **OC(시가→종가) −13.6%**, **CC(종가→종가) +75.1%**. 룩어헤드의 핵심이던 OC가 정정 후 음수로 바뀜.
- "개선안"이라 믿었던 만장일치/CAR·VOL 필터 변형은 정정 후 오히려 **손실**. 기존의 우수한 성과는 전적으로 룩어헤드 편향의 산물이었다.

---

## 6. 한계 및 후속 과제

정정된 수치(+12.8%)도 **다음을 반영하지 않은 총수익(gross)** 이며, 실제 적용 시 더 낮아질 수 있다. (이번 분석의 직접 원인은 아님)

- **거래비용/슬리피지** 미반영
- **시가총액·유동성 필터 부재**: 등가중 평균이라 ±30% 상하한가에 닿는 소형주가 결과를 과대하게 끌어올림 (reference 논문은 성과가 시총에 크게 의존함을 보임)
- **상한가 시가 체결 불가**: 실제로는 매수 불가한 가격에 체결 가정
- `filtered.csv`의 사전 CAR이 최대 +1670%까지 관측 → 수정주가/극단치 점검 필요

후속으로 위 현실성 요소를 반영해 재정량화할 것을 권장한다.

---

## 7. 재현 방법

```bash
# 1) KST 정정 입력 생성 (원본 보존)
python3 codes/recompute_kst.py        # → output/merged_sentiment_kst.xlsx

# 2) 백테스트 재생성
python3 codes/0_portfolio_raw.py      # → raw_*.csv          (정정 +12.78%)
python3 codes/1_portfolio_no_filter.py
python3 codes/2_signal_filter.py      # → filtered.csv
python3 codes/3_portfolio_with_filter.py

# 3) 시각화
python3 codes/visualize.py            # → output/figures/*.png
```

검증 포인트: 재계산 후 `market_time` 분포가 PRE≈8% / IN≈30% / AFTER≈48% / DAY-OFF≈14%, Raw 누적수익률 ≈ +12.8%.
