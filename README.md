# StockNewsEstimator — Can ChatGPT Forecast Returns in the Korean Stock Market?

**GPT 뉴스 감성 기반 한국 주식 롱숏 전략 연구 — 그리고 후속 파이프라인에 숨어 있던 룩어헤드(look-ahead) 버그를 찾아 정량적으로 정정한 기록.**

<p align="center">
  <img src="https://img.shields.io/badge/APAF_2025-Accepted-007EC6?style=flat-square" alt="APAF 2025" />
  <img src="https://img.shields.io/badge/KAFE-Submitted-0D96F6?style=flat-square" alt="KAFE" />
  <img src="https://img.shields.io/badge/Model-GPT--4.1_Nano-412991?style=flat-square&logo=openai&logoColor=white" alt="GPT-4.1 Nano" />
  <img src="https://img.shields.io/badge/Python-3.x-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python" />
  <img src="https://img.shields.io/badge/pandas%20%7C%20numpy%20%7C%20pykrx-data-150458?style=flat-square" alt="pandas numpy pykrx" />
  <img src="https://img.shields.io/badge/tests-12%20passing-2CA02C?style=flat-square" alt="tests passing" />
  <img src="https://img.shields.io/badge/Baseline_Return-%2B11.91%25-2CA02C?style=flat-square" alt="Return" />
  <img src="https://img.shields.io/badge/vs_KOSPI-%E2%88%9214.43%25-D62728?style=flat-square" alt="vs KOSPI" />
</p>

---

## Overview

이 레포는 두 층으로 구성됩니다.

1. **2025 논문** — *"Can ChatGPT Forecast Returns in the Korean Stock Market?"* (Park·Lim·Kang, APAF 2025 accepted / KAFE 2025 submitted). GPT-4.1 Nano로 매일경제 뉴스(약 50만 건, 2022.01–2025.03)의 감성을 분류하고, FnGuide 일별 주가와 결합해 뉴스 발행 시점(PRE/IN/AFTER/DAY-OFF)별로 분화된 롱-숏 전략을 백테스트했습니다. 결과: **누적수익률 +11.91%(Sharpe 0.38) vs KOSPI −14.43%**.
2. **2026 후속 감사 (`followup_2025_lookahead_audit/`)** — 후속 파이프라인이 비정상적으로 높은 수익률(+640%~+2,183%)을 보고하면서 시작된 **버그 진단·정정·검증 프로젝트**입니다. 원인은 뉴스 발행시각의 **타임존 버그(KST→UTC, −9시간)** 로, 아직 공개되지 않은 뉴스의 가격반응을 미리 포착하는 룩어헤드 편향이었습니다. 정정 후 수익률은 **+12.78%로 정상화**되어 2025 논문과 정합합니다. 이어서 팀원이 제출한 "선반영(Pre-emption) 필터" 최종보고서도 코드 레벨로 재감사해, ISIN 조인 버그와 순위(rank) 계산의 룩어헤드를 발견·정정하고 통계적으로 재검증했습니다.

> 이 프로젝트는 "GPT 감성이 알파를 만드는가"라는 질문에서 출발해, **"그 알파가 진짜인가(버그의 산물이 아닌가)"를 검증하는 데이터 정합성 감사**로 확장된 사례입니다.

---

## Demo

**① 타임존 버그 vs 정정 — 누적수익 곡선 (로그 스케일)**

<p align="center">
  <img src="followup_2025_lookahead_audit/output/figures/01_cumulative.png" alt="타임존 버그 정정 전후 누적수익 곡선" width="900" />
</p>

버그본(빨강, 미래 뉴스가 PRE로 오분류)은 3개 변형 모두 비현실적인 +640%~+2,183%를 기록하지만, KST 타임존 정정본(파랑)은 +12.8% 부근에서 논문과 정합합니다.

**② 선반영 필터 3자 비교 — 논문 vs 팀원 docx 주장 vs 재현·정정**

<p align="center">
  <img src="followup_2025_lookahead_audit/repro_filter/figures/fig1_3way_aggregate.png" alt="선반영 필터 3자 비교" width="700" />
</p>

팀원의 최종보고서(주황, 필터 적용 +41.0%)를 실제 코드·데이터로 재현하자 ISIN 조인 버그로 뉴스 ~24%가 유실되어 무필터 기준선이 +31.6%로 과대계상되어 있었습니다. 조인을 정정하면 무필터 +13.7%(논문과 정합)이며, **필터 자체의 개선 효과(+13.7%→+26.6%)는 룩어헤드를 제거해도 유효**합니다.

그 외 결과 그래프: [`StockNewsEstimator/Result/`](StockNewsEstimator/Result/)(논문 원본 8종), [`followup_2025_lookahead_audit/output/figures/`](followup_2025_lookahead_audit/output/figures/)(정정 파이프라인 7종), [`followup_2025_lookahead_audit/repro_filter/figures/`](followup_2025_lookahead_audit/repro_filter/figures/)(3자 비교 9종).

---

## Architecture

<p align="center">
  <img src="docs/architecture.png" alt="StockNewsEstimator 아키텍처 — 파이프라인 및 룩어헤드 감사" width="1000" />
</p>

전체 흐름은 3단계입니다 — **① 2025 논문 파이프라인 → ② 2026 후속 파이프라인의 룩어헤드 버그 진단·정정·세그먼트 분석 → ③ 팀원의 선반영 필터 코드에 대한 감사·정정·3자 재현 검증**. 색상: 파랑=입력/데이터, 주황=처리/감사/정정, 보라=GPT/외부 LLM 호출, 빨강=버그/실패 상태, 초록=정정·검증된 결과, 노랑=최종 산출물/보고서. (draw.io 원본: [`docs/architecture.drawio`](docs/architecture.drawio) · 논문 원본 파이프라인 다이어그램은 [`pipeline.png`](pipeline.png)로 계속 보존)

---

## My Role — 팀 프로젝트 내 본인(임동현) vs 팀원(이재혁) 기여 구분

이 레포는 **팀 프로젝트**이며, 아래는 git 커밋 이력(`git log`, 총 23개 커밋, 전부 `Donghyun <limdongxian1207@gmail.com>` 명의)과 코드/문서에 명시된 저자 표기를 근거로 구분한 실제 기여 범위입니다.

| 구성 요소 | 기여자 | 근거 |
|---|---|---|
| 2025 논문 원본 아이디어·데이터 파이프라인(`StockNewsEstimator/Code/`)·논문 집필 | **공동 저자** (1저자 박성우, **2저자 임동현**, 교신저자 강형구) | 논문 저자 표기, APAF/KAFE 제출 |
| 2026 후속 파이프라인 최초 구현(`codes/`, `output/` 초기본) — 비정상 수익률(+640%~+2,183%)을 산출한 버전 | **팀원 이재혁** | `REPORT_수익률_원인분석.md` §2: "올해 후속 연구(이재혁)" |
| 룩어헤드 버그 근본원인 진단(타임존 KST→UTC) 및 정정, `recompute_kst.py`, 원인분석 보고서 | **본인 (임동현)** | git 커밋 `34867a5` 외 |
| 세그먼트(섹터·규모·스타일) 분석 엔진 신규 설계·구현 + 유닛테스트 8건 | **본인 (임동현)** | 커밋 `2447574`, `517c834`; `codes/segment_engine.py` 등 |
| "선반영(Pre-emption) 필터" 아이디어·구현·최종보고서(`최종보고서_선반영필터_이재혁_2022020237.docx`) | **팀원 이재혁** | `codes_latest_최종본/README_안내.md`: "이재혁 제공", 문서명 자체에 팀원 학번 명시 |
| 팀원 필터 코드에 대한 감사: ISIN 조인 zero-padding 버그, rank 계산의 룩어헤드 발견·정정(`isin_utils.py`, causal expanding rank), 단위테스트(`test_causal_rank.py`, `test_isin_utils.py`) | **본인 (임동현)** | 커밋 `907d4be` (fix: 최종 백테스트 ISIN 조인 및 룩어헤드 검증) |
| 3자 비교 재현 엔진(`repro_filter/repro_engine.py`), 통계 재검정(t-test, Jobson–Korkie Sharpe test), 자체완결형 HTML 보고서 2건 | **본인 (임동현)** | 커밋 `3eeb098`, `b2f52c1`, `768893e`, `cebcfc0` |

**요약**: 원 논문의 리서치 디자인과 데이터 파이프라인은 팀 공동 작업(본인 2저자)이며, 2026년의 "선반영 필터" 아이디어와 최초 후속 파이프라인 구현은 팀원 이재혁의 것입니다. **본인이 실제로 수행한 것은 두 파이프라인 모두에서 나온 비정상적으로 높은 수익률의 근본원인을 통계적으로 진단하고, 코드를 정정하고, 독립적인 재현 엔진으로 검증한 감사(audit) 작업**입니다 — 버그 진단(타임존), 세그먼트 분석 엔진 신규 구현, 팀원 코드 감사(ISIN 조인 + look-ahead rank), 3자 재현·통계검정·보고서 작성까지 전 과정을 단독으로 수행했습니다.

---

## Key Results

> 아래 수치는 모두 레포에 커밋된 실제 실행 산출물(`output/final_return/*.csv`, `repro_filter/out/analysis.json`, `REPORT_*.md`)을 그대로 인용한 **실측치**입니다. 추측이나 재계산으로 만든 수치는 없습니다. 본 정리 작업 중 유닛테스트 12건(`codes_latest_최종본/tests` 4건 + `codes/tests` 8건)을 로컬에서 재실행해 전부 통과함을 재확인했습니다(2026-08-12, `pytest -q` 실측 — 유료 API 호출이 필요한 전체 백테스트 파이프라인은 재실행하지 않고 기존 산출물을 검증했습니다).

### 1) 2025 논문 baseline

| 지표 | GPT 롱-숏 | KOSPI |
|---|---|---|
| 누적 수익률 | **+11.91%** | −14.43% |
| Sharpe | 0.38 | — |
| 가장 강한 세그먼트(논문 기준) | 성장주 +58.28%(Sharpe 1.17) · 대형주 +26.13%(Sharpe 0.75) | — |
| 가장 강한 섹터(논문 기준) | 화학 +106.74% · 보험 +62.34% · 건설 +58.05% | — |

### 2) 2026 후속: 타임존 룩어헤드 버그 (원인분석 → 정정)

| 변형 | 버그(룩어헤드) | KST 정정 |
|---|---:|---:|
| Raw (필터 없음) | +640% | **+12.78%** |
| 만장일치 | +2,183% | **−26.74%** |
| 만장일치 + CAR/VOL | +1,854% | **−13.04%** |

- 원인: `news_context_dates.py`/`fill_missing_dates.py`가 뉴스 발행시각을 KST→UTC로 −9시간 이동시켜, 장중·장후 뉴스 약 19만 건이 "당일 시가→종가"로 거래되는 `PRE`로 오분류됨 → 아직 공개되지 않은 가격반응을 미리 포착하는 룩어헤드.
- 정정 후 Raw(+12.78%)는 2025 논문(+11.91%)과 정합 → **방법론 자체는 타당함이 교차검증됨.**
- **세그먼트 재계산**: 논문의 화려한 세그먼트 알파(화학 +106.74%, 성장주 +58.28%, 대형주 +26.13%)는 정정 엔진 기준 화학 −1.46%·성장주 +22.35%·대형주 +7.62%로 대부분 축소·소멸하며, **모든 세그먼트가 p>0.1로 통계적으로 유의하지 않음.**

### 3) 팀원의 "선반영 필터" 감사 (`codes_latest_최종본/`)

| 변형 | 무필터 | 필터 적용 | Sharpe(필터, causal 정정 기준) |
|---|---:|---:|---:|
| 팀원 docx 주장(as-submitted 조인) | +31.56% | +40.95% | 0.915 |
| 본 재현 · 저자와 동일 조인(default) | +31.56%(재현 확인) | +41.78%(룩어헤드) → +41.03%(causal 정정) | 0.916 |
| 본 재현 · **ISIN 정규화 조인(zfill6, 정정)** | **+13.72%** | **+27.88%(룩어헤드) → +26.57%(causal 정정)** | **0.935** |

- **rank 계산의 룩어헤드는 쟁점이 아니었다**: SCAR 분위수를 전표본 rank(미래 포함) → causal expanding rank로 바꿔도 필터 성과는 거의 불변 (default 조인 기준 +41.78%→+41.03%, −0.74%p).
- **진짜 과대계상 원인은 ISIN 조인 버그**: 저자 코드의 기본 dtype 읽기가 종목코드 zero-padding 불일치(`005930` vs `5930`)로 뉴스의 약 24%를 조용히 유실시켰음. 정규화(`zfill(6)`)하면 무필터 헤드라인이 +31.56%→**+13.72%**로 내려가 논문(+11.91%)에 근접.
- **필터 자체는 정정 후에도 유효**: 제거 신호의 방향조정수익률 −0.30% vs 유지 신호 +0.006%(t=−4.59, p≈4.5×10⁻⁶); 정정 조인에서 Sharpe 개선의 유의성은 z=3.29, p=0.001(저자 조인 기준 z=1.55, p=0.06과 대비해 표본이 커지며 더 강하게 유의). 즉 **"선반영 필터가 신호 품질을 높인다"는 팀원의 핵심 주장은 룩어헤드를 제거해도 성립하며, 과대계상된 것은 필터의 가치가 아니라 조인 단계의 데이터 유실**이었습니다.

전체 근거: [`REPORT_수익률_원인분석.md`](followup_2025_lookahead_audit/REPORT_수익률_원인분석.md) · [`REPORT_세그먼트_분석.md`](followup_2025_lookahead_audit/REPORT_세그먼트_분석.md) · [`진행보고_2026_StockNewsEstimator_3자비교.html`](진행보고_2026_StockNewsEstimator_3자비교.html) · [`진행보고_2026_필터정정_3자비교.html`](진행보고_2026_필터정정_3자비교.html)

### 한계 (정직하게 명시)

- 위 수치는 모두 **거래비용·슬리피지·상한가 체결불가를 반영하지 않은 총수익(gross)** 입니다.
- 세그먼트/섹터 알파는 수정주가 스냅샷에 따라 절대 수준이 흔들립니다(예: 화학 섹터가 스냅샷에 따라 +54%~+107% 사이 관측). 상대 순서(대형>중소형, 성장>가치)만 스냅샷 간에 견고합니다.
- 팀원의 필터 코드는 이재혁 개인 KRX 데이터(1,003종목·`market_cap` 포함)에 의존하므로, 본 레포에 커밋된 KRX 데이터(947종목·`market_cap` 없음)만으로는 완전한 재현이 불가합니다 — 위 수치는 원 데이터로 이미 실행되어 저장된 산출물을 인용한 것입니다.

---

## Tech Stack Rationale

| 선택 | 이유 |
|---|---|
| **GPT-4 (NER) → GPT-3.5 (모호 케이스 보조) → GPT-4.1 Nano (감성분석)** | 티커 매핑처럼 정확도가 중요한 단계는 상위 모델, 50만 건 규모의 반복적 감성 분류는 저비용·저지연 Nano 모델로 계층화해 비용/정확도를 절충 |
| **pandas / numpy / scipy** | 뉴스 30만+ 행 × 주가 100만+ 행의 조인·리샘플링과 t-test/Jobson–Korkie Sharpe 검정 등 통계 계산 |
| **pykrx** | KRX 공식 데이터 소스 기반 무료 시가총액·OHLCV 수집 — 유료 데이터 벤더 없이 재현 가능한 파이프라인 구성 |
| **pytest 기반 회귀 테스트(TDD)** | 룩어헤드/ISIN 조인처럼 "조용히 틀리는" 버그는 사후 육안 검증으로 못 잡음 → `test_causal_rank.py`, `test_isin_utils.py`, `test_segment_engine.py` 등으로 회귀 방지 |
| **자체완결형 단일 HTML 보고서** | 서버/빌드 없이 브라우저로 바로 열리는 감사 보고서 — 팀/지도교수 공유용 |
| **spec/plan 문서화(`docs/superpowers/`)** | 세그먼트 분석·3자 재현처럼 다단계 검증이 필요한 작업은 설계안(spec) → 구현계획(plan) → 코드 순으로 문서화해 재현성과 리뷰 가능성 확보 |

---

## Getting Started

### 0. 클론

```bash
git clone https://github.com/Happ11quokka/StockNewsEstimator.git
cd StockNewsEstimator
```

### 1. 2025 논문 파이프라인 (`StockNewsEstimator/Code/`)

번호가 매겨진 스크립트를 순서대로 실행하는 구조입니다: `0-matchingtest.py` → `1-GPTScore.py`(GPT 감성) → `2-MatchingCode.py`/`3-FinalName.py`(티커 매핑) → `4-new_stock.py` → `5-DayIN?OFF.py`/`6-PRE?IN?AFTER.py`(세션 분류) → `7-Tags.py` → `final_gpt_equal_etf.py`/`porfolio.py`(백테스트). OpenAI API 키와 원본 뉴스·주가 데이터가 필요합니다(레포 미포함, 라이선스 문제로 재배포 불가).

### 2. 2026 후속 감사 재현 (`followup_2025_lookahead_audit/`)

```bash
cd followup_2025_lookahead_audit
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
git lfs pull                          # merged_sentiment.xlsx 다운로드
python output/download_krx.py         # → KRX 가격 데이터 (수십 분 소요)
python codes/recompute_kst.py         # → KST 정정 입력 생성
python codes/0_portfolio_raw.py       # 정정 Raw ≈ +12.78%
python codes/visualize.py             # → output/figures/*.png
```

검증 포인트: `market_time` 분포가 PRE≈8% / IN≈30% / AFTER≈48% / DAY-OFF≈14%, Raw 누적수익률 ≈ +12.8%.

### 3. 단위테스트

```bash
pytest -q codes_latest_최종본/tests codes/tests   # 12 passing
```

### 4. 선반영 필터 최종본 실행

`codes_latest_최종본/1_filter.py`의 `NEWS_PATH`/`PRICE_PATH`를 실제 경로로 수정 후 실행. 완전 재현에는 팀원의 원 KRX 데이터(1,003종목·`market_cap` 포함)가 필요합니다. 상세: [`codes_latest_최종본/README_안내.md`](followup_2025_lookahead_audit/codes_latest_최종본/README_안내.md)

> ⚠️ **보안**: `codes/sentiment.py`의 OpenAI API 키는 환경변수로 치환되어 있습니다(`export OPENAI_API_KEY="sk-..."`). 과거 하드코딩되어 있던 키는 폐기/재발급되었습니다.

---

## Repository Contents

| 경로 | 내용 |
|---|---|
| [`pipeline.png`](pipeline.png) | 2025 논문 연구 파이프라인 다이어그램(원본 보존) |
| [`docs/architecture.png`](docs/architecture.png) / [`docs/architecture.drawio`](docs/architecture.drawio) | 2026 후속 감사까지 포함한 전체 아키텍처(신규) |
| [`KR_Business_Lab_Final_Report.pdf`](KR_Business_Lab_Final_Report.pdf) | 최종 연구 보고서 (한양대 Business Lab) |
| [`Session 2_1.PARK.pdf`](Session%202_1.PARK.pdf) | 학회 세션 발표 자료 |
| `StockNewsEstimator/` | 2025 논문 코드 및 결과 그래프 |
| `followup_2025_lookahead_audit/` | 2026 후속 감사: 원인분석·세그먼트·선반영필터 감사 보고서·코드·산출물 |
| [`진행보고_2026_StockNewsEstimator_3자비교.html`](진행보고_2026_StockNewsEstimator_3자비교.html) | 논문·정정본·팀원docx 3자 비교 자체완결형 보고서 |
| [`진행보고_2026_필터정정_3자비교.html`](진행보고_2026_필터정정_3자비교.html) | 선반영 필터 룩어헤드 정정 3자 비교 자체완결형 보고서 |

---

## Links

- Profile: [@Happ11quokka](https://github.com/Happ11quokka)
- KAFE 2025 Reference: [kafe2023.org](https://www.kafe2023.org/bbs/reference/254)
- Full project portfolio: [limdonghyun_cv.pdf](https://raw.githubusercontent.com/Happ11quokka/Happ11quokka/main/limdonghyun_cv.pdf)

---

## Appendix — 2025 논문 원문 상세 (Abstract · Methodology · Full Results)

**Sungwoo Park¹, Donghyun Lim², Hyoung-Goo Kang³**
¹ AI Research Center, Shinhan Bank; Ph.D. Candidate, Hanyang University
² Undergraduate Student, Dept. of Computer Science, Hanyang University
³ Professor, Dept. of Finance & Computational Engineering, Hanyang University *(Corresponding Author)*

**Date**: July 9, 2025 · 한국재무공학회(KAFE) 및 아시아태평양파생상품학회(APAF) 2025 제출/채택

### Abstract

GPT-4.1 Nano 기반 뉴스 감성 분석이 한국 주식시장에서 예측력을 갖는지를 검증합니다. **2022년 1월 ~ 2025년 3월 매일경제 기사 약 50만 건**과 FnGuide 일별 주가를 결합해, 뉴스 발생 시점(PRE/IN/AFTER/DAY-OFF) · 시가총액 · 투자 스타일(가치/성장) · 업종별로 분할한 롱-숏 전략을 백테스트했습니다.

- **롱 포지션**: 안정적인 누적 수익
- **숏 포지션**: 대형주·성장주에서 특히 높은 알파
- **섹터 분화**: 화학·보험·건설에서 강한 성과

**시사점**: GPT 기반 감성은 전략적 필터링과 포지션 관리가 결합되면 효과적이다. (단, 2026년 후속 감사에서 세그먼트 알파의 상당 부분이 룩어헤드 편향의 산물이었음이 밝혀졌습니다 — 위 "Key Results → 2) 2026 후속: 타임존 룩어헤드 버그" 절 참고)

### 1. Introduction

- 투자자 심리는 주가에 유의한 영향을 준다 (Tetlock, 2007; Barberis et al., 1998)
- 대규모 언어 모델(LLM), 특히 GPT는 전통적 감성 사전을 능가한다
- 미국 시장 연구(Lopez-Lira & Tang, 2023)에서 GPT 기반 롱-숏 포트폴리오의 큰 성과가 보고됨
- 한국 시장은 **언어 · 개인 투자자 비중 · 공매도 제약** 등 구조적 차이가 있음
- **목표**: GPT 감성 분류를 한국 금융 뉴스에 적용하고, 규모·스타일·업종별로 검증

### 2. Related Literature

- 초기 연구: 감성 사전 → 문맥 이해 한계
- 딥러닝 & 트랜스포머로 금융 텍스트 분석 발전
- GPT 모델은 뉘앙스를 포착, FinBERT를 일부 능가
- 한국 시장: KNFSI · KR-FinBERT 존재하나 GPT 기반 개별 기업 단위 연구는 희소

### 3. Data & Methodology

| 항목 | 소스 | 규모/기간 |
|---|---|---|
| **뉴스** | 매일경제 (BigKinds) | ~500K headlines, 2022.01 – 2025.03 |
| **주가** | FnGuide daily open/close | KOSPI + KOSDAQ |

**전처리 파이프라인**

1. **URL 크롤링**으로 정확한 게시 시각 추출
2. 발생 시점 분류: **PRE / IN / AFTER / DAY-OFF**
3. "Economy" 카테고리만 유지, 비상장 엔티티 제거
4. **GPT-4 NER**로 티커 매핑, 모호한 케이스는 **GPT-3.5 Turbo** 보조
5. 감성 분석: **GPT-4.1 Nano** (한국어 입력, 주가 영향 여부를 프롬프트)
6. 출력 매핑: Yes=+1, No=−1, Uncertain=0

**전략 구성**: 일간 리밸런싱 self-financing 롱-숏 포트폴리오, 진입·청산 규칙은 뉴스 시점(PRE/IN/AFTER)에 따라 분화, 평가 지표는 수익률·변동성·Sharpe·Sortino·Max Drawdown.

### 4. Empirical Results (논문 원문 — 2026년 정정치는 Key Results §2 참고)

**4.1 전체 성과**: 누적 수익률 +11.91%(Sharpe 0.38) vs KOSPI −14.43%. 숏 전용이 롱 전용을 상회, 부정 뉴스가 더 강한 예측력을 보임.

**4.2 시가총액별**

| 분류 | 수익률 | Sharpe | 특징 |
|---|---|---|---|
| **대형주** | +26.13% | 0.75 | 알파 대부분 숏에서 |
| **중소형주(SMID)** | +7.85% | 0.22 | 변동성 높고 예측력 약함 |

**4.3 투자 스타일별**

| 분류 | 수익률 | Sharpe | 특징 |
|---|---|---|---|
| **가치주** | +23.03% | 0.74 | 숏(부정 뉴스) 주도 |
| **성장주** | +58.28% | **1.17** | 롱·숏 모두 수익 |

**4.4 업종별 (26개 중 12개 양(+))**

| 업종 | 수익률 | 주도 포지션 |
|---|---|---|
| 화학 | +106.74% | 숏 |
| 보험 | +62.34% | 롱 |
| 건설 | +58.05% | 숏 |

약한 업종: 기계·장비, 유틸리티, 상업 서비스.

### 5. Conclusion & Limitations

- GPT 기반 감성 전략은 한국에서도 알파 생성이 가능하며, 대형주·성장주·특정 섹터에서 효과가 가장 크다.
- 기업 타입·산업별 커스터마이징이 핵심.
- **한계**: 거래 비용 미반영, 헤드라인 전용 데이터(본문 제외), 한국 금융 도메인 파인튜닝 미적용.
- **(2026 추가 한계)** 위 세그먼트 알파는 후속 감사에서 룩어헤드 편향 정정 후 대부분 유의성을 상실함 — 자세한 내용은 Key Results §2 참고.

### References (abridged)

- Tetlock, P. C. (2007). *Journal of Finance.*
- Lopez-Lira, A., & Tang, Y. (2023). *SSRN Working Paper.*
- Devlin, J., et al. (2019). *BERT.*
- Lee, J., & Kwon, T. (2025). *Korean Data Analysis Journal.*
