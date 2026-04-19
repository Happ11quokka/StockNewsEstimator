# Can ChatGPT Forecast Returns in the Korean Stock Market?

**Multi-Dimensional Evidence from News-Based Long-Short Strategies**

<p align="center">
  <img src="https://img.shields.io/badge/APAF_2025-Accepted-007EC6?style=flat-square" alt="APAF 2025" />
  <img src="https://img.shields.io/badge/KAFE-Submitted-0D96F6?style=flat-square" alt="KAFE" />
  <img src="https://img.shields.io/badge/Model-GPT--4.1_Nano-412991?style=flat-square&logo=openai&logoColor=white" alt="GPT-4.1 Nano" />
  <img src="https://img.shields.io/badge/Return-+11.91%25-2CA02C?style=flat-square" alt="Return" />
  <img src="https://img.shields.io/badge/vs_KOSPI-−14.43%25-D62728?style=flat-square" alt="vs KOSPI" />
  <img src="https://img.shields.io/badge/Sharpe-0.38-FF9800?style=flat-square" alt="Sharpe" />
</p>

<p align="center">
  <img src="pipeline.png" alt="Research Pipeline" width="900" />
</p>

---

**Sungwoo Park¹, Donghyun Lim², Hyoung-Goo Kang³**
¹ AI Research Center, Shinhan Bank; Ph.D. Candidate, Hanyang University
² Undergraduate Student, Dept. of Computer Science, Hanyang University
³ Professor, Dept. of Finance & Computational Engineering, Hanyang University *(Corresponding Author)*

**Date**: July 9, 2025

---

## Conference Submission

이 논문은 **한국재무공학회(KAFE)** 와 **아시아태평양파생상품학회(APAF) 2025** 에 제출/채택되었습니다.
→ [KAFE 2025 Reference](https://www.kafe2023.org/bbs/reference/254)

---

## TL;DR

| 지표 | GPT 롱-숏 | KOSPI |
|---|---|---|
| 누적 수익률 | **+11.91%** | −14.43% |
| Sharpe | 0.38 | — |
| 가장 강한 세그먼트 | 성장주 (+58.28%, Sharpe 1.17) · 대형주 (+26.13%, Sharpe 0.75) | — |
| 가장 강한 섹터 | 화학 +106.74% · 보험 +62.34% · 건설 +58.05% | — |

**GPT 기반 뉴스 감성은 한국 주식시장에서도 유의한 알파를 만든다.** 단, 포지션 관리와 전략적 필터링이 결합될 때 효과가 극대화된다.

---

## Abstract

GPT-4.1 Nano 기반 뉴스 감성 분석이 한국 주식시장에서 예측력을 갖는지를 검증합니다. **2022년 1월 ~ 2025년 3월 매일경제 기사 약 50만 건**과 FnGuide 일별 주가를 결합해, 뉴스 발생 시점(PRE/IN/AFTER/DAY-OFF) · 시가총액 · 투자 스타일(가치/성장) · 업종별로 분할한 롱-숏 전략을 백테스트했습니다.

- **롱 포지션**: 안정적인 누적 수익
- **숏 포지션**: 대형주·성장주에서 특히 높은 알파
- **섹터 분화**: 화학·보험·건설에서 강한 성과

**시사점**: GPT 기반 감성은 전략적 필터링과 포지션 관리가 결합되면 효과적이다.

---

## 1. Introduction

- 투자자 심리는 주가에 유의한 영향을 준다 (Tetlock, 2007; Barberis et al., 1998)
- 대규모 언어 모델(LLM), 특히 GPT는 전통적 감성 사전을 능가한다
- 미국 시장 연구(Lopez-Lira & Tang, 2023)에서 GPT 기반 롱-숏 포트폴리오의 큰 성과가 보고됨
- 한국 시장은 **언어 · 개인 투자자 비중 · 공매도 제약** 등 구조적 차이가 있음
- **목표**: GPT 감성 분류를 한국 금융 뉴스에 적용하고, 규모·스타일·업종별로 검증

## 2. Related Literature

- 초기 연구: 감성 사전 → 문맥 이해 한계
- 딥러닝 & 트랜스포머로 금융 텍스트 분석 발전
- GPT 모델은 뉘앙스를 포착, FinBERT 를 일부 능가
- 한국 시장: KNFSI · KR-FinBERT 존재하나 GPT 기반 개별 기업 단위 연구는 희소

## 3. Data & Methodology

### 데이터

| 항목 | 소스 | 규모/기간 |
|---|---|---|
| **뉴스** | 매일경제 (BigKinds) | ~500K headlines, 2022.01 – 2025.03 |
| **주가** | FnGuide daily open/close | KOSPI + KOSDAQ |

### 전처리 파이프라인

1. **URL 크롤링**으로 정확한 게시 시각 추출
2. 발생 시점 분류: **PRE / IN / AFTER / DAY-OFF**
3. "Economy" 카테고리만 유지, 비상장 엔티티 제거
4. **GPT-4 NER** 로 티커 매핑, 모호한 케이스는 **GPT-3.5 Turbo** 보조
5. 감성 분석: **GPT-4.1 Nano** (한국어 입력, 주가 영향 여부를 프롬프트)
6. 출력 매핑: Yes=+1, No=−1, Uncertain=0

### 전략 구성

- **일간 리밸런싱** self-financing 롱-숏 포트폴리오
- 진입·청산 규칙은 뉴스 시점(PRE/IN/AFTER)에 따라 분화
- 평가 지표: 수익률 · 변동성 · **Sharpe · Sortino · Max Drawdown**

---

## 4. Empirical Results

### 4.1 전체 성과

- **누적 수익률 +11.91% (Sharpe 0.38)** vs KOSPI −14.43%
- **숏 전용** 이 롱 전용을 상회
- 부정 뉴스가 더 강한 예측력을 보임

### 4.2 시가총액별

| 분류 | 수익률 | Sharpe | 특징 |
|---|---|---|---|
| **대형주** | +26.13% | 0.75 | 알파 대부분 숏에서 |
| **중소형주(SMID)** | +7.85% | 0.22 | 변동성 높고 예측력 약함 |

### 4.3 투자 스타일별

| 분류 | 수익률 | Sharpe | 특징 |
|---|---|---|---|
| **가치주** | +23.03% | 0.74 | 숏(부정 뉴스) 주도 |
| **성장주** | +58.28% | **1.17** | 롱·숏 모두 수익 |

### 4.4 업종별 (26개 중 12개 양(+))

**강한 업종**

| 업종 | 수익률 | 주도 포지션 |
|---|---|---|
| 화학 | +106.74% | 숏 |
| 보험 | +62.34% | 롱 |
| 건설 | +58.05% | 숏 |

**약한 업종**: 기계·장비, 유틸리티, 상업 서비스

---

## 5. Conclusion

- GPT 기반 감성 전략은 한국에서도 알파 생성이 가능
- **대형주 · 성장주 · 특정 섹터**에서 효과가 가장 크다
- 기업 타입·산업별 커스터마이징이 핵심

### Limitations

- 거래 비용 미반영
- 헤드라인 전용 데이터 (본문 제외)
- 한국 금융 도메인 파인튜닝 미적용

---

## References (abridged)

- Tetlock, P. C. (2007). *Journal of Finance.*
- Lopez-Lira, A., & Tang, Y. (2023). *SSRN Working Paper.*
- Devlin, J., et al. (2019). *BERT.*
- Lee, J., & Kwon, T. (2025). *Korean Data Analysis Journal.*

---

## Repository Contents

| 파일 | 내용 |
|---|---|
| [`pipeline.png`](pipeline.png) | 연구 파이프라인 다이어그램 |
| [`KR_Business_Lab_Final_Report.pdf`](KR_Business_Lab_Final_Report.pdf) | 최종 연구 보고서 (한양대 Business Lab) |
| [`Session 2_1.PARK.pdf`](Session%202_1.PARK.pdf) | 학회 세션 발표 자료 |
| `StockNewsEstimator/` | 코드 및 실험 스크립트 |

---

## Related

- Profile: [@Happ11quokka](https://github.com/Happ11quokka)
- Full project portfolio: [limdonghyun_cv.pdf](https://raw.githubusercontent.com/Happ11quokka/Happ11quokka/main/limdonghyun_cv.pdf)
