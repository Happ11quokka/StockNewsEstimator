# 3자 비교 재현 — GPT 감성 롱숏 / 룩어헤드 정정 선반영필터

작성일: 2026-07-06 · 브랜치: `filter-lookahead-3way-repro`

## 배경

이재혁의 **선반영(Pre-emption) 필터** 최종보고서(docx)는 GPT-4.1 Nano 감성 롱숏에
"가격채널(뉴스조정 SCAR) + 거래량채널(로그거래량 z) AND 필터"를 적용해
필터없음 **+31.56%**(Sharpe 0.733) → 필터 **+40.95%**(Sharpe 0.915)로 개선되었다고 주장한다.

보고서는 *"SCAR 분위수에 Expanding Rolling Rank를 적용해 look-ahead bias를 완전히 제거했다"*
고 명시하지만, 실제 배포 코드(`codes_latest_최종본/1_filter.py` 252줄)는
`.rank(axis=0, pct=True)` = **전표본(미래 포함) rank** = look-ahead 를 사용했다.
사용자는 이 부분을 **causal expanding rolling rank**(Fenwick tree, 과거+현재만)로 정정한
`1_filter_수정.py`를 가져왔고, 이를 정식 코드로 반영했다(원본은 `1_filter_lookahead_orig.py`로 백업).

`data.zip`에 저자 실제 입력이 모두 있어 **완전 재현 가능**:
- `krx_all_markets_2021_2025.csv` — 1,003종목 KOSPI, `market_cap`·`volume` 포함, 1,159,886행, 2021-01-04~2025-12-30
- `merged_sentiment_kst.csv` — KST 정정 감성, 316,853행, `matched_isin`·`gpt_sentiment`·`market_time`

## 목표

실제 코드×실제 데이터로 선반영필터 연구를 그대로 재현하고,
**보고된 필터 개선(+9.4%p) 중 얼마가 룩어헤드 인공물이었는지**를 정량화한다.
정정 엔진 기준 세그먼트(규모·스타일·섹터) 분해를 더해 baseline 논문과 3자 대조하고,
자체완결형 한국어 HTML 보고서로 산출한다.

## 3자

| | 주체 | 핵심 수치 | 성격 |
|---|---|---|---|
| ① | 기존 연구 (Park·Lim·Kang 2025) | 집계 델타뉴트럴 +11.91%, 섹터 화학+106/대형+26/성장+58 | 룩어헤드-세이프, FnGuide KOSPI+KOSDAQ |
| ② | 이재혁 docx (선반영필터) | 필터없음 +31.56%(SR0.733) → 필터 +40.95%(SR0.915), 제거 3.58%, 제거신호 −0.242% vs 유지 +0.008%(p<0.001), JK Sharpe p=0.063 | 룩어헤드 제거 **주장**, 실제 코드는 전표본 rank |
| ③ | 내 정정 재현 | (3a)필터없음→(3b)룩어헤드필터→**(3c)causal 정정필터=정직한 Z**→(3d)세그먼트 | 실제 코드×실제 데이터, 체크포인트 검증 |

## 핵심 검증 논리

- Δ_룩어헤드 = (3b)−(3a) = 보고된 개선폭
- Δ_정직 = (3c)−(3a) = 룩어헤드 제거 후 실제 개선폭
- Δ_정직 ≈ Δ_룩어헤드 → 보고서 헤드라인 견고 / Δ_정직 ≪ Δ_룩어헤드 → 필터 가치의 상당부분이 미래참조 산물
- 제거신호 t검정·JK Sharpe 검정을 정정필터로 재수행

## 방법 (A+C 하이브리드)

**A. 충실 재현** — 저자 공식을 그대로 옮긴 통합 엔진 `repro_engine.py`:
- 양측 isin `zfill(6)` 정규화 (945종목·뉴스 100% 커버)
- SCAR(뉴스조정 CAR + BMP)·OLS beta·로그거래량 z 를 **1회** 계산
- 같은 scar_mat에서 **두 rank 모두 산출**: full-sample(=룩어헤드) & causal(=정정)
  → 룩어헤드 vs 정정의 유일한 차이가 rank 방식임을 보장하는 통제실험
- 필터없음·룩어헤드필터·정정필터 3변형의 포트폴리오·표준지표·신호CSV 배출
- 저자 원본 `1_filter_lookahead_orig.py`도 1회 검증 실행(독립 확인)

**C. 세그먼트 상층** — 배출 신호CSV에 `output/company_segment_map.csv`(945종목) 조인:
- 규모(대형/중소형; market_cap 직접, 룩어헤드-세이프), 스타일(가치/성장), 섹터(25업종)
- 세그먼트별 no-filter vs 정정필터 델타뉴트럴 0.5/n
- baseline 논문 세그먼트 알파와 대조

## 재현 변수 (경험적 고정)

- isin 조인: `zfill(6)` (미달 시 저자 원문 dtype 동작까지 대조)
- PCTILE=80, EVENT_W=5, BASE_W=120, 단일거래 수익률 캡 ≤100% — 원본 유지

## 수용 체크포인트 (verification-before-completion)

1. (3a) 필터없음 L/S 누적 ≈ **+31.56%** — 데이터·엔진·조인 검증
2. (3b) 룩어헤드 필터 ≈ **+40.95%**, SR≈0.915, 제거 3,213/89,633=3.58% — docx 충실 재현
3. 미달 시 정규화/dtype 반복 조정 또는 사유 문서화

## 산출물

1. `codes_latest_최종본/1_filter.py` ← 정정본(교체 완료), `1_filter_lookahead_orig.py` 백업
2. `진행보고_2026_필터정정_3자비교.html` — 자체완결 한국어 보고서
   (핵심결론 배너 · 01 배경/룩어헤드 쟁점 · 02 기존연구 baseline · 03 데이터·엔진 재현검증 ·
    04 필터 룩어헤드 vs 정정 · 05 3자+세그먼트 나란히 · 06 통계 재검정 · 07 결론·한계)
3. `followup_2025_lookahead_audit/repro_filter/` — 엔진·지표·figure PNG·metrics.json
