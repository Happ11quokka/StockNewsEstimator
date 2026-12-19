# 07: 종합 분석 작업, 하루 장부, 6시간 저장

**What to build:** 웹에서 종합 분석을 시작하고 진행 상황을 조회할 수 있게 한다. 사이트는 `centralized` 방식만 실행한다.
- 기존 백그라운드 작업, 비밀번호, 503 규칙을 따른다.
- 하루 $5 장부에 $1을 예약하고, 끝나면 실제 비용과 청구 여부를 모르는 호출의 최대 비용을 남긴다.
- 완전한 결과를 6시간 저장한다.

스펙: `../spec.md` (User Stories 19–31)

**Blocked by:** 06

**Status:** resolved

- [x] 시작하면 작업 ID 또는 저장된 결과를 바로 돌려준다
- [x] 조회하면 라운드, 에이전트별 상태와 현재 작업, 부분 결과, 최종 결과나 오류가 나온다. 내부 사고는 내보내지 않는다
- [x] 같은 기업과 질문이 실행 중이면 같은 작업을 돌려준다
- [x] 기업, 질문, 기준일, 엔진·프롬프트 버전이 같으면 6시간 재사용하고, "새로 실행"은 저장본을 무시한다
- [x] 부분 보고서와 실패는 재사용하지 않는다
- [x] 하루 남은 금액이 $1보다 적으면 LLM을 부르지 않고 이유를 돌려준다. 저장된 결과는 볼 수 있다
- [x] 성공, 실패, 중단 뒤에 쓰지 않은 예약이 풀린다
- [x] 비밀번호 게이트와 키 없음 503이 적용된다
- [x] 챗봇에 종합 분석을 시작하는 도구가 없다

## Comments

- 해결(2026-12-19). `web/research_jobs.py`(작업, 저장, 공개용 JSON), `cost_ledger.Lease`(오래 도는 예약), `app.py` 의 두 주소. 테스트 `tests/test_research_http.py`. 실제 API 로는 부르지 않았다. 전체 테스트 826개 통과(`ANTHROPIC_API_KEY=dummy`).

### HTTP 계약 (08)

**시작** `POST /api/research` `{"stock_code": "010140", "question": "", "fresh": false}`
- `stock_code` 는 여섯 자리(숫자, 대문자). `question` 은 500자까지, 비우면 기본 질문. 공백과 줄바꿈은 하나로 줄여 쓴다. `fresh` 가 "새로 실행"이다.
- 200 응답은 `kind` 로 가른다.
  - `"job"`: `joined`(이미 돌던 작업에 붙었는지) + 아래 조회 응답의 모든 칸.
  - `"saved"`: `{company, question, as_of, saved_at, expires_at, result}`. LLM 을 부르지 않았다.
  - `"refused"`: `{reason, message, cost, saved}`. `reason` 은 `daily_cap`(오늘 남은 금액이 $1 미만) 또는 `busy`(이미 둘이 도는 중). `message` 는 그대로 보여 줄 글, `cost` 는 `/api/refresh` 의 `cost` 와 같은 모양, `saved` 는 null 또는 위 `"saved"` 응답에서 `kind` 만 뺀 것(새로 실행이 거절됐을 때 볼 수 있다).
- 오류: 401 비밀번호, 404 없는 종목코드, 422 입력 형식, 502 상장사 목록을 못 읽음, 503 키 없음(Anthropic, DART, NAVER 가운데 하나라도). 503 은 저장된 결과가 있어도 같다.

**조회** `GET /api/research/{job_id}` (없으면 404)
- `{job_id, status, company: {corp_name, stock_code, corp_code}, question, as_of, stage, round, agents, result, error, saved, requests, started_at, finished_at}`
- `status`: `running` / `done` / `error`. 부분 보고서는 `done` 이고 `result.partial` 이 true 다.
- `stage`: null(시작 직후) / `계획` / `조사` / `점검` / `종합`. `round`: 1 또는 2(추가 조사).
- `agents`: 늘 넷, `메인`, `뉴스·규제`, `공시·재무`, `사업 영향` 순서. `{name, status, round, stage, tool, activity, ended}`.
  - `status`: `waiting` / `running` / `done` / `failed`. 메인은 계획과 점검 뒤에 `waiting` 이다.
  - `activity` 는 보여 줄 한국어(예: "공시 원문 읽기"). `running` 일 때만 있다. 도구가 끝나고 모델이 생각하는 동안에도 마지막 도구가 남아 있다.
  - `ended` 는 끝난 조사의 이유: completed / max_calls / max_tokens / budget / time / failed. 금액이 떨어져 멈춘 담당도 `status` 는 `done` 이므로 `ended` 를 함께 본다.
- `error`: null 또는 `{stage, message}`. `saved`: 저장했으면 `{saved_at, expires_at}`, 부분 보고서와 실패, 자정을 넘겨 끝난 작업은 null.

**`result`**
- 도는 동안과 코드 오류로 멈췄을 때는 네 칸뿐이다: `{report: null, findings, missing: [], evidence}`.
- 끝나면 여기에 `company, question, as_of, mode, model, started_at, seconds, stop_reason, partial, cost_usd, unconfirmed_usd, usage_by_agent` 가 더해진다. `"saved"` 응답의 `result` 도 같은 모양이다.
- `report`: `{conclusion, news_regulation, filings_finance, business_impact, conflicts, unknowns}`. conclusion 은 문장 하나, 나머지는 목록. 문장은 `{text, kind: "사실"|"해석", evidence_ids}`.
- `evidence`: `{id, kind, title, date, url, excerpt, truncated, inputs}`. 보고서나 메모에 쓰인 것과 계산의 입력만 있다. `url` 은 http(s) 이거나 빈 글이다. 계산 근거는 `url` 이 비어 있으니 `inputs` 의 근거로 이어 준다. `date` 도 빌 수 있다.
- `findings`: `{agent, round, ended, memo, evidence_ids(20개까지), evidence_total}`. **보고서가 없을 때만** 채운다(도는 동안, 종합 실패). 근거 검사를 거치지 않은 글이므로 화면에 그렇게 적을 것. 금액·시간·실패로 멈췄거나 도구를 부르던 중 출력 한도에서 잘린 담당의 `memo` 는 빈 글이다(도구를 부르며 쓴 중간 글이라 내보내지 않는다. `Findings.draft`). 중간 글도 종합에는 들어간다. 메모를 쓰다 잘린 것은 그대로 나온다.
- `missing`: `{area, reason}`. area 는 세 담당 이름 또는 `점검`.
- 제목, 발췌, 메모, 보고서는 모두 외부 자료나 모델의 글이다. HTML 로 넣지 말 것.

### 정한 것

- **자정**: 돌고 있는 작업은 기업과 질문만으로 찾으므로 어제 시작한 작업에도 붙는다(`as_of` 가 어제다). 저장 키의 기준일은 시작한 날이라, 자정 뒤의 새 요청은 어제 결과를 받지 않고 새로 실행한다. 그래서 `expires_at` 은 6시간 뒤와 기준일의 자정 가운데 이른 쪽이고, 자정을 넘겨 끝난 결과는 저장하지 않는다.
- **버전**은 `xcheck` 패키지의 모든 `.py` 해시와 모델 이름(환경 변수 포함)이다. 프롬프트·상한·엔진을 바꾸면 저절로 달라진다. 상관없는 코드를 고쳐 배포해도 저장본을 다시 쓰지 않는다. 라이브러리 판만 바뀐 것은 잡지 못한다.
- **하루 장부**: 예약은 새 표 `leases` 에 둔다. 도는 동안 1분마다 새로 하고, 그때까지 확정된 비용을 사용액으로 옮긴다. 프로세스가 죽으면 10분 뒤 풀리고 옮긴 비용은 남는다(마지막 1분 안팎의 비용은 빠질 수 있다). 자정을 넘기면 새 날의 금액을 잡는다. 기존 `holds`(30분)와 공급계약 분석의 $0.30 은 그대로다.
- 정산은 `Budget.committed_usd` 하나다. 대조 엔진을 도구로 부른 비용도 그 안에 있어 따로 적지 않는다. 상태가 `done`/`error` 로 바뀐 때에는 정산과 저장이 끝나 있다.
- 동시에 둘까지(`MAX_RUNNING`), 끝난 작업은 메모리에 50개까지. 서버가 다시 뜨거나 밀려나면 조회가 404 다. 완전한 결과였다면 같은 질문으로 다시 시작할 때 저장본이 나오지만, 저장본이 없으면 새 실행이 시작되므로 08 은 404 에서 저절로 다시 시작하지 말 것.
- 작업과 잠금은 프로세스 안에만 있다. 서버를 여러 프로세스로 띄우면 같은 질문이 둘 돌 수 있다(금액 상한은 지켜진다).
- 조사 쪽 변경은 하나다: 조사가 끝난 `ProgressEvent` 에 `findings` 를 실었다(부분 결과용).
- 실행 시간은 길면 30분을 넘을 수 있다(06). 취소 기능은 없다.
- 에이전트별 호출, 토큰, 비용, 시간은 LLM 호출 로그에도 남고 `tag` 가 `research:<종목코드>:<작업 ID>` 다. 자세한 실패 사유는 서버 로그에만 있다.
