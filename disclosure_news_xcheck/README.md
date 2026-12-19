# 공시·뉴스 교차검증 에이전트 (xcheck v1)

**기사가 말한 숫자가 공시와 맞는지, 기준일까지 공개된 DART 공시만으로 판정하고 근거 접수번호를 붙여 돌려주는 엔진.**

2026-2학기 금융인공지능실무 프로젝트. 발표자료(기획): [`docs/presentation/발표자료_공시뉴스_교차검증_에이전트.pdf`](docs/presentation/발표자료_공시뉴스_교차검증_에이전트.pdf)

> 상위 레포의 앞선 두 작업(2025 논문, 2026 룩어헤드 감사)은 "뉴스 감성으로 수익률을 맞힐 수 있는가"를 다뤘습니다. 정정 엔진 기준으로 세그먼트 알파는 모두 p>0.1로 유의하지 않았습니다. 그래서 이 프로젝트는 질문을 "뉴스가 말한 것을 공시로 확인할 수 있는가"로 바꿨습니다. 감사에서 얻은 원칙 두 가지(시각은 항상 KST로 저장해 미래 정보를 섞지 않는다, 종목코드는 6자리 문자열로 조인한다)를 하드 규칙으로 가져왔습니다.

---

## 무엇을 하나

```
$ uv run xcheck verify --as-of 2023-07-04 --title "삼성바이오, 화이자와 1조2천억 규모 계약" --text "..."
```

| 기사 주장 | 근거 공시 | 판정 | 사유 |
|---|---|---|---|
| "화이자와 약 1조2천억 원 규모 계약" | 단일판매·공급계약 9,227억 + 같은 날 정정 증액 2,543억 | **정정 후 일치** | 원공시만으로는 범위 밖, 같은 날 정정을 합치면 1.18조 → "1조2천억" 반올림 범위 |

- 판정 라벨: **일치 / 불일치 / 정정 후 일치 / 판단불가**. 판정마다 근거 공시(접수번호·필드·값·접수일), 사유, 사후 정정 플래그가 붙습니다.
- 대상 필드: 계약금액, 매출액 대비 비율, 계약기간, 계약상대방, 계약 내용 (단일판매·공급계약체결과 그 정정·해지 공시)
- as-of 규칙: 기준일(기사 발행일, KST) 이후 접수된 공시는 근거로 쓰지 않습니다. DART 접수일은 날짜 단위라 같은 날 공시는 허용합니다.
- 전망·추정, 여러 계약의 누적·합계 같은 주장은 억지로 판정하지 않고 판단불가로 둡니다.

<p align="center">
  <img src="docs/presentation/xcheck_example.svg" alt="교차검증 판정 예시 — 삼성바이오로직스·화이자 2023-07-04" width="900" />
</p>

---

## Architecture

### 목표 구조 (발표자료 기준)

발표에서 제시한 최종 그림입니다. 공시 Agent와 뉴스 Agent가 근거를 모으고, 교차 검증 → 리스크 분석 → 리포트 작성 → 인용·숫자 검증(as-of 게이트)을 LangGraph 루프로 돌립니다.

<p align="center">
  <img src="docs/presentation/target_pipeline.png" alt="목표 파이프라인 — 수집·적재 배치와 LangGraph 에이전트 그래프" width="900" />
</p>

<details>
<summary>서비스 아키텍처 (Docker Compose · FastAPI · LangGraph · 데이터/배치 계층)</summary>

<p align="center">
  <img src="docs/presentation/target_service_architecture.png" alt="목표 서비스 아키텍처" width="850" />
</p>

draw.io 원본: [`docs/presentation/target_architecture.drawio`](docs/presentation/target_architecture.drawio)
</details>

### v1에서 실제로 만든 범위

v1은 위 그림의 핵심 노드인 **교차 검증**을 먼저 떼어 내 엔진으로 만들고, 그 판정이 처음 보는 데이터에서도 맞는지 증명하는 데 집중했습니다. LangGraph 루프, 리포트 생성, 리스크 분석, 주가 반응은 v1 범위 밖입니다([spec](.scratch/xcheck-v1/spec.md) Out of Scope).

```mermaid
flowchart LR
  A["기사 + 기준일(KST)"] --> B["① 주장 추출<br/>Claude Sonnet · JSON 스키마<br/>원문 span 필수"]
  B --> C["② 기업 식별<br/>종목코드 6자리 · 별칭"]
  C --> D["③ 후보 공시 조회 (결정론)<br/>같은 기업 · 공시일~+3일<br/>기준일 이후 제외"]
  DB[("DART 공급계약 DB<br/>체결 · 정정 · 해지")] --> D
  D --> E["④ 서술 판정 (LLM)<br/>상대방 · 계약 내용<br/>공시 span 기계 검사"]
  E --> F["⑤ 정정 연결<br/>재검색 1회 · 같은 날 합산"]
  F --> G["⑥ 숫자 판정 (결정론)<br/>표기 정밀도 반올림·절사<br/>억·조·백만원 · 기간 계산"]
  G --> H["판정 + 근거 접수번호 + 사유<br/>사후 정정 플래그"]
  H --> CLI["CLI: xcheck verify"]
  H --> API["FastAPI: POST /verify · GET /health"]
```

**결정 주체를 나눈 이유.** 트랜스포머 LLM은 숫자를 토큰 조각으로 다뤄서 금액 비교와 단위 환산에서 틀리기 쉽습니다. 그래서 LLM은 문장 이해(주장 추출, 상대방 동일성)만 맡고, 금액·기간·as-of는 코드가 판정합니다. LLM이 낸 서술 판정도 공시 원문 구간(span)이 실제로 공시에 있어야 인정합니다.

### 평가 구조

```mermaid
flowchart TB
  S["사건 336개 (원공시+정정+해지+기사)<br/>2024-07-01 기준 시간 분할<br/>train 140 · dev 35 · test 161"] --> M["manifest 동결<br/>(사건 ID + SHA-256, 바뀌면 실행 거부)"]
  M --> R["run_eval(분할)"]
  R --> L1["숫자 정답<br/>정규식 + 규칙, LLM 없음<br/>엔진 코드 미사용 — 독립"]
  R --> L2["변형(메타모픽) 테스트<br/>정답이 구성상 정해진 사례 — 독립"]
  R --> L3["인용 유효성 · as-of 위반<br/>DART DB 기계 대조 — 독립"]
  R --> L4["Claude Opus judge 라벨<br/>같은 계열 참고치 — 독립 아님"]
  X["FinDVer (EMNLP 2024)<br/>전문가 정답 외부 벤치마크"] -.->|별도 명령| L5["판정 코어 · judge 외부 검증"]
  L1 & L2 & L3 --> G["통과 기준 runs/gate.json<br/>test 접근 최대 2회 (runs/test_access.jsonl)"]
```

처음에는 Opus judge가 만든 라벨로 엔진을 채점하려 했습니다. 하지만 judge와 엔진이 같은 Claude 계열이라 자기 채점이 됩니다. 그래서 첫 테스트 접근 전에 평가를 다시 설계해, **사람 검수도 다른 회사 모델도 쓰지 않고** 독립 지표만으로 통과 여부를 정하게 했습니다(spec Decisions log, ticket 16–19).

---

## 결과

### 중간 테스트 (test 접근 1/2, 커밋 `6a03ac8`, 통과 기준 v2 **통과**)

| 지표 (독립) | test | 95% CI | 같은 커밋 dev |
|---|---:|---|---:|
| 규칙 숫자 정답 macro-F1 | **0.849** | 0.758–0.892 | 0.796 |
| 숫자 판정 정밀도 (판정했을 때 맞는 비율) | **0.995** | 0.988–1.000 | 1.000 |
| 숫자 추출 재현율 (판정 대상 주장) | 0.882 | 0.853–0.909 | 0.969 |
| 변형 테스트 통과율 (443건) | **0.953** | 0.919–0.980 | 0.988 |
| 변형 유형별 최저 (counterparty_swap) | 0.820 | 0.70–0.93 | 0.885 |
| 인용 유효성 (기계 검사) | 1.000 | | 1.000 |
| as-of 위반 | **0** | | 0 |
| (참고, 독립 아님) Claude judge 대비 macro-F1 | 0.778 | | |

CI는 기사 단위 부트스트랩 2,000회입니다. test는 기사 468건, 비용은 기사 $6.29 + 변형 $6.68입니다.

### 외부 벤치마크 FinDVer test (1,700문항, 전문가 정답)

| 시스템 | 정확도 (95% CI) | 판단불가 | 판정한 것만 |
|---|---:|---:|---:|
| 엔진 영어 공시 모드 (claude-sonnet-5-5) | 62.7 (60.4–65.0) | 20.1% | 78.5 |
| 대조군: 같은 모델 + 논문 CoT 프롬프트 | **76.9** (74.9–78.9) | 0% | 76.9 |
| GPT-4o (논문 공개 출력 재채점) | 76.2 | 0% | — |
| Claude-3.5-Sonnet (논문 공개 출력 재채점) | 70.4 | 0% | — |
| 인간 전문가 (논문) | 93.3 | | |

- **엔진이 대조군보다 14.2%p 낮습니다**(대응 부트스트랩 −16.2 ~ −12.2). 주장을 조각내 하나라도 반박되면 불일치로 합치는 규칙이 해석이 섞인 긴 영어 주장에서 지나치게 엄격했습니다. 판단불가도 근거 문단이 검색에서 빠진 문항에 몰렸습니다. 이 결과는 한국 공급계약 공시에 맞춘 규칙을 그대로 옮기면 일반 재무 검증에는 맞지 않는다는 뜻이고, 다음 개선 대상입니다.
- 정답 라벨을 만드는 Opus judge는 testmini에서 판정한 문항 기준 **84.5%** 를 사람 정답과 맞혔습니다(엄격 71.7%). 우리 데이터셋의 judge 라벨에 약 15%의 오차가 있다는 근거로 씁니다.

상세: [ticket 16](.scratch/xcheck-v1/issues/16-findver-external-benchmark.md) · [ticket 19](.scratch/xcheck-v1/issues/19-evaluation-integration.md) · [ticket 11](.scratch/xcheck-v1/issues/11-dev-tuning-and-midpoint-test.md)

### 한계

- 학습·테스트 뉴스는 매일경제 단일 매체이고, 뉴스가 없는 기업이 9곳(대부분 KOSDAQ)입니다.
- 시간 분할이라 학습과 테스트의 업종 구성이 다릅니다.
- 엔진·judge가 모두 Claude 계열입니다. 통과 판정에는 judge 라벨을 쓰지 않고 참고치로만 보고합니다.
- 규칙 숫자 정답에도 잡음이 있습니다. dev에서 정답 불일치 16건 중 12건은 같은 사건 안의 다른 계약 문장이었습니다.
- FinDVer 정답은 공개된 데이터라 모델이 학습 중에 봤을 수 있습니다. 엔진과 대조군은 같은 모델이므로 둘의 차이는 이 오염에 덜 민감합니다.

---

## 진행 상황

| 티켓 | 내용 | 상태 |
|---|---|---|
| 01–10 | 키 연결, 사건 데이터셋, verify(CLI·API), 필드 확장, judge 라벨링, run_eval, 테스트 잠금·통과 기준, judge 검수, NAVER HUB·OpenDART 수집 | 완료 |
| 11 | dev 튜닝 + 중간 테스트 | 완료 (test 접근 1/2, 통과) |
| 16–20 | FinDVer, 규칙 숫자 정답, 변형 테스트, 평가 통합·통과 기준 v2, 상대방 실명 불일치·기업 별칭 | 완료 |
| 13 | 실시간 검증 — 2026 공시 186사건 · NAVER 기사 561건 동결, Claude Opus 판정 | 완료 (엔진 평가는 생략) |
| 14 | 데모 → 웹 화면 `xcheck web` (실시간 뉴스 · 실시간 공시 · 질문 챗봇) | 완료 |
| live-on-demand 01–10 | 기업별 실시간 분석(기업 찾기 → 90일 공시 → 기사 → 엔진 판정·캐시, 비용 상한), 자동 갱신 DART 전용, 챗봇 Sonnet 5.5, 기업 분석 화면과 챗봇 한 화면, 챗봇에서 수동 갱신 — 스펙 [`.scratch/live-on-demand/spec.md`](.scratch/live-on-demand/spec.md) | 완료 |
| 12 | 최종 테스트(접근 2/2) + 전체 재튜닝 | 하지 않음 (2026-12-18 마무리 결정) |
| 15 | (stretch) 판정 분류기 비교 | 하지 않음 |

마감 2026-12-13. 스펙: [`.scratch/xcheck-v1/spec.md`](.scratch/xcheck-v1/spec.md) · 티켓: [`.scratch/xcheck-v1/issues/`](.scratch/xcheck-v1/issues/) · 조사 노트: [`.scratch/xcheck-v1/notes/`](.scratch/xcheck-v1/notes/)

---

## 웹 화면 (기업 분석 + 챗봇 · 실시간 뉴스 · 실시간 공시)

```bash
uv run xcheck web                     # http://127.0.0.1:8000
```

<p align="center">
  <img src="docs/presentation/web_news.png" alt="실시간 뉴스 화면" width="850" />
</p>

| 화면 | 내용 |
|---|---|
| 기업 분석 | 기업명·종목코드·약칭으로 상장사를 찾아(LLM 없음, 모호하면 후보 선택) 그 기업만 즉석 분석. 최근 90일 단일판매·공급계약 공시를 OpenDART 에서 받아 정정과 함께 카드로 묶고, 카드마다 공시일 0~+3일 NAVER 기사 최대 5건을 튜닝한 엔진으로 판정. 진행 단계와 끝난 카드부터 보여 주고, 예전 Opus 판정은 "이전 판정(Opus)" 출처로 나란히 표시. 오른쪽(좁은 화면은 아래)에 챗봇 패널 — 아래 참고 |
| 실시간 뉴스 | 2026년 공급계약 기사 561건과 주장별 판정(일치 / 정정 후 일치 / 불일치 / 판단불가), 근거 공시 접수번호(DART 링크). 기사마다 "xcheck 엔진으로 다시 검증" 버튼 |
| 실시간 공시 | 2026년 DART 공급계약 공시(체결·정정·해지), 월별 추이, 계약금액 상위 기업, 공시별 연결 기사 |
| 단일·멀티 비교 | 같은 질문을 두 방식으로 실제 실행해 저장해 둔 예시 한 쌍(보고서, 비용, 시간, 토큰). 화면을 열어도 LLM 을 부르지 않고 키가 없어도 열립니다. 만드는 법은 `src/xcheck/web/research_example.py` |

챗봇(기업 분석 화면 오른쪽 패널, 예전 "질문하기" 탭을 합침): Claude(claude-sonnet-5-5, 출력 3000 토큰)가 이미 분석된 결과와 예전 판정 데이터만 도구로 조회해 답하고 접수번호를 붙입니다. 분석을 시작하지는 않습니다(분석은 왼쪽 검색창). "새 공시 갱신해줘"처럼 요청하면 자동 갱신과 같은 갱신(DART 공시·상장사 목록, LLM 없음)을 바로 시작합니다(챗봇으로 시작한 갱신 사이 최소 10분).
- 화면은 지금 보고 있는 기업을 `POST /api/chat` 에 `company: {stock_code, corp_code, corp_name?}`(선택)로 실어 보냅니다. 서버는 그 기업의 저장된 분석 요약(`get_company_analysis` 와 같은 요약, 분석 JSON 전체가 아님)을 시스템 프롬프트 뒤에 붙여서, 기업 이름 없이 "이 기사 왜 불일치야?"라고 물어도 됩니다. 저장본이 없으면 "아직 분석 안 됨", 그 기업 분석이 돌고 있으면 "분석 진행 중"을 알립니다. `company` 가 없으면 예전처럼 동작합니다(분석된 다른 기업도 도구로 조회).
- 다른 기업을 분석하면 대화가 비워집니다("대화 지우기" 버튼도 있음). 예전 주소 `#chat` 은 `#analyze` 로 옮겨 갑니다.

비용
- 판정은 (기사 URL, 종목코드, 엔진 버전) 키로 `data/live/verdict_cache.sqlite` 에 영구 캐시하고, 기사 검색 결과는 6시간 캐시합니다. 같은 기업을 다시 물으면 거의 비용이 들지 않습니다.
- 상한: 질문(기업 분석 한 번)당 $0.30, KST 하루 전체(분석 + 챗봇 + 종합 분석) $5. 종합 분석은 한 번에 최대 $1.20이고, 남은 금액이 $1.20보다 적으면 시작하지 않습니다. `XCHECK_QUESTION_CAP_USD` · `XCHECK_DAILY_CAP_USD` 로 바꿀 수 있습니다. LLM 을 부르기 전에 예상 비용을 장부(`data/live/cost_ledger.sqlite`)에 예약하고 실제 비용으로 정산합니다. 질문당 상한에 닿으면 최신 기사부터 판정하고 나머지는 생략 수로, 하루 상한에 닿으면 캐시된 판정만 보여 줍니다. 오늘 사용액과 남은 금액은 `GET /api/refresh` 의 `cost` 에 있습니다.
- LLM 호출마다 `runs/llm_calls.jsonl`(`XCHECK_LLM_LOG`)에 한 줄이 남고, 분석의 호출 줄에는 분석 태그가 붙습니다.

자동 갱신(`XCHECK_REFRESH=1`, 기본 07:30·18:30 KST)은 DART 공시와 상장사 목록만 받습니다(NAVER·LLM 없음). 필요한 키: 기업 분석은 `DART_API_KEY`(기사·판정은 `NAVER_HUB_CLIENT_ID`/`SECRET`, `ANTHROPIC_API_KEY`), 챗봇·엔진 재검증은 `ANTHROPIC_API_KEY`. 키가 없으면 그 기능만 503 이나 건너뜀으로 꺼집니다. `XCHECK_WEB_PASSWORD` 가 있으면 HTTP Basic 비밀번호로 막습니다.

화면의 지표는 `data/live/`·`data/labels/live.run1.jsonl`에서 그대로 셉니다. 엔진 성능 카드는 위 중간 테스트 실측값입니다. 데이터(`data/`)는 git에 없어서 화면을 띄우려면 로컬 데이터가 있어야 합니다.

---

## Getting Started

```bash
cd disclosure_news_xcheck
uv sync
ANTHROPIC_API_KEY=dummy uv run pytest -q   # 네트워크 없이 녹화·가짜 응답으로 실행 (키는 있는지만 보므로 아무 값이나)
```

실데이터로 돌리려면:

```bash
bash scripts/setup-keys.sh            # ANTHROPIC / DART / NAVER HUB 키를 .env 에 저장하고 연결 확인 (화면에 안 보임)
# .env 에 XCHECK_DART_DB=<해커톤 DART Agent 의 dart.sqlite 경로> 추가 (3.2GB, 레포 미포함)
git lfs pull                          # 뉴스: ../followup_2025_lookahead_audit/output/merged_sentiment.xlsx

uv run xcheck verify --as-of 2023-07-04 --file article.txt
uv run uvicorn xcheck.api:app         # POST /verify, GET /health(모델 ID·데이터 스냅샷)
uv run xcheck eval --split dev        # 기본 dry-run(어림 비용), --send 로 실제 실행
uv run xcheck gate                    # 통과 기준·테스트 접근 횟수
uv run xcheck findver --split testmini --mode engine   # 외부 벤치마크 (dry-run)
uv run xcheck research --company 삼성중공업 --question "수주 상황은?"   # 종합 분석 (dry-run, --send 로 실제 실행)
                                      # --mode centralized: 메인이 세 전문 에이전트에게 나눠 맡김 (기본 single)
uv run xcheck research --sources us --company ACME --question "How did revenue change?"   # 연구용 미국 자료 (2025-04-07 까지, TAVILY_API_KEY·XCHECK_SEC_CONTACT 필요)
uv run xcheck research-eval run --stage pilot   # 단일·중앙형 비교 연구 (dry-run, 실제 실행은 --send --total-cap-usd N)
uv run xcheck research-eval fetch-fb            # FinanceBench 공개 150문항과 공시 PDF 받기 (키 필요 없음, pdftotext 필요, 비상업용 라이선스)
uv run xcheck research-eval run --study fb --stage all --questions 50   # FinanceBench 로 단일·중앙형 비교 (dry-run, freeze --study fb 먼저)
```

경로 기본값은 [`src/xcheck/config.py`](src/xcheck/config.py)에 있고, `XCHECK_DART_DB` · `XCHECK_NEWS_XLSX` · `XCHECK_DATA_DIR` 환경변수로 바꿀 수 있습니다. 라벨·캐시·평가 산출물(`data/`, `runs/eval/`)은 git에 넣지 않고, 실험 로그(`runs/experiments.jsonl`)·테스트 접근 기록·통과 기준·분할 manifest만 커밋합니다.

## 폴더

| 경로 | 내용 |
|---|---|
| `src/xcheck/verify/` | 판정 엔진 — 주장 추출, 공시 조회, 금액·기간 동치, 서술 판정 |
| `src/xcheck/dataset/` | 뉴스 적재, 사건 묶기, 시간 분할·manifest, 실시간(2026) 사건 |
| `src/xcheck/evaluate/` | run_eval, 층별 지표·부트스트랩 CI, 테스트 접근 잠금, 통과 기준 |
| `src/xcheck/gold/` · `metamorphic/` · `findver/` | 독립 평가 3종: 규칙 숫자 정답, 변형 테스트, 외부 벤치마크 |
| `src/xcheck/research/` | 종합 분석 — 단일 에이전트와 중앙형(메인 + 전문 에이전트 셋), 한국·미국 자료 도구, 계산, 근거 검사, 실행마다 $1.20 예산 |
| `src/xcheck/research_eval/` · `krnum/` | 단일·중앙형 비교 연구의 실행기·채점·결과표, 한국 수치 문항과 규칙 채점기 |
| `src/xcheck/label/` · `audit/` | Opus judge 라벨링(Batch API)·검수 |
| `src/xcheck/dart_api/` · `news_api.py` | OpenDART·NAVER API HUB 클라이언트 |
| `src/xcheck/web/` | 웹 화면 — 기업 분석(`analyze.py`: 기업 찾기·공시·기사·판정·작업), 종합 분석 작업·6시간 저장(`research_jobs.py`), 판정 캐시(`verdicts.py`), 비용 장부(`cost_ledger.py`), 자동 갱신(`refresh.py`), 외부 클라이언트(`runtime.py`), 실시간 데이터 적재(`live_data.py`), 챗봇(`chat.py`), FastAPI(`app.py`), 화면(`static/index.html`) |
| `src/xcheck/company_search.py` · `paths.py` | 기업 찾기, 데이터 폴더의 파일 위치 (웹·명령줄·연구 공용) |
| `src/xcheck/llm.py` | Anthropic 어댑터 — 입력 해시 캐시, 토큰·비용 로그 |
| `benchmarks/` | 한국 수치 문항 50개와 정답 스냅샷, 미국 공개 문항의 출처·라이선스 |
| `splits/` · `runs/` | 동결 manifest, 실험 로그, 테스트 접근 기록, 통과 기준 |
| `tests/` | 경계 테스트(`verify`, `run_eval`) + 녹화 픽스처 |
| `docs/presentation/` | 발표자료 PDF, 목표 아키텍처 그림·draw.io 원본, 판정 예시 |
| `.scratch/` | 스펙·티켓·조사 노트 (로컬 마크다운 이슈 트래커): `xcheck-v1`, `live-on-demand`, `multi-agent-analysis` |

이력: 원래 별도 로컬 레포(`disclosure-news-research`, 브랜치 `xcheck-v1`)에서 개발했고, `git subtree`로 커밋 이력을 그대로 보존한 채 이 폴더로 옮겼습니다. 티켓과 문서에 나오는 커밋 해시는 이 레포의 `git log`에서 그대로 찾을 수 있습니다.
