# 01: 단일 에이전트로 질문에서 보고서까지

**What to build:** 명령줄에서 기업과 질문을 넣으면 단일 에이전트가 DART 공시 목록·원문과 NAVER 뉴스를 조사해 보고서를 낸다.

주 경계 `research(질문, 기업, 기준일, 방식, 진행 보고)`의 첫 버전이다. `single` 방식만 지원한다. `research`는 웹 코드에 의존하지 않으며 LLM, 도구, 시계는 주입받는다. 근거 검사와 $1 상한은 02에서 만든다. 그 전까지는 호출 횟수와 출력 크기만 제한하고 실제 API로 돌리지 않는다.

스펙: `../spec.md` (User Stories 1, 2, 4, 9–14, 18, 29)

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] 명령줄에서 기업과 질문으로 보고서를 만들고, 질문을 비우면 기본 질문을 쓴다
- [x] 도구가 돌려준 자료마다 근거 ID, 종류, 제목, 날짜, 링크가 기록된다
- [x] 보고서가 스펙의 순서를 따르고, 문장마다 사실 또는 해석 표시와 근거 ID가 있다
- [x] 기준일 이후 공시와 기사는 도구 결과에 나오지 않는다
- [x] 자료와 지시를 구분하고, 주가 전망과 매매 의견을 금지한다
- [x] 호출마다 에이전트, 토큰, 비용, 시간이 기록된다
- [x] 외부 API와 LLM을 가짜로 바꿔 `research` 경계에서 테스트한다

## Comments

- 해결(2026-12-19). 새 패키지 `src/xcheck/research/`, 테스트 `tests/test_research.py`(주 경계와 명령줄). LLM 은 가짜 Anthropic 클라이언트를 꽂은 실제 `xcheck.llm.LLM`, DART·NAVER 는 실제 클라이언트 + `httpx.MockTransport`. 실제 API 로는 부르지 않았다.
- 주 경계: `research(question, company, as_of, mode="single", progress=None, *, deps) -> ResearchResult`. `Deps(llm, toolset, clock)`. 미래 기준일과 모르는 방식은 `ValueError`. LLM 호출 실패·거절·보고서 형식 오류는 예외가 아니라 `report=None`, `stop_reason="failed"`, `error.stage`(조사 / 종합)로 나오고, 그때까지의 `findings`·`evidence`·`calls` 가 남는다.
- 흐름은 조사(`agent.investigate` → `Findings` 메모) → 종합(`synthesis.synthesize` → `Report`) 두 단계다. 종합은 조사 대화를 잇지 않고 메모 + 근거 본문(최대 60,000자, 인용된 것 먼저)으로 새로 부른다. 단일·멀티가 같은 종합을 쓰고, 조사가 메모 없이 끊겨도 보고서를 쓸 수 있게 한 것이다. 단일 에이전트도 종합 호출 1회를 더 쓴다.
- 02(예산)
  - LLM 호출은 모두 `agent.Run.call(agent, stage, **request)` 를 지난다. 예약·정산은 여기에 넣으면 된다. 지금 상한은 조사 호출 12회, 도구 30회, 출력 8,000(조사)·12,000(종합) 토큰뿐이고 금액 상한은 없다.
  - SDK tool runner 대신 직접 도는 루프를 쓴 이유가 이 호출별 예약이다. 마지막 조사 호출은 `tool_choice: none` 으로 메모만 쓴다. 대화는 뒤에 붙이기만 해야 한다(Sonnet 5.5 thinking 블록).
  - 비용은 `llm.message_cost` 로 센다. 서버 쪽 fallback(Sonnet 5)이 있으면 거절된 시도까지 더하므로, 최대 비용 예약도 두 번의 시도를 생각해야 한다. `CallRecord.usage` 에는 답을 낸 시도의 토큰만 있다. SDK 자동 재시도(2회)도 그대로 켜져 있다.
  - 근거 검사는 아직 없다. 지금은 JSON 스키마가 `kind`(사실/해석)와 `evidence_ids` 칸을 강제할 뿐이라, 없는 ID나 근거가 빈 사실이 보고서에 남을 수 있다.
- 03·04·13(도구)
  - 도구 묶음은 `Toolset`(`guide` 글 + `build(ctx) -> [beta_tool …]`)이다. `ToolContext(company, as_of, evidence)` 를 받고, 돌려준 자료를 `ctx.evidence.add(kind, title, date, url, content, source_id)` 로 적어 받은 ID 를 결과의 `evidence_id` 로 준다. 기준일 거르기는 도구 책임이다.
  - 모델에게 보여 줄 실패는 `ToolError` 로 던진다. 다른 예외는 종류 이름만 전달한다(`httpx` 오류 문구의 주소에 DART 키가 들어 있다).
  - 공시 목록의 비고 `rm` 은 나중에 정정됐다는 미래 정보가 섞여 돌려주지 않는다. `read_disclosure` 는 이번 실행의 목록에서 확인한 접수번호만 읽고, zip 의 첫 파일만 본다(첨부 감사보고서는 안 봄).
  - 계산 근거의 입력 연결은 `Evidence` 에 칸을 더해야 한다.
- 05·06(병렬)
  - `EvidenceStore` 와 호출 기록은 잠금이 있어 동시에 써도 ID 가 겹치지 않는다. 같은 자료는 같은 ID 를 받는다.
  - `DartClient` 의 호출 간격은 스레드 안전하지 않다. 동시에 돌리기 전에 잠금을 넣어야 한다.
  - `investigate(..., agent, task, tools, guide, round)` 를 역할마다 부르면 된다. 역할별 도구는 `build()` 결과를 이름으로 고른다. `Missing(area, reason)` 은 자리만 있고 아직 채우지 않는다.
- 07(웹): `progress` 는 조사하는 스레드에서 바로 불리고, `ProgressEvent(agent, stage, status, tool, round)` 에는 모델의 생각이 없다. 저장용 JSON 은 `ResearchResult.to_json()`. 조사 메모(`findings`)를 화면에 낼지는 07 이 정한다. 질문 길이 제한은 없다.
- 주가 전망·매매 의견 금지와 자료 속 지시 무시는 프롬프트 규칙이다. 코드로는 종합 입력의 자료를 태그 안 JSON 으로 넣고 `<` 를 이스케이프해 본문이 태그를 닫지 못하게 한다. 실제 모델이 지키는지는 실제 실행에서 확인해야 한다.
- 명령줄: `xcheck research --company 삼성중공업 [--question …] [--as-of …] [--json] [--send]`. 다른 명령처럼 기본은 dry-run 이고 `--send` 일 때만 부른다. 모델은 `XCHECK_MODEL_RESEARCH` 로 바꿀 수 있다.
- 2026-12-19 리뷰 뒤(C4): `read_disclosure` 의 `keyword` 가 미국판과 같은 찾기(`tool_common.pick_part`)를 쓴다. 대소문자와 빈칸 수를 가리지 않으므로 전에 못 찾던 부분도 나온다. 날짜 기간과 JSON 만들기도 한 곳에 있다(`us_common.py` 는 `tool_common.py` 로 이름을 바꿈).
- 종료 이유(`Stop`, 읽는 말 `ENDED`), 보고서의 칸 이름(`CONCLUSION` 등), 근거 ID 찾기(`cited_ids`)는 `research/types.py` 에 한 번만 있다. 명령줄의 종료 이유 문구는 이 말로 통일했다. 화면의 문구는 `index.html` 의 `ENDED_NAME` 에 따로 있고, 테스트는 이유의 종류만 맞춰 본다.
- 옮긴 것: 기업 찾기는 `xcheck.company_search` 로 내렸고 `xcheck.web.company_search` 는 이름만 다시 내보낸다. 상장사 목록 읽기(`load_finder`)와 데이터 폴더의 파일 위치(`xcheck.paths.Paths`)도 web 밖에 있다. `llm.PRICES` 에 fallback 모델 `claude-sonnet-5` 단가를 넣었다(전에는 $0 으로 셌다). 챗봇 비용 계산은 그대로라 거절된 시도는 아직 빠진다.
- 전체 테스트 492개 통과. 기존 웹 테스트 13개는 환경에 `ANTHROPIC_API_KEY` 가 있어야 통과한다(없으면 503, 이 티켓 전에도 같음). `.env` 가 없는 작업 폴더에서는 가짜 값을 넣어 돌린다: `ANTHROPIC_API_KEY=dummy uv run pytest -q`.
