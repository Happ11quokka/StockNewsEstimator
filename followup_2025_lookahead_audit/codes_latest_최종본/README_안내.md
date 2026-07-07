# 최종 정정 코드 — 선반영(Pre-emption) 필터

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
3. **ISIN 조인 정정 완료**: 최종 백테스트 `0_nofilter.py`, `1_filter.py`, `nofilter.py`는 뉴스 `matched_isin`과 주가 `isin`을 모두 6자리 KRX 코드로 정규화한다. CSV dtype 추론으로 `005930`/`5930`이 불일치하던 조인 누락을 방지한다.
4. **look-ahead 정정 완료**: `1_filter.py`는 전표본 `.rank(axis=0, pct=True)`를 causal expanding rolling rank(과거+현재만 사용)로 교체했다. 비교·재현용 원본은 `1_filter_lookahead_orig.py`로 보존한다.
5. `1_filter.py`는 단일거래 수익률을 **≤100%로 캡**(122줄), `0_nofilter.py`는 캡 없음 → 두 스크립트의 "필터없음" 기준선이 서로 다름.

## 완전 재현에 필요한 것
이재혁의 `krx_all_markets_2021_2025.csv`(1,003종목·market_cap) + `merged_sentiment_kst.csv`.

실행 명령과 경로 설정 방법은 상위 [`../README.md`](../README.md)의
**최종 선반영 필터 코드 실행** 절을 참고한다.
