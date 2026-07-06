# 이재혁 최신 코드 — 선반영(Pre-emption) 필터 최종보고서 기준

> 저장일: 2026-07-03 · 출처: `codes.zip`(이재혁 제공, 원본은 `_원본_codes.zip`)
> 대응 보고서: `../최종보고서_선반영필터_이재혁_2022020237.docx`

## 이 폴더가 무엇인가
2025 논문(Park·Lim·Kang) → 후속 룩어헤드 감사 이후, **이재혁이 "선반영(pre-emption) 필터"로 확장한 최종본**의 전체 코드다.
저장소 최상위의 커밋된 `../codes/`(세그먼트 분석·정정 엔진)와는 **다른 갈래**이며, 이쪽이 docx 최종보고서(+31.56% / +40.95%)를 생성한 코드다.

## 핵심 스크립트
- `0_nofilter.py` — 필터 없는 GPT 롱숏(델타뉴트럴 0.5/n). 거래 규칙: PRE 당일 시가→종가 / IN 뉴스일 종가→익일 종가 / AFTER·DAY-OFF 익일 시가→종가.
- `1_filter.py` — 선반영 필터(뉴스조정 SCAR + 로그거래량 z, AND, 80th pct). 필터 전후 성과 비교 산출.
- 그 외: `recompute_kst.py`(KST 정정), `sentiment.py`, `merge_sentiment.py`, `news_context*.py`, `company_isin.py`, `pre:in:after:dayoff.py`.

## ⚠️ 실행/재현 주의 (2026-07-03 검증)
1. **입력 경로가 이재혁 머신 고정**: `/Users/tigon2/Downloads/비즈랩/data/final_data/{merged_sentiment_kst.csv, krx_all_markets_2021_2025.csv}`. 로컬 실행 시 경로 수정 필요.
2. **데이터 미포함**: zip엔 코드만 있음. 보고서 숫자는 그의 **KRX 파일(1,003종목·`market_cap` 포함, 1,259,886행)** 에 의존. 우리 커밋 KRX(947종목·market_cap 없음)로는 재현 불가.
   - `1_filter.py`는 `market_cap` 컬럼을 요구 → 우리 KRX(`open,high,low,close,volume`)로는 그대로 실행 불가.
3. **엔진은 정상·룩어헤드-세이프**: `0_nofilter.py`를 우리 데이터로 실행 시 L/S **+7.95%**(보고서 +31.56% 아님). 엔진은 같고, 차이는 **KRX 스냅샷/유니버스 + dedup 방식**(market_time 축약). 절대수익률이 스냅샷에 극도로 민감함을 재확인.
4. **보고서 주장과 코드 불일치 (미해결)**: 보고서는 *"SCAR 분위수에 Expanding Rolling Rank 적용 → look-ahead 완전 제거"* 라고 명시하나, `1_filter.py` **252번째 줄**은 `.rank(axis=0, pct=True)` = **전체표본(미래 포함) rank** = look-ahead. 필터 성과 개선(+7~9%p)이 부분적으로 미래참조 산물일 수 있음 → **이재혁 확인 필요**(최종 버전이 맞는지, expanding 버전이 따로 있는지).
5. `1_filter.py`는 단일거래 수익률을 **≤100%로 캡**(122줄), `0_nofilter.py`는 캡 없음 → 두 스크립트의 "필터없음" 기준선이 서로 다름.

## 완전 재현에 필요한 것
이재혁의 `krx_all_markets_2021_2025.csv`(1,003종목·market_cap) + `merged_sentiment_kst.csv`.
