# 외부 벤치마크 조사: 엔진 채점을 남이 만든 정답으로 하기

조사일 2026-11-13. 문제: 지금은 정답을 Claude Opus 심판이 만들고, 엔진도 Claude다. 우리가 우리를 채점한 셈이다. 이 문서는 사람이 정답을 붙였고 공개된 기준선(baseline) 점수가 있는 외부 벤치마크 가운데 엔진을 돌려볼 만한 것을 찾는다.

표기 규칙
- **[확인]**: 1차 출처(논문, 공식 저장소, 데이터 카드)에서 직접 확인했다. 데이터를 받아 직접 센 것도 포함한다.
- **[미검증]**: 2차 출처나 기억에 기댄 내용이다. 쓰기 전에 다시 확인해야 한다.
- 가격은 Claude API 공식 단가 기준이다(2026-11 캐시 값). Opus 5.5는 $4/$20, Sonnet 5.5는 $2/$10, Haiku 5.5는 $0.10/$0.50(100만 토큰당, 입력/출력)이고 Batch API는 50% 할인이다.

---

## 0. 결론

1. **1순위: FinDVer (EMNLP 2024, Yale)**. 근거가 SEC 10-K/10-Q 실제 공시이고(텍스트와 표 혼합), 주장(claim)마다 전문가가 entailed/refuted 정답과 근거 문단 위치를 붙였다. 2026-07부터 test 정답도 공개돼 로컬 채점이 된다. 논문 기준선에 Claude-3.5-Sonnet(RAG test 70.4%), GPT-4o(76.2%), 인간 전문가(93.3%)가 있어 비교할 외부 숫자가 있다. 지표는 정확도이고 클래스가 50:50이다. 비용은 testmini 700건이면 Opus 5.5 Batch로 약 $13, test 1,700건이면 Sonnet 5.5 Batch로 약 $15다. 2주·$30 안에 된다.
2. **2순위(선택): QuanTemp (SIGIR 2024)**. 실제 팩트체커가 판정한 숫자 주장 15,514건(test 2,495)에 근거 스니펫이 딸려 있다. "숫자 주장 검증" 능력을 외부 숫자로 보여줄 수 있다. 다만 근거가 공시가 아니라 웹 검색 결과이고, 정치·사회 주장이 많으며, 라벨이 True/False/Conflicting이라 우리 4라벨과 맞지 않는다. 라이선스는 CC BY-NC 4.0이다.
3. **한국어로 바로 쓸 수 있는 외부 벤치마크는 찾지 못했다.** 사람이 정답을 붙였고, 공개돼 있고, 근거 문서 대비 주장 검증 형식인 한국어 세트가 없다. 특히 DART 공시나 공급계약 도메인은 없다. 가장 가까운 K-FinHallu(2026, 한국 금융 RAG 환각 탐지)는 데이터 공개 위치를 확인하지 못했고, 근거 문서도 공시가 아니다.
4. **어느 벤치마크도 우리 과제 전체를 재지는 못한다.** FinDVer로 재는 것은 엔진의 "주장 1개 + 근거 문서 → 지지/반박" 판정 코어뿐이다. 뉴스에서 주장 뽑기, as-of 날짜 기준으로 DART 공시 고르기, 정정공시 처리(정정 후 일치), 판단불가 판정은 재지 못한다. 이 부분은 외부 숫자로 대신할 수 없고, 사람이 라벨을 붙인 소규모 자체 세트(예: 50~100 주장, Claude가 아닌 사람 2명이 라벨)가 따로 있어야 "자기 채점" 비판에 답할 수 있다.

---

## 1. 후보 비교표

| 벤치마크 | 연도 | 근거 | 라벨 | 규모(평가셋) | 언어 | 공식 지표 | 라이선스 | 지금 받을 수 있나 | 적합도 |
|---|---|---|---|---|---|---|---|---|---|
| **FinDVer** | 2024 | SEC 10-K/10-Q 전문(텍스트+표) | entailed / refuted | testmini 700, test 1,700 | 영어 | 정확도 | 저장소 MIT | 예. test 정답 2026-07 공개 | **높음** |
| QuanTemp | 2024 | 웹 검색 스니펫(근거 코퍼스 42만 건 제공) | True / False / Conflicting | test 2,495 | 영어 | Macro-F1, Weighted-F1 | CC BY-NC 4.0 | 예 | 중간 |
| Fin-Fact | 2023 | 팩트체커 해설 문장 + 이미지 | True / False / NEI | 3,369~3,562(분할 없음) | 영어 | P/R/F1/정확도 | MIT. 저장소 2026-04 보관(archived) | 예 | 낮음 |
| AVeriTeC | 2023~25 | 웹(지식 저장소 제공), 질문-답 형식 근거 생성 | Supported / Refuted / NEE / Conflicting | dev 500(test 정답 비공개) | 영어 | AVeriTeC score(Hungarian METEOR ≥0.25, 2025년은 Ev2R) | CC BY-NC 4.0 | dev만 | 낮음 |
| FEVER | 2018 | 위키백과 문장 | SUPPORTS / REFUTES / NEI | dev 19,998 | 영어 | FEVER score | CC BY-SA 3.0 | 예 | 낮음 |
| FEVEROUS | 2021 | 위키백과 문장+표 셀 | 위와 같음 | dev 7,890 | 영어 | FEVEROUS score | CC BY-SA 3.0 | 예 | 낮음 |
| TabFact | 2020 | 위키백과 표 | ENTAILED / REFUTED | test 12,779 | 영어 | 정확도 | MIT | 예 | 낮음 |
| SciFact | 2020 | 논문 초록 | SUPPORT / CONTRADICT / NEI | test 정답 비공개(리더보드) | 영어 | abstract/sentence-level F1 | 주장 CC BY 4.0 | dev만 | 낮음 |
| ClaimDecomp | 2022 | PolitiFact 해설(직접 스크레이핑 필요) | 6단계 PolitiFact | test 200 | 영어 | (README에 명시 없음) | 명시 없음 | 일부 | 낮음 |
| LLM-AggreFact | 2024~ | 요약·RAG 등 11개 세트의 근거 문서 | 지지(1) / 비지지(0) | test 29,320 | 영어 | 리더보드 "Average"(데이터셋별 점수 평균) | CC BY-ND 4.0, 게이트, 평가 전용 | 예(동의 필요) | 중하 |
| FinNLI | 2025 | SEC 공시·연차보고서·어닝콜 문장 | NLI 3분류(가설은 LLM 생성) | test 3,304(전문가 라벨) | 영어 | Macro-F1 | 미확인 | 미확인 | 중하 |
| FinanceBench | 2023 | SEC 공시 | QA(검증 아님) | 공개 150건 | 영어 | 수작업 채점 | CC BY-NC 4.0 | 150건만 | 낮음 |
| DocFinQA | 2024 | 장문 SEC 공시 | QA(수치 답) | test 922 | 영어 | 정확도 | MIT(HF 카드) | 예 | 낮음 |
| Fin-RATE | 2026 | SEC 공시 | QA, LLM 심판 | 7,500 | 영어 | LLM 심판 | MIT | 예 | 낮음(심판도 LLM) |
| FinVerBench | 2026 | 10-K XBRL 재무제표 | 깨끗함 / 오류 주입 | 105~108 | 영어 | Recall, FPR | 미확인 | 링크 미확인 | 낮음 |
| FISCAL | 2025 | FinanceBench 근거 문단 | 합성 주장(LLM 생성, LLM 심판 검수) | — | 영어 | — | 미확인 | GitLab | 학습용, 평가용 아님 |
| **한국어** KLUE-NLI | 2021 | 일반 문장(뉴스·정책·위키 등) | entailment / neutral / contradiction | dev 3,000(test 비공개) | 한국어 | 정확도 | CC BY-SA 4.0 | 예 | 낮음 |
| **한국어** K-FinHallu | 2026 | AI-Hub 금융 문서(금감원·소비자원 등) | Faithful / Hallucination 등 | test 808 | 한국어 | 정확도/F1 | 논문상 CC BY-NC 4.0 | **공개 위치 미확인** | 중(공개되면) |
| **한국어** korean-factcheck-dataset | 2026 | 정책브리핑 해명자료 | SUPPORTED / REFUTED / NEI | 512쌍 | 한국어 | 없음 | CC BY 4.0 | 예 | 낮음(Claude가 라벨) |
| **한국어** X-FACT | 2021 | — | — | — | 25개 언어, **한국어 없음** | — | MIT | — | 해당 없음 |

---

## 2. 후보별 상세

### 2.1 FinDVer (1순위)

- 논문: Zhao et al., "FinDVer: Explainable Claim Verification over Long and Hybrid-Content Financial Documents", EMNLP 2024, pp. 14739–14752. https://aclanthology.org/2024.emnlp-main.818/ , arXiv https://arxiv.org/abs/2411.05764 [확인]
- 저장소: https://github.com/yilunzhao/FinDVer (MIT, 마지막 push 2026-07-14) [확인]
- **규모(데이터를 받아 직접 셈)** [확인]
  - `data/testmini.json` 700건: ie 250, numeric 250, knowledge 200
  - `data/test.json` 1,700건: ie 600, numeric 600, knowledge 500
  - 모든 하위셋이 entailed/refuted 50:50이다(knowledge test만 251/249). 다수 클래스 기준선이 50%다.
  - 주의: ACL Anthology 초록에는 "4,000 examples, four subsets"라고 적혀 있다. 그러나 arXiv v1과 공개 저장소는 2,400건, 3개 하위셋이다. 공개된 것을 기준으로 한다.
- 근거 문서: SEC EDGAR 10-K/10-Q 523건(2024-01-01~04-30 공개분), 평균 약 40K 토큰. 저장소 `financial_reports/*.json`에 `context`(문단 리스트)와 `html_tables`가 들어 있다. [확인]
- 필드: `statement`(주장), `entailment_label`(bool), `explanation`(사람이 쓴 단계별 설명), `relevant_context`(근거 문단 인덱스), `report`. [확인]
- 하위셋
  - FDV-IE: 문서에서 값 찾기. 우리 과제(금액·상대방·기간 대조)와 가장 가깝다.
  - FDV-MATH: 계산이 필요한 주장. "매출액 대비 %" 검증과 비슷하다.
  - FDV-KNOW: 외부 회계·규정 지식이 필요한 주장.
- 공식 평가 [확인]
  - 지표는 정확도이고, test 평균 정확도로 순위를 매긴다.
  - `evaluation.py`는 CoT 출력에서 라벨을 뽑을 때 **gpt-4o-mini**를 쓴다(`utils/evaluation_utils.py`의 `extract_cot_answers`). 우리 엔진은 라벨을 구조화 출력으로 내므로 이 추출 단계는 건너뛰고 같은 정확도 식(`get_result`)으로 직접 계산하면 된다. 이 점은 보고서에 밝힌다.
  - RAG 설정 기본값: retriever `text-embedding-3-large`, top-10. 저장소의 `outputs/test_outputs/retriever_output/top_10/text-embedding-3-large.json`에 검색 결과가 이미 들어 있어서 **기준선과 똑같은 근거 문단으로 엔진을 돌릴 수 있다.** [확인]
- 공개 기준선(논문 Table 3, RAG + CoT, test 평균 정확도) [확인]
  - 인간 전문가 93.3, 비전문가 86.7
  - GPT-4o 76.2, Mistral-Large 75.8, Qwen2.5-72B 74.9, Llama-3.1-70B 74.5, Gemini-1.5-Pro 73.2, **Claude-3.5-Sonnet 70.4**
  - 장문 전체 입력(long-context, testmini): GPT-4o 82.4(같은 모델 RAG 75.3)
  - 각 모델의 test 출력 파일도 `outputs/test_outputs/rag/processed_cot_outputs/`에 있어 문항 단위로 비교할 수 있다. [확인]
  - 참고: FISCAL 논문(arXiv 2511.19671)은 FDV-IE에서 Claude-3.5-Sonnet 80.5, GPT-4o 78.5를 보고한다. 설정이 달라서 공식 숫자와 직접 비교하면 안 된다. [확인]
- **우리 4라벨로 옮기기**
  - 일치 → entailed
  - 정정 후 일치 → entailed. FinDVer에는 정정공시 개념이 없어 사실상 나오지 않는다.
  - 불일치 → refuted
  - 판단불가 → FinDVer에는 NEI가 없다. 두 가지로 보고한다. (a) 엄격: 판단불가는 오답으로 친다(공식 정확도와 같은 기준). (b) 참고: 판단불가 비율(커버리지)과, 판단한 문항만의 정확도. FinDVer는 모든 주장이 문서로 판정 가능하도록 만들어졌으므로, 판단불가가 많으면 그 자체가 약점 신호다.
- **엔진을 붙이려면 필요한 것(어댑터)**
  1. 뉴스 기사에서 주장을 뽑는 단계를 건너뛴다. `statement`를 주장 1개로 바로 넣는다.
  2. DART 조회 대신 FinDVer top-10 문단(+필요하면 `html_tables`)을 근거로 넣는다. 인용은 문단 인덱스로 받는다. 그러면 `relevant_context`와 겹치는 정도로 **근거 인용 재현율**도 덤으로 잴 수 있다(공식 지표는 아니다).
  3. 판정 프롬프트가 DART 필드(계약금액, 매출액대비, 계약기간 등)에 고정돼 있다면 영어 10-K 문단에 맞는 일반 판정 모드가 필요하다. 저장소 코드는 이번에 보지 않았으므로 이 작업량은 확인하지 못했다.
  4. 영어 그대로 넣는다. 번역하면 숫자와 고유명사가 바뀔 위험이 있고 기준선과도 비교할 수 없게 된다.
- **비용 추정**: 표본 8건을 재 보니 top-10 근거가 평균 약 9천 자, 약 2.5~3K 토큰이었다. 주장 1건당 입력 약 4K, 출력(생각 포함) 약 1K 토큰으로 잡고, 엔진이 주장당 1회 호출한다고 가정했다.

  | 모델 | testmini 700 | test 1,700 | Batch 할인 적용 시(700 / 1,700) |
  |---|---|---|---|
  | Opus 5.5 | ≈ $25 | ≈ $61 | ≈ $13 / ≈ $31 |
  | Sonnet 5.5 | ≈ $13 | ≈ $31 | ≈ $6 / ≈ $15 |
  | Haiku 5.5 | ≈ $1 | ≈ $2 | — |

  엔진이 주장당 여러 번 호출하면 그만큼 곱한다. 장문 전체 입력 설정(문서당 약 40K 토큰)은 Opus로 test 전부를 돌리면 수백 달러라 예산을 넘는다. RAG 설정만 하자.
- **일정**: 어댑터 2~3일, testmini로 디버깅 1~2일, test 1회 실행과 집계 1일. 2주 안에 된다.
- **주의할 점**
  - 오염 위험: testmini 정답은 2024년부터, test 정답은 2026-07부터 공개돼 있다. 최신 모델이 학습 중에 봤을 수 있다. 보고서에 밝힌다.
  - 기준선 모델이 2024년 세대라서 최신 Claude가 이기는 것 자체는 놀랍지 않다. 비교 대상으로는 같은 조건에서 돌린 "Claude 단일 프롬프트(엔진 없이)"를 함께 내는 것이 더 정직하다. 그래야 엔진 파이프라인이 더하는 값이 드러난다.

### 2.2 QuanTemp (2순위, 선택)

- 논문: Venktesh V. et al., "QuanTemp: A real-world open-domain benchmark for fact-checking numerical claims", SIGIR 2024, pp. 650–660, DOI 10.1145/3626772.3657874. arXiv https://arxiv.org/abs/2403.17169 [확인]
- 저장소: https://github.com/factiverse/QuanTemp. README에 CC BY-NC 4.0이 적혀 있다(GitHub API의 라이선스 필드는 비어 있음). [확인]
- 규모: 전체 15,514건(train 9,935 / dev 3,084 / test 2,495). test 라벨 분포는 True 474, False 1,423, Conflicting 598. 주장 유형은 통계 47%, 시간 27%, 구간 15%, 비교 11%. [확인]
- 근거: Google 검색 스니펫 코퍼스 423,320건(팩트체크 사이트 150여 곳은 제외). BM25 top-100 → 재정렬 top-3. 코퍼스와 검색 결과는 Google Drive로 제공된다. [확인]
- 지표: Macro-F1, Weighted-F1, Conflicting 클래스 F1. [확인]
- 기준선(공통 근거 기준) [확인]
  - FinQA-RoBERTa-Large: M-F1 58.32, W-F1 65.23
  - ClaimDecomp + RoBERTa-large-MNLI: M-F1 57.12
  - gpt-3.5-turbo few-shot 47.00, GPT-4 few-shot 36.50(이상하게 낮은데, 논문 값 그대로 옮김)
  - 정답 근거(gold evidence) 사용 시 최고 M-F1 62.85
- 우리 라벨로 옮기기: 일치/정정 후 일치 → True, 불일치 → False. Conflicting(half-true 등 "부분적으로 맞음")에 맞는 라벨은 우리에게 없다. 판단불가를 Conflicting으로 보내는 것은 의미가 다르다. 3분류 출력 모드를 하나 추가하는 게 맞다.
- 비용: 주장당 입력 약 1.5K 토큰. test 2,495건 Opus 5.5 Batch로 약 $15~20(추정).
- 한계: 근거가 공시가 아니고, 도메인이 정치·사회 통계 위주다. 공시 대조 능력이 아니라 "숫자 주장 판정 일반"을 보여주는 보조 지표다.

### 2.3 Fin-Fact

- arXiv https://arxiv.org/abs/2309.08793 (2023, v2 2024-05). 저장소 https://github.com/IIT-DM/Fin-Fact (MIT, 2026-04-28부터 archived). [확인]
- 3,369건(논문) 또는 3,562건(README). 출처는 PolitiFact, Snopes, FactCheck.org이고 라벨은 True/False/NEI다. [확인]
- 근거가 원문 문서가 아니라 팩트체커의 해설(Justification/Evidence) 텍스트다. 판정 결론이 근거에 거의 그대로 들어 있어 검증 과제로는 약하다. 논문 Table 3의 텍스트 LLM 점수는 GPT-4 F1 0.76 / 정확도 0.78, Claude3-Opus 0.61 / 0.64. 본문 4.2절에는 다른 값이 적혀 있어 논문 안에서 서로 맞지 않는다. [확인]
- **추천하지 않는다.**

### 2.4 AVeriTeC

- 데이터 논문 arXiv 2305.13117(NeurIPS 2023 D&B). 공유 과제 논문 2024: https://arxiv.org/abs/2410.23850 , 2025: https://aclanthology.org/2025.fever-1.15 . 저장소 https://github.com/MichSchli/AVeriTeC (CC BY-NC 4.0). [확인]
- 라벨은 Supported / Refuted / Not Enough Evidence / Conflicting Evidence/Cherry-picking으로, 우리 4라벨과 개수는 같지만 뜻이 다르다. [확인]
- 지표: 생성한 질문-답 근거를 정답 근거와 Hungarian 매칭 + METEOR로 비교해 0.25 미만이면 0점, 넘으면 판정 정확도(AVeriTeC score). 2024년 우승 0.63, 기준선 0.11. 2025년은 공개 가중치 모델, 23GB GPU, 주장당 1분 제한 조건이었고 우승은 CTU AIC 33.17%. 2025년에 Ev2R 기반 점수로 바뀌었다는 내용은 2차 출처에서만 봤다 [미검증]. [확인: 0.25 기준, 0.63, 0.11, 33.17%]
- test 정답은 비공개다(EvalAI 제출). 근거를 "질문-답" 형태로 생성해야 해서 엔진 출력 형식과 맞지 않는다. 웹 일반 주장이다. **추천하지 않는다.**

### 2.5 FEVER / FEVEROUS / TabFact / SciFact / ClaimDecomp

- FEVER: 185,445 주장, SUPPORTS/REFUTES/NOT ENOUGH INFO, 위키백과 2017 덤프. https://fever.ai/dataset/fever.html , HF `fever/fever`(CC BY-SA 3.0). [확인] 사람이 위키 문장을 바꿔 만든 합성 주장이고 숫자·금융 요소가 거의 없다.
- FEVEROUS: 87,026 주장(train 71,291 / dev 7,890 / test 7,845), 문장+표 셀 근거. 기준선은 "근거와 판정을 둘 다 맞힌 비율" 18%. https://github.com/Raldir/FEVEROUS , HF `fever/feverous`(CC BY-SA 3.0). [확인] 표 근거라는 점은 가깝지만 위키 도메인이다.
- TabFact: 약 118K 문장, 위키 표 16,573개, ENTAILED/REFUTED, 정확도. test 12,779, 인간 92.1(small test), TAPEX 84.2. MIT. https://github.com/wenhuchen/Table-Fact-Checking [확인] 표 하나에 대한 논리 판정이라 보조 지표 정도다.
- SciFact: 과학 초록, test 정답 비공개(AI2 리더보드). 주장은 CC BY 4.0, 코퍼스는 ODC-By. https://github.com/allenai/scifact [확인] 도메인이 다르다.
- ClaimDecomp: PolitiFact 1,200 주장(800/200/200), 6단계 라벨, 하위 질문 주석. 해설 원문은 직접 스크레이핑해야 한다. 라이선스는 명시돼 있지 않다. https://github.com/jifan-chen/subquestions-for-fact-checking [확인] 검증 벤치마크라기보다 주장 분해 연구용이다.

### 2.6 LLM-AggreFact

- HF `lytang/LLM-AggreFact`: 11개 원천 세트, test 29,320 / dev 30,420, 이진 라벨, CC BY-ND 4.0, 게이트(동의 후 다운로드), "평가 전용, 학습 금지". [확인]
- 리더보드 https://llm-aggrefact.github.io : 1위 79.5, Claude-3.5 Sonnet 77.2(8위). 리더보드 페이지에 지표 정의는 없고, MiniCheck 논문(arXiv 2404.10774)상으로는 balanced accuracy다 [미검증].
- 근거 문서 대비 지지 판정이라는 형식은 맞다. 그러나 금융이 아니고 주장이 LLM 생성 문장이다. 전체 test를 Opus로 돌리면 예산을 넘는다(Haiku라면 가능). 보조 지표 후보 정도다.

### 2.7 금융 QA·NLI(검증 형식 아님)

- FinNLI: Magomere et al., Findings of NAACL 2025, arXiv 2504.16188. 21,304쌍, test 3,304는 금융 전문가가 라벨. 전제(premise)는 SEC 공시·연차보고서·어닝콜 문장, 가설은 LLM이 생성. 최고 Macro-F1은 LLM 78.62 / PLM 74.57. [확인: 초록] 데이터 공개 위치와 라이선스는 확인하지 못했다 [미검증].
- FinanceBench(Patronus): QA. 공개 150건, CC BY-NC 4.0. 전체는 이메일로 요청해야 한다. https://huggingface.co/datasets/PatronusAI/financebench [확인]
- DocFinQA(Kensho): 장문 공시 QA, test 922, HF 카드 MIT. https://huggingface.co/datasets/kensho/DocFinQA [확인]
- Fin-RATE(2026, arXiv 2602.07294): SEC 공시 QA 7,500건, 채점이 LLM 심판이라 "자기 채점" 문제를 피하지 못한다. https://huggingface.co/datasets/GGLabYale/Fin-RATE (MIT) [확인]
- FinVerBench(2026, arXiv 2605.29586): 재무제표 내부 정합성(오류 주입) 105~108건, 저자 1명, 데이터 링크 미확인. [확인: 초록]
- FISCAL(NeurIPS 2025 워크숍, arXiv 2511.19671): FinanceBench 근거로 LLM이 만든 합성 학습 데이터. 평가 벤치마크가 아니다. [확인]

### 2.8 한국어

- **조건(사람 정답, 공개, 근거 문서 대비 주장 검증)을 모두 만족하는 한국어 세트는 찾지 못했다.** 검색어는 한국어 팩트체크 데이터셋, Korean fact verification, AI Hub 팩트체크/허위정보, HF 검색(korean fact, FinHallu, ko fever)이었다.
- KLUE-NLI: train 24,998 / dev 3,000 / test 3,000(test 비공개). 출처는 WIKITREE, 정책브리핑, 위키뉴스, 위키백과, NSMC, Airbnb. 3분류이고 CC BY-SA 4.0. [확인: KLUE 논문 Table 6, HF 카드] 일반 문장 NLI라서 한국어 판정 능력을 확인하는 정도로만 쓸 수 있다.
- K-FinHallu(arXiv 2605.29523, 2026-05): 한국 금융 멀티턴 RAG 환각 탐지. test 808(정상 404 / 환각 404). 원천은 AI-Hub "금융·법률 문서 기계독해" 데이터(dataSetSn=71610)이고, 금감원 약 72%, 소비자원 약 28%다. 환각은 GPT-4o와 Gemini가 주입했고, test는 사람이 수정했다. 이진 탐지 기준 GPT-5 F1 0.823, Gemini-2.5-Flash 0.860, GPT-4o 0.733. Claude는 평가되지 않았다. 논문에 "CC-BY-NC 4.0으로 공개"라고 적혀 있지만 **논문 본문과 HF에서 공개 URL을 찾지 못했다.** [확인: 논문 HTML] 공개되면 한국어 보조 지표로 검토할 만하다. 다만 근거가 공시가 아니고, 형식이 대화 응답 환각 탐지라 어댑터가 꽤 필요하다.
- chelsseeey/korean-factcheck-dataset(GitHub, 2026-09): 정책브리핑 "사실은 이렇습니다" 해명자료 190건에서 512쌍을 뽑았다. 라벨은 SUPPORTED 117 / REFUTED 229 / NEI 166이다. **라벨을 claude-sonnet-4-6이 자동으로 붙였고** 사람은 20건만 검수했다(19/20 일치). 정답이 "정부 입장" 기준이라는 점도 저자가 스스로 밝힌다. 이것으로 채점하면 다시 Claude가 채점하는 셈이라 지금 문제를 풀지 못한다. [확인]
- SNU팩트체크: 판정 메타데이터(5단계)가 있지만 공식 데이터셋 배포는 확인하지 못했다. 선행 연구들은 직접 크롤링했다(예: arXiv 2208.12482, 528건). [확인: 해당 논문 기술]
- HyperCLOVA 기반 한국어 Fact 검증 데이터 자동 생성(한글 및 한국어 정보처리 학술대회 2021, 전북대·네이버): LLM이 자동으로 만든 SUPPORTED/REFUTED 데이터다. 공개 여부는 확인하지 못했다 [미검증].
- X-FACT(ACL 2021): 25개 언어에 한국어는 없다. [확인: 논문 언어표]
- AI Hub '낚시성 기사 탐지' 데이터: 제목·본문 불일치 탐지라서 주장 검증이 아니다. [2차 출처, 미검증]
- KorFin-ASC: 금융 감성 분석이라 해당 없다(이번에 상세 확인 안 함).

---

## 3. 권고 실행안

1. **FinDVer RAG 설정, testmini 700건으로 시작한다.** 공식 top-10 문단을 근거로 쓰고, 엔진의 판정 코어만 돌린다(Opus 5.5 Batch 약 $13).
   - 보고할 것: 하위셋별 정확도(IE/MATH/KNOW), 판단불가 비율, 판단한 문항만의 정확도, 근거 인용 재현율(`relevant_context` 대비).
   - 같은 모델에 엔진 없이 프롬프트 1개만 쓴 결과를 대조군으로 함께 낸다.
2. 결과가 안정되면 **test 1,700건을 한 번** 돌려 논문 Table 3과 나란히 놓는다(Sonnet 5.5 Batch 약 $15, Opus 5.5 Batch 약 $31).
   - 프롬프트 조정은 testmini에서만 하고 test는 손대지 않는다.
   - 오염 가능성과 기준선이 2024년 모델이라는 점을 보고서에 적는다.
3. (선택) QuanTemp test 2,495건으로 숫자 주장 보조 지표를 낸다. 이때 3분류 출력 모드가 필요하다.
4. **외부 벤치마크와 별도로** 우리 과제 전체(뉴스 → 주장 → DART → 4라벨, 정정 후 일치 포함)를 재는 소규모 사람 라벨 세트를 만든다. Claude가 아닌 사람 2명이 따로 라벨을 붙이고 일치도(κ)를 함께 보고한다. 이것 없이 FinDVer 점수만 내면 "판정 코어는 외부 검증, 나머지는 여전히 자기 채점"이라는 비판이 남는다.

## 4. 출처

- FinDVer: https://arxiv.org/abs/2411.05764 , https://aclanthology.org/2024.emnlp-main.818/ , https://github.com/yilunzhao/FinDVer
- QuanTemp: https://arxiv.org/abs/2403.17169 , https://github.com/factiverse/QuanTemp
- Fin-Fact: https://arxiv.org/abs/2309.08793 , https://github.com/IIT-DM/Fin-Fact
- AVeriTeC: https://github.com/MichSchli/AVeriTeC , https://arxiv.org/abs/2410.23850 , https://aclanthology.org/2025.fever-1.15 , https://huggingface.co/chenxwh/AVeriTeC
- FEVER: https://fever.ai/dataset/fever.html , https://huggingface.co/datasets/fever/fever
- FEVEROUS: https://github.com/Raldir/FEVEROUS , https://huggingface.co/datasets/fever/feverous
- TabFact: https://github.com/wenhuchen/Table-Fact-Checking
- SciFact: https://github.com/allenai/scifact
- ClaimDecomp: https://github.com/jifan-chen/subquestions-for-fact-checking
- LLM-AggreFact: https://huggingface.co/datasets/lytang/LLM-AggreFact , https://llm-aggrefact.github.io
- FinNLI: https://arxiv.org/abs/2504.16188 , https://aclanthology.org/2025.findings-naacl.257
- FinanceBench: https://huggingface.co/datasets/PatronusAI/financebench
- DocFinQA: https://huggingface.co/datasets/kensho/DocFinQA
- Fin-RATE: https://arxiv.org/abs/2602.07294 , https://huggingface.co/datasets/GGLabYale/Fin-RATE
- FinVerBench: https://arxiv.org/abs/2605.29586
- FISCAL: https://arxiv.org/abs/2511.19671
- KLUE: https://arxiv.org/abs/2105.09680 , https://huggingface.co/datasets/klue/klue
- K-FinHallu: https://arxiv.org/abs/2605.29523
- korean-factcheck-dataset: https://github.com/chelsseeey/korean-factcheck-dataset
- X-FACT: https://arxiv.org/abs/2106.09248 , https://github.com/utahnlp/x-fact
- SNU팩트체크 기반 연구: https://arxiv.org/abs/2208.12482
- HyperCLOVA 한국어 Fact 검증: https://koreascience.kr/article/CFKO202130060577804.pdf
