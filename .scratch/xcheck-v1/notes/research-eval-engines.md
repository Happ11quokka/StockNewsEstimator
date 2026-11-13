# 외부 평가 엔진·방법론 조사 — 자체 채점에서 벗어나기

- 조사일: 2026-11-13 (웹 1차 출처 기준)
- 질문: 엔진(Claude Sonnet)을 Claude Opus 판정자 라벨로 채점하고, 감사도 대부분 Claude가 했다. 이 구조 밖에 있는 기성 평가기·방법론으로 무엇을 쓸 수 있나?
- 표기: **[확인]** 1차 출처(논문·공식 리포·모델 카드·공식 문서)에서 직접 확인 / **[부분]** 일부만 확인 / **[미확인]** 기억이나 2차 출처에 의존. 따로 표기가 없으면 [확인]이다.

---

## 0. 결론 요약

1. **지금 숫자가 좋게 나오는 이유는 세 가지가 겹쳐서다.** (a) 엔진과 판정자가 같은 계열(Claude)이다. (b) 둘이 같은 라벨 가이드를 쓴다. (c) 사람 정답(gold)이 없다. 문헌은 (a)를 "self-preference / preference leakage"로 정량 확인했다(§3.1). (b)와 (c)는 판정자를 다른 회사 모델로 바꿔도 해결되지 않는다. **사람이 라벨링한 정답 세트를 만드는 것이 첫 번째 조치**이고, 다른 평가기는 모두 그 세트로 먼저 검증한 뒤에 써야 한다(JUDGE-BENCH의 권고, §3.3).
2. **영어용 기성 근거 평가기(MiniCheck, HHEM, AlignScore, TRUE, Granite Guardian, Lynx, Glider, Prometheus 2, Azure groundedness)는 한국어 근거·주장에 그대로 쓸 수 없다.** 모델 카드가 모두 English로 표기돼 있다. 직접 확인해 보니 Flan-T5 계열(MiniCheck-FT5, HHEM-2.1-Open, ALCE가 쓰는 TRUE-T5)은 **한글을 전부 `<unk>`로 바꾸고 숫자만 남긴다**(§2). 이 모델들의 점수는 한국어 입력에 대해 의미가 없다.
3. **금액·매출액 대비 비율·계약기간·일자 주장은 LLM 없이 규칙으로 판정할 수 있다.** 단위(억/조/백만원)와 날짜를 정규화한 뒤 DART 필드와 비교하는 결정론적 검사기가 가장 독립적인 2차 평가기다. 이 프로젝트 주장의 상당 부분이 여기에 해당한다.
4. **텍스트 필드(상대방, 계약 내용)와 인용 지지 여부**는 서로 다른 회사의 모델로 배심원단(jury, PoLL 방식)을 꾸려 판정한다. 예: OpenAI 모델 + Google 모델 + 한국어를 지원하는 오픈 웨이트 모델(Qwen3 등), 다수결. 2,000개 주장 기준 API 비용은 비추론 모드에서 판정자 1개당 대략 4~22달러, 추론 모드에서 27~84달러다(§4.2). 실제로 가장 큰 비용은 사람 정답 세트를 만드는 데 드는 25~40인시다.
5. 통계 보고 방식도 바꾼다. 사람 정답과의 일치도는 κ/α로 보고하고, 신뢰구간은 기사 단위 클러스터 부트스트랩으로 구한다. 판정자 라벨 2,000개와 사람 라벨 약 250개를 함께 쓰는 Prediction-Powered Inference(PPI)로 편향을 보정한다(§3.4).

---

## 1. 기성 근거·귀속(attribution)·주장 지지 평가기

공통 전제: 아래 평가기의 출력은 거의 모두 **이진(지지/비지지)** 또는 0~1 점수다. 우리 라벨 4종(일치 / 불일치 / 정정 후 일치 / 판단불가)과 맞추려면 다음처럼 매핑해야 한다.
- 일치 → supported
- 불일치 → contradicted
- 판단불가 → not-enough-info
- 정정 후 일치 → 정정본 공시를 근거로 넣었을 때 supported, 그리고 원공시 대비 변경이 있었는지를 별도 규칙으로 확인

이진 평가기는 불일치와 판단불가를 구분하지 못한다. 3-way NLI(entailment/neutral/contradiction)나 LLM 판정자가 필요한 이유다. 공시의 시점(as-of)과 정정 이력을 이해하는 기성 평가기는 찾지 못했다.

### 1.1 비교표

| 평가기 | 무엇을 채점 | 입력 | 라이선스 / 유지보수 | 로컬·무료 | 한국어 | 숫자 | 공개 성능 |
|---|---|---|---|---|---|---|---|
| **MiniCheck** (Tang, Laban, Durrett, EMNLP 2024) | 문장 단위 주장이 문서로 지지되는가. 이진 라벨과 확률 | (document, claim). 여러 문장 주장은 문장으로 쪼개서 넣으라고 권장 | 리포 Apache-2.0. FT5 모델 카드 MIT. 최근 push 2025-08 | 예. RoBERTa/DeBERTa/Flan-T5-L(0.8B)은 CPU/MPS에서 돌아감 | 아니오. 모델 카드 en. FT5는 한글이 `<unk>`가 됨(§2) | 학습 데이터에 숫자 오류 합성이 포함됨 [부분] | LLM-AggreFact 평균: MiniCheck-FT5 75.0. 저자는 "GPT-4 수준, 비용 400배 저렴"이라고 주장 |
| **Bespoke-MiniCheck-7B** | 위와 같음 | 위와 같음. 32K 토큰까지 청크 없이 처리 | **CC BY-NC 4.0**. 상업 이용은 별도 라이선스 필요 | 예. Ollama 지원. vLLM 경로는 Linux 전용 | 모델 카드 en. 베이스 InternLM2.5-7B는 중·영 중심이고 한국어 성능은 미검증 | [미확인] | LLM-AggreFact 77.4. Claude-3.5 Sonnet 77.2, gpt-4o 75.9보다 높음 |
| **AlignScore** (Zha et al., ACL 2023) | 두 텍스트 간 사실 일관성. 0~1 점수 | (context, claim). context는 약 350토큰 청크로 나누고 claim은 문장별로 쪼갬 | MIT. 최근 push 2024-03, 사실상 정체 | 예. RoBERTa-base/large | 아니오. 영어 spaCy 문장분리를 쓰고 영어 학습 | 약함 [미확인] | SummaC 벤치마크 AUC 88.6, TRUE 83.8 (large) |
| **Vectara HHEM-2.1-Open** | premise가 hypothesis를 지지하는가. 0~1 점수 | (premise, hypothesis) 쌍과 프롬프트 템플릿 | Apache-2.0. 카드 갱신 2026-10 | 예. CPU 600MB 미만, 2k 토큰에 약 1.5초 | **아니오.** flan-t5-base 기반이라 한글이 `<unk>`가 됨(§2). 상용 HHEM-2.3은 "11개 언어"라고 하지만 한국어 포함 여부 미확인이고 Vectara 플랫폼에서만 제공 | [미확인] | AggreFact-SOTA 76.55, RAGTruth-Summ 64.42, RAGTruth-QA 74.28 (균형 정확도) |
| **TRUE T5-11B** (`google/t5_xxl_true_nli_mixture`). ALCE의 citation recall/precision 판정기 | NLI 함의 여부(1/0) | "premise: … hypothesis: …" | Apache-2.0. 2023-03 이후 갱신 없음 | 11B라 GPU가 필요함 | **아니오.** T5 어휘를 쓰므로 한글이 `<unk>`가 됨 [부분: 같은 어휘라고 추론] | 약함 | Granite Guardian 카드 기준 TRUE 벤치 평균은 비교용 지표로만 쓰임 |
| **ALCE 방법론** (Gao et al., EMNLP 2023) | citation recall: 인용 문서를 합쳤을 때 문장을 함의하는가. citation precision: 각 인용이 필요한가(혼자서 함의하거나, 빼면 함의가 깨지는가) | 문장과 인용 문서 목록 | MIT. 2024-10 이후 정체 | 판정기만 바꾸면 그대로 쓸 수 있음 | 판정기에 따라 다름 | — | 우리 "인용 정밀도" 정의를 ALCE 정의에 맞추면 외부와 비교할 수 있다 |
| **AttributionBench** (Li et al., ACL 2024 Findings) | 평가기가 아니라 귀속 평가기를 시험하는 벤치마크 | (question, claim, references) → attributable / not | 리포 라이선스 표기 없음 | — | 영어 | — | 파인튜닝한 GPT-3.5도 macro-F1 약 80%. 오류 대부분은 "미묘한 정보 처리 실패"에서 나옴 → 귀속 판정 자체가 어려운 과제라는 근거 |
| **SummaC** (Laban et al., TACL 2022) | 요약과 원문의 문장 단위 NLI 일관성 | (document, summary) | Apache-2.0. 2025-01 push | 예 | 영어 NLI 기반 | 약함 | 요약 일관성 벤치마크 [미확인 수치] |
| **FActScore** (Min et al., EMNLP 2023) | 생성문을 원자 사실로 쪼갠 뒤, 지식원(위키)이 지지하는 비율 | 생성문과 지식 소스 | MIT. 2025-04 push | 일부. LLM 호출 필요 | 영어·위키 전제 | — | 장문 전기 생성 평가용이다. 우리처럼 공시 필드와 대조하는 과제에는 구조만 참고할 만함 |
| **RAGAS Faithfulness** | 응답 주장 중 컨텍스트로 지지되는 비율 | (response, retrieved_contexts) | Apache-2.0. 리포가 `vibrantlabsai/ragas`로 이전됨, 최근 push 2026-02 | LLM 판정자를 지정해야 함. `FaithfulnesswithHHEM` 변형도 있음 | 판정 LLM에 따라 다름. HHEM 변형은 한국어 불가 | — | 별도 정확도 보고 없음. **LLM 판정자를 감싼 래퍼**라서 Claude를 지정하면 같은 문제가 반복됨 |
| **DeepEval FaithfulnessMetric** | claims 추출 → truths 대조 → 모순되지 않는 비율. 판단이 애매한 주장은 옵션으로 감점 | (input, actual_output, retrieval_context) | Apache-2.0. 매우 활발(2026-11 push) | 판정 LLM을 임의로 지정 가능. 자체 소형 판정기 "Jev" 모드도 있음 | 판정 LLM에 따라 다름 | — | LLM-AggreFact에 "Jev 1.13.0" 78.7이 올라 있음 [부분: Jev가 DeepEval의 그 모델인지는 미확인] |
| **TruLens** groundedness | LLM CoT 판정(`groundedness_measure_with_cot_reasons`) 또는 HF NLI(`groundedness_measure_with_nli`, RoBERTa-large NLI 사용). HHEM 래퍼도 있음 | (source, statement) | MIT. 활발(2026-11 push) | NLI 경로는 로컬 가능 | NLI 모델이 영어 전용 | — | — |
| **Google Vertex AI Check Grounding API** | 답변 후보가 facts로 지지되는 정도(support score 0~1), 주장별 점수, 인용 청크 | 답변 4,096토큰 이하, facts 200개 이하(각 1만 자 이하) | 상용 API. 목표 지연 500ms 미만 | 아니오(유료). 1,000 답변 문자당 0.00075달러 | **문서에 지원 언어가 명시돼 있지 않음 [미확인]** | — | 공개 벤치 수치 없음. **모순(contradiction)을 따로 출력하지 않음**: 부분 지지도 비지지로 계산 |
| **Azure AI Content Safety groundedness detection** | 근거 없는 구간 탐지, 추론 모드, 교정 기능 | text와 groundingSources. 도메인(Medical/Generic), 과제(Summarization/QnA) | 상용. **2027-04-30 서비스 종료 공지** | 아니오 | **영어만 지원**(문서에 명시) | 문서 예시에 숫자 교정이 있음 | — → **제외 권장** |
| **Patronus Lynx 8B/70B** | RAG 환각 판정(PASS/FAIL과 근거) | (question, context, answer) | **CC BY-NC 4.0**(HF 카드) | 예(8B) | 카드 en | HaluBench에 금융 도메인 포함 | HaluBench는 1.5만 건 |
| **Patronus Glider** | 루브릭 기반 범용 판정기(3.8B) | 사용자 정의 루브릭 | **CC BY-NC 4.0** | 예 | 카드 en | — | [미확인] |
| **Prometheus 2** (7B, 8x7B) | 루브릭 기반 직접 평가(1~5점)와 쌍대 비교 | 지시문, 응답, 참조답, 루브릭 | **Apache-2.0**. 리포 2025-04 push | 예 | 카드 en | — | 원 논문(Kim et al., 2024)은 GPT-4 판정과의 상관을 보고 [미확인 수치] |
| **IBM Granite Guardian 3.3 8B** | groundedness, context relevance, answer relevance 판정과 근거(think 모드) | `documents=[{doc_id,text}]`와 assistant 응답, `criteria_id="groundedness"` | **Apache-2.0**. 2025-08 공개 | 예. vLLM, Ollama, llama.cpp | **영어만**("trained and tested only on English") | — | LLM-AggreFact 76.1~76.5, TRUE 77.3~77.7 |
| **FactCG-DeBERTa-L** (0.4B) | 문서-주장 지지 여부 | (document, claim) | MIT | 예 | DeBERTa-v3 어휘에 한글 음절 토큰이 1,123개 있지만 학습은 영어 [부분] | — | LLM-AggreFact 75.6 |
| **mDeBERTa-v3-base-xnli-multilingual-nli-2mil7** (MoritzLaurer) | 3-way NLI(entailment / neutral / contradiction) | (premise, hypothesis). 512토큰 이하 | MIT | 예. CPU로 충분 | **예.** 카드 언어 태그에 ko가 있음. 다국어 NLI 학습 | 약함. 숫자 비교는 일반 NLI의 알려진 약점 [미확인: 이 모델로 직접 측정하지 않음] | XNLI 기반 [수치 미확인] |

LLM-AggreFact 리더보드 상위권(2026-11-13 조회): nimble-v4-max 79.5, Clef 79.0, Decider v1.2 78.7, Jev 78.7, Bespoke-MiniCheck-7B 77.4, Claude-3.5 Sonnet 77.2, Granite Guardian 3.3 76.5, gpt-4o 75.9, FactCG 75.6, MiniCheck-FT5 75.0. **이 벤치마크를 구성하는 11개 데이터셋(AggreFact-CNN/XSum, TofuEval MediaS/MeetB, WiCE, REVEAL, ClaimVerify, FactCheck-GPT, ExpertQA, LFQA, RAGTruth)은 모두 영어 원천이다.** [부분: 리더보드 페이지에 언어가 따로 적혀 있지 않아 데이터셋 구성으로 판단함] 그래서 이 점수로 한국어 성능을 추정할 수 없다.

### 1.2 한국어 쪽에서 찾은 것

- **K-FinHallu** (Cho et al., arXiv 2605.29523, 2026-05): 한국 금융 문서로 만든 멀티턴 RAG 환각 탐지 벤치마크. 8B 모델을 이 데이터로 파인튜닝하면 프런티어 LLM과 비슷한 성능이 나오고, "정당한 판단 보류(abstention)"가 모든 모델에서 가장 약한 축이라고 보고한다. 우리 라벨의 **판단불가**에 해당하는 축이다. 데이터·코드 공개 여부는 abstract 페이지에서 확인되지 않았다. 2차 요약에 따르면 Gemini-2.5-Flash F1 0.860, GPT-5 0.823이다 [미확인: 본문 미열람].
- **K-HALU** (Seo & Lim, ICLR 2025): 한국어 지식 문서(뉴스, 잡지, 도서) 기반 환각 탐지 벤치마크. "오픈소스 LLM은 한국어 환각 탐지에 여전히 어려움을 겪는다"고 보고한다.
- **KUDGE** (Son et al., arXiv 2409.11239): 사람 주석 5,012개로 만든 한국어 judge 메타평가 데이터셋. 판정자의 영어 평가 능력이 한국어로 상당 부분 옮겨가지만 **"사실 오류와 문화적 왜곡을 감점하지 못하는 경우가 많다"**고 보고한다. 사실 대조가 핵심인 우리 과제에 직접 해당하는 경고다.
- **Fu & Liu, "How Reliable is Multilingual LLM-as-a-Judge?"** (arXiv 2505.12201, 2025): 25개 언어에서 judge 간 Fleiss' κ 평균이 약 0.3이다. 다국어 학습이나 모델 크기로는 개선되지 않았고, 앙상블로 개선했다.
- 한국어 전용으로 공개된 오픈 근거 평가 **모델**(MiniCheck/HHEM의 한국어판)은 찾지 못했다(검색 2회, 완전한 조사는 아님).

---

## 2. 직접 확인: 영어 평가기의 토크나이저는 한국어를 읽지 못한다

HF에서 토크나이저만 받아 같은 문장을 넣어 봤다. (`삼성전자는 2026년 11월 1일 1,234억원 규모의 공급계약을 체결했다고 공시했다. 매출액 대비 5.2%`)

- **`google/flan-t5-base`**(HHEM-2.1-Open의 베이스, MiniCheck-FT5와 TRUE-T5도 같은 T5 어휘 계열): 어휘 32,100개 중 한글 토큰이 0개이고 byte fallback도 없다. 디코딩 결과는 `" 2026 11 1 1,234    .   5.2%"`로, **한글 단어 전부가 `<unk>`(id 2)가 되고 숫자만 남는다.** 이런 모델은 "삼성전자 1,234억"과 "LG전자 1,234억"을 구분할 수 없다.
- **MiniCheck-DeBERTa-v3-Large**: 어휘 128,000개 중 한글 토큰이 1,123개로 거의 음절 단위이고, 문장이 음절로 잘게 쪼개진다. 읽을 수는 있지만 모델은 영어로만 학습됐다. 정확도는 사람 정답으로 측정하기 전에는 알 수 없다.
- RoBERTa 계열(AlignScore, MiniCheck-RoBERTa)은 byte-level BPE라서 `<unk>`는 생기지 않지만 한국어 사전학습이 없다 [미확인: 직접 측정하지 않음].

→ **T5 기반 평가기 3종(HHEM-Open, MiniCheck-FT5, TRUE)은 한국어 원문에는 쓰면 안 된다.** 쓰려면 근거와 주장을 정규화한 영어 템플릿으로 바꿔야 한다. 예: `Counterparty: Samsung Electronics; Amount: 123,400,000,000 KRW` 이 방식은 §4.3에 제안으로 적었고, 효과는 검증되지 않았다.

---

## 3. LLM-as-judge를 믿을 만하게 만드는 방법론

### 3.1 자기 선호·같은 계열 편향

- **Panickssery, Bowman, Feng (NeurIPS 2024)**, "LLM Evaluators Recognize and Favor Their Own Generations": GPT-4와 Llama 2는 파인튜닝 없이도 자기 출력을 다른 모델·사람의 출력과 우연 이상으로 구분한다. 자기 인식 능력과 자기 선호 편향의 크기는 선형으로 상관한다. 사람은 두 출력을 같은 품질로 평가했는데도 LLM은 자기 출력을 더 높게 줬다(요약 과제).
- **Wataoka, Takahashi, Ri (arXiv 2410.21819, 2024)**: GPT-4에서 유의한 자기 선호를 확인했다. 원인은 **퍼플렉시티가 낮은(모델에게 익숙한) 텍스트를 선호하는 경향**이다. 같은 계열 모델끼리는 문체·표현 분포가 비슷하므로 Opus 판정자가 Sonnet의 표현을 익숙하게 여길 위험이 있다 [추론].
- **Li et al., "Preference Leakage" (ICLR 2026 채택, arXiv 2502.01534)**: 생성기와 판정자가 같은 모델이거나, 상속 관계이거나, **같은 계열**이면 판정자가 관련 모델 쪽으로 편향된다. 이 편향은 기존에 알려진 편향보다 **탐지하기 어렵다**. 우리 구조(Sonnet 엔진, Opus 판정자)가 이 논문의 "same family" 유형에 해당한다.
- **Verga et al. (2024) PoLL**: GPT-4는 Chatbot Arena에서 다른 GPT-4 변형을 실제 4위인데 2위로 매겼다(intra-model bias).

### 3.2 다양한 모델로 꾸린 배심원단 (PoLL)

- Verga et al., "Replacing Judges with Juries" (arXiv 2404.18796, 2024): 서로 다른 계열의 소형 모델 3개(Command R, Claude 3 Haiku, GPT-3.5)로 판정단을 구성했다. 이진 QA 판정은 **다수결(max voting)**, 1~5점은 **평균**으로 합쳤다. 사람 라벨과의 Cohen's κ는 NQ 0.763(GPT-4 단독 0.627), TQA 0.906(0.841), HPQA 0.867(0.830)이다. 비용은 GPT-4 Turbo의 약 1/7이다.
- 같은 논문에서 GPT-4 단독 판정의 κ가 프롬프트에 따라 0.518에서 0.725까지 흔들렸다. 판정자 하나에 프롬프트 하나인 구조는 프롬프트에 민감하다는 근거다.
- 다국어 환경에서도 앙상블이 judge 일관성을 높였다(Fu & Liu 2025).

### 3.3 사람 정답 대비 보정과 일치도 지표

- **Bavaresco et al. (ACL 2025) JUDGE-BENCH**: 20개 과제, 11개 LLM을 비교했더니 모델과 데이터셋에 따라 편차가 컸다. 결론은 **"평가자로 쓰기 전에 사람 판단으로 신중하게 검증하라"**이다. 과제별로 검증해야 한다.
- **Thakur et al. (GEM² @ ACL 2025) "Judging the Judges"**: 퍼센트 일치만으로는 부족하다. 일치율이 높아도 점수가 크게 다를 수 있다. 판정자에게는 **관대함(leniency) 편향**이 있다. 최상위 판정자도 사람 간 일치도에는 못 미쳤다.
- 지표 선택 [일반 통계 지식, 출처 미열람]:
  - 판정자 1명과 사람 1명: **Cohen's κ** (라벨이 순서 없는 4범주이므로 가중치 없이)
  - 평가자 3명 이상(배심원 각 모델, 사람 2명): **Fleiss' κ** 또는 **Krippendorff's α**(nominal). α는 결측을 허용하므로 일부 항목만 이중 라벨링한 경우에 맞는다. Krippendorff의 관례 기준은 α ≥ 0.8이면 신뢰, 0.667~0.8이면 잠정적 결론만 [미확인: 원전 미열람].
  - 클래스 불균형이 크면 κ가 낮게 나오는 역설이 있으므로 **클래스별 혼동행렬을 함께 보고**한다.
- Shankar et al. (UIST 2024) "Who Validates the Validators?": 출력을 보면서 평가 기준이 바뀌는 "criteria drift"가 일어난다 [미확인: 이번에 원문 미열람]. → 라벨 가이드를 고치는 데 쓴 항목은 최종 평가 세트에서 빼야 한다.
- Zheng et al. (NeurIPS 2023 D&B) MT-Bench: 위치·장황함·자기 강화 편향을 정리했고, 위치를 바꿔 두 번 판정하라고 권한다 [미확인: 이번에 원문 미열람]. 우리 과제는 단일 항목 분류라 위치 편향보다 **엔진 출력에 끌려가는 앵커링**이 더 문제다.

### 3.4 신뢰구간과 소량의 사람 라벨 활용

- **Prediction-Powered Inference** (Angelopoulos, Bates, Fannjiang, Jordan, Zrnic; arXiv 2301.09633, Science 2023 게재 [부분: 게재지는 arXiv 페이지에서 미확인]): 예측(여기서는 판정자 라벨)이 많고 정답(사람 라벨)이 적을 때, 정답 일부로 예측의 편향을 보정해 **타당한 신뢰구간**을 만든다. 예측이 정확할수록 구간이 좁아진다. 파이썬 패키지 `ppi_py`(MIT, 2026-04 push).
- **Boyeau et al. "AutoEval Done Right"** (arXiv 2403.07008): PPI를 모델 평가에 적용했다. GPT-4 라벨로 사람 라벨의 유효 표본을 최대 50% 늘렸다.
- **부트스트랩**: 한 기사에서 주장 여러 개가 나오므로 주장끼리 독립이 아니다. **기사 단위로 다시 뽑는 클러스터 부트스트랩**으로 macro-F1과 인용 정밀도의 95% CI를 보고한다 [일반 통계 관행, 특정 출처 미열람].

### 3.5 이 프로젝트에 적용할 권고

1. **사람 정답 세트**: 2,000개 중 약 250개를 층화 추출한다. 희소 라벨(불일치, 정정 후 일치, 판단불가)은 라벨별 최소 40~50개가 되도록 과표집한다. 계산 근거: 정확도 0.9 근처를 ±0.04(95%)로 추정하려면 약 216개가 필요하다. **사람 2명이 독립적으로** 라벨링하고 κ/α를 보고한다. 불일치 항목은 조정(adjudication)해서 최종 gold로 삼는다.
2. **블라인드**: 사람과 2차 판정자는 엔진의 라벨·근거·인용을 보지 않고 (기사 주장, 해당 시점의 DART 공시 원문)만 보고 라벨을 단다. 인용 정밀도는 별도 단계에서 "이 인용 필드가 이 주장을 지지하는가"만 묻는다.
3. **가이드 동결**: 라벨 가이드 v1을 고정하고, 가이드를 튜닝할 때 쓴 항목과 최종 평가 항목을 분리한다. 가이드를 바꾸면 버전을 기록하고 처음부터 다시 측정한다.
4. **판정자 독립성**: 판정자 모델은 엔진과 다른 회사 모델로 구성한다. 모델 ID와 버전을 고정하고 temperature는 0으로 둔다.
5. **보고 방식**: 각 평가기(Opus 판정자, 배심원단, 결정론 검사기, NLI)와 **사람 gold** 사이의 κ와 혼동행렬. 엔진 대 gold의 macro-F1과 클러스터 부트스트랩 CI. 2,000개 전체 수치는 PPI로 보정한 값과 CI. 기존 "Opus 판정자 대비 F1"은 참고치로만 남긴다.
6. 기존 50개 감사는 Claude가 주로 했으므로 **독립 검증으로 계산하지 않는다**. 사람 gold 세트의 일부로 다시 라벨링한다.

---

## 4. 우리 엔진의 독립 2차 평가기 설계안

### 4.1 구성(제안)

| 층 | 대상 | 평가기 | 독립성 근거 |
|---|---|---|---|
| A. 결정론 검사기 | 금액, 매출액 대비 %, 계약 시작·종료일, 공시일·정정 여부 | 규칙 코드. 단위 정규화(원/천원/백만원/억/조, %, 날짜 형식), 허용 오차 규칙(예: 반올림 ±0.05%p)을 가이드에 명시 | LLM이 없다. 정정 후 일치는 DART 정정공시 이력(원공시 대비 변경 필드)으로 판정 |
| B. 교차 계열 배심원단 | 상대방명, 계약 내용, 그리고 A가 처리하지 못한 모든 주장의 4-way 라벨 | OpenAI 1개 + Google 1개 + 오픈 웨이트 1개(예: Qwen3, Apache-2.0, 한국어 포함 119개 언어). 다수결로 합치고 3표가 갈리면 "판정 불일치"로 사람에게 넘김 | 서로 다른 회사의 모델. PoLL 방식 |
| C. 인용 지지 판정 | 엔진이 인용한 DART 필드가 주장을 지지하는가(ALCE의 citation precision 정의 차용) | B의 배심원단, 그리고 보조로 다국어 3-way NLI(mDeBERTa-v3 xnli, ko 지원, MIT) | NLI는 LLM이 아니다. 단 숫자에 약하므로 A가 맡은 숫자 필드는 제외 |
| D. 사람 gold | 위 모든 평가기 검증 | 약 250개, 2인 독립 라벨링 | 최종 기준 |

- **MiniCheck, HHEM, Granite Guardian 같은 영어 전용 평가기는 1차 후보에서 뺀다.** 쓰고 싶다면 §4.3의 영어 템플릿화를 거친 뒤, D(사람 gold)로 정확도를 측정해서 배심원 수준이 나올 때만 보조로 넣는다.
- Google Check Grounding은 값은 싸지만 지원 언어가 미확인이고 모순을 별도로 출력하지 않는다. 우리 4범주를 만들 수 없어서 보조 신호 정도로만 쓸 수 있다. Azure groundedness는 영어 전용이고 2027-04 종료 예정이라 제외한다.

### 4.2 비용 추정 (~2,000 주장)

가정 [추정]: 주장 1개당 입력 약 3,000토큰(라벨 가이드 요약 약 1,500 + 기사 주장 + DART 근거 필드 약 1,500), 출력 약 400토큰(JSON 라벨과 짧은 근거). 판정자 1개당 입력 6.0M, 출력 0.8M 토큰이다. 추론 모드를 켜면 출력(사고 토큰 포함)이 주장당 약 3,000토큰으로 늘어난다고 가정했다. 가격은 2026-11-13에 공식 가격 페이지에서 조회한 표준 단가다. Batch는 양사 모두 50% 할인.

| 모델(조회 시점 공식 표기) | 단가 입력/출력 ($/1M) | 비추론 | 추론 모드 가정 | Batch(비추론) |
|---|---|---|---|---|
| OpenAI gpt-6.1-sol | 2.00 / 10.00 | 약 $20 | 약 $72 | 약 $10 |
| OpenAI gpt-5.4-mini | 0.75 / 4.50 | 약 $8 | 약 $32 | 약 $4 |
| Google Gemini 3.1 Pro Preview (200k 이하) | 2.00 / 12.00 | 약 $22 | 약 $84 | 약 $11 |
| Google Gemini 3.8 Flash | 0.75 / 3.75 (2027-01-01부터 1.50 / 7.50) | 약 $8 | 약 $27 | 약 $4 |
| Google Gemini 3.5 Flash-Lite | 0.30 / 2.50 | 약 $4 | 약 $17 | 약 $2 |
| 오픈 웨이트 로컬(Qwen3 등) | API 비용 0 | 전기·시간만 듦. 2,000건이면 로컬 GPU/Apple Silicon으로 수 시간 [미확인: 기기 사양에 따라 다름] | | |
| mDeBERTa NLI(로컬 CPU) | 0 | 수 분~수십 분 | | |
| Google Check Grounding | 1,000 답변 문자당 $0.00075 | 2,000 × 약 150자 ≈ **$0.25** | | |

- 배심원단 3개(OpenAI 상위 1개 + Gemini 상위 1개 + 로컬 오픈 웨이트)를 비추론 모드로 한 번 돌리면 **약 $40**, 추론 모드면 **약 $160**이다. 일관성을 보려고 3회 반복하면 3배가 된다. Batch를 쓰면 절반이다.
- **사람 gold**: 250개 × 2명 × 주장당 3~5분이면 **약 25~40인시**에 조정 시간이 더 든다. 이것이 전체 비용의 대부분이다.
- 주의: 위 모델명과 단가는 조회 시점의 페이지 그대로이며 품질 비교는 하지 않았다. Gemini 4 계열은 2026-12-01에, Gemini 3.8 Flash는 2027-01-01에 가격 변경이 공지돼 있다. 실행 직전에 다시 확인해야 한다.

### 4.3 한국어 관련 주의점

1. **영어 전용 평가기의 한국어 성능은 공개된 수치가 없다.** LLM-AggreFact, TRUE, HaluBench 점수를 우리 과제에 옮겨 적으면 안 된다.
2. **T5 계열(HHEM-Open, MiniCheck-FT5, TRUE)은 한글을 `<unk>`로 바꾼다**(§2에서 직접 확인). 숫자만 보고 판정하므로 상대방명이나 계약 내용 오류를 원천적으로 놓친다.
3. **LLM 판정자도 한국어 사실 오류를 놓치는 경향이 보고됐다**(KUDGE). 언어 간 judge 일관성도 κ 약 0.3 수준이다(Fu & Liu). → 배심원단도 반드시 사람 gold로 κ를 측정한 뒤에 써야 한다.
4. **숫자·단위**: "1,234억 원", "1234억", "123,400,000,000원", "백만원 단위 표기", "최근 사업연도 매출액 대비 5.2%"처럼 표기가 다양하다. NLI·LLM 모두 단위 환산 실수 위험이 있다 [일반 지식]. 그래서 숫자 필드는 결정론 검사기(A)가 맡는다.
5. **회사명·상대방명 표기 변이**: "(주)", "주식회사", 영문명, 해외 법인의 국문 음역, "비공개(영업비밀)" 처리. 이 정규화 규칙은 라벨 가이드에 명시하고 사람 gold에서 따로 집계해야 한다.
6. **번역 우회는 신중하게.** 기사와 공시를 통째로 영어로 번역해 영어 평가기에 넣으면 번역 오류(특히 고유명사와 숫자)가 섞인다. 차라리 구조화 필드를 정규화한 영어 템플릿(`Amount: 123400000000 KRW`)으로 바꾸는 편이 낫다. 다만 이 방법이 효과적인지는 검증되지 않았다.

---

## 5. 남은 불확실성 / 미확인

- K-FinHallu 본문(데이터 규모, 공개 여부, 모델별 수치)은 열람하지 못했다. 데이터가 공개돼 있다면 우리 2차 평가기 후보의 한국어 금융 성능을 미리 볼 수 있는 가장 가까운 외부 벤치다. 다음에 확인할 1순위.
- Google Check Grounding의 지원 언어: 문서에 명시가 없다.
- Vectara 상용 HHEM-2.3의 "11개 언어"에 한국어가 포함되는지: 미확인.
- Bespoke-MiniCheck-7B, Qwen3 등 오픈 웨이트 모델의 한국어 근거 판정 정확도: 공개 수치가 없어 사람 gold로 직접 측정해야 한다.
- 위 비용은 토큰 가정에 따른 추정이다. 실제 라벨 가이드와 근거 길이로 샘플 20개를 돌려 토큰 수를 실측하면 바로 고칠 수 있다.

---

## 6. 출처

평가기
- MiniCheck 논문: https://arxiv.org/abs/2404.10774 · 리포: https://github.com/Liyan06/MiniCheck
- LLM-AggreFact 리더보드: https://llm-aggrefact.github.io/
- Bespoke-MiniCheck-7B: https://huggingface.co/bespokelabs/Bespoke-MiniCheck-7B
- HHEM-2.1-Open: https://huggingface.co/vectara/hallucination_evaluation_model
- AlignScore: https://github.com/yuh-zha/AlignScore
- ALCE 평가 코드(`AUTOAIS_MODEL="google/t5_xxl_true_nli_mixture"`, citation_rec/prec): https://github.com/princeton-nlp/ALCE/blob/main/eval.py
- TRUE NLI 모델: https://huggingface.co/google/t5_xxl_true_nli_mixture
- AttributionBench: https://arxiv.org/abs/2402.15089 · https://github.com/OSU-NLP-Group/AttributionBench (ACL 2024 Findings)
- SummaC: https://github.com/tingofurro/summac · FActScore: https://github.com/shmsw25/FActScore
- RAGAS Faithfulness: https://docs.ragas.io/en/stable/concepts/metrics/available_metrics/faithfulness/ (리포 이전: https://github.com/vibrantlabsai/ragas)
- DeepEval Faithfulness: https://deepeval.com/docs/metrics-faithfulness
- TruLens 소스(groundedness 함수): https://github.com/truera/trulens
- Google Check Grounding: https://docs.cloud.google.com/generative-ai-app-builder/docs/check-grounding · 가격: https://cloud.google.com/generative-ai-app-builder/pricing
- Azure groundedness detection: https://learn.microsoft.com/en-us/azure/ai-services/content-safety/concepts/groundedness
- Patronus Lynx: https://arxiv.org/abs/2407.08488 · https://huggingface.co/PatronusAI/Llama-3-Patronus-Lynx-8B-Instruct-v1.1 · Glider: https://huggingface.co/PatronusAI/glider
- Prometheus 2: https://github.com/prometheus-eval/prometheus-eval · https://huggingface.co/prometheus-eval/prometheus-7b-v2.0
- Granite Guardian 3.3: https://huggingface.co/ibm-granite/granite-guardian-3.3-8b
- FactCG: https://huggingface.co/yaxili96/FactCG-DeBERTa-v3-Large
- mDeBERTa 다국어 NLI: https://huggingface.co/MoritzLaurer/mDeBERTa-v3-base-xnli-multilingual-nli-2mil7
- Qwen3: https://qwenlm.github.io/blog/qwen3/

한국어
- K-FinHallu: https://arxiv.org/abs/2605.29523
- K-HALU: https://proceedings.iclr.cc/paper_files/paper/2025/hash/cfcadfe84ee49908cde1fc2992c38d20-Abstract-Conference.html
- KUDGE: https://arxiv.org/abs/2409.11239 · https://huggingface.co/datasets/HAERAE-HUB/KUDGE
- Multilingual LLM-as-a-Judge: https://arxiv.org/abs/2505.12201

방법론
- Panickssery et al. NeurIPS 2024: https://arxiv.org/abs/2404.13076 · https://papers.nips.cc/paper_files/paper/2024/hash/7f1f0218e45f5414c79c0679633e47bc-Abstract-Conference.html
- Wataoka et al. 2024: https://arxiv.org/abs/2410.21819
- Preference Leakage (ICLR 2026): https://arxiv.org/abs/2502.01534
- PoLL (Verga et al. 2024): https://arxiv.org/abs/2404.18796
- JUDGE-BENCH (ACL 2025): https://arxiv.org/abs/2406.18403
- Judging the Judges (GEM² 2025): https://arxiv.org/abs/2406.12624
- PPI: https://arxiv.org/abs/2301.09633 · https://github.com/aangelopoulos/ppi_py
- AutoEval Done Right: https://arxiv.org/abs/2403.07008
- [미열람, 기억 기반] Zheng et al. 2023 MT-Bench https://arxiv.org/abs/2306.05685 · Shankar et al. 2024 https://arxiv.org/abs/2404.12272

가격(2026-11-13 조회)
- OpenAI: https://developers.openai.com/api/docs/pricing
- Gemini: https://aistudio.google.com/docs/pricing
