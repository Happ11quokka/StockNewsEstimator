# 04: 비용 장부 (질문당 $0.30, 하루 $5)

**What to build:** 실시간 분석의 LLM 비용을 상한 안에서만 쓴다.
- 판정 전에 남은 예산(질문당 $0.30, KST 날짜별 하루 $5)을 확인한다. 기사 1건 예상 비용은 최근 엔진 호출 평균으로 잡는다.
- 예산 안에서 최신 기사부터 판정하고, 나머지는 "기사 N건은 비용 상한으로 생략"으로 표시한다.
- 하루 상한에 닿으면 캐시된 결과만 돌려주고 "새 판정은 내일 가능"이라고 안내한다.
- 판정 후 실제 비용을 장부(볼륨의 sqlite)와 기존 LLM 호출 로그에 기록한다.
- 상태 응답에 오늘 사용액과 남은 금액을 넣는다.

스펙: `../spec.md` (User Stories 27–30, 33, 34; Implementation Decisions — 비용 장부)

**Blocked by:** 03

**Status:** resolved

- [x] 질문 하나의 기록 비용이 $0.30을 넘지 않는다. 넘을 상황이면 최신 기사 우선으로 판정하고 생략 수를 돌려준다
- [x] 하루 누적이 $5에 닿으면 새 LLM 호출 없이 캐시만 돌려주고, 안내가 결과에 담긴다
- [x] KST 날짜가 바뀌면 하루 사용액이 초기화된다(시계를 주입해 테스트)
- [x] 상태 응답에 오늘 사용액과 남은 금액이 있다
- [x] 화면에 생략 수와 상한 안내가 보인다

## Comments

- 해결(2026-12-18). 테스트 `tests/test_cost_ledger.py` 7개(전체 396 통과). `analyze_company(..., ledger=)` 경계와 TestClient 로만 확인. 장부는 임시 데이터 폴더의 실제 sqlite, 시계는 주입.
- 장부 `xcheck/web/cost_ledger.py` `CostLedger(path, *, daily_cap_usd=5.0, question_cap_usd=0.30, clock=None)`. 볼륨 `live/cost_ledger.sqlite`(`ledger_path(data_dir)`), 표 `spend(day, at, kind, cost_usd, note)`, day 는 KST 날짜(시계가 UTC 여도 KST 로 바꿔서 셈). `CostLedger.for_data_dir(data_dir)` 은 `XCHECK_DAILY_CAP_USD` / `XCHECK_QUESTION_CAP_USD` 로 상한을 바꿀 수 있다.
  - API: `record(cost_usd, *, kind="analysis", note="")`, `spent_today()`, `remaining()`(0 미만은 0), `today()`, `status()` → `{date, spent_usd, remaining_usd, daily_cap_usd, question_cap_usd}`.
  - **08(챗봇)**: `xcheck.web.app.cost_ledger()` 로 장부를 얻어, 부르기 전에 `remaining()` 을 보고(0 이면 거절 안내), 부른 뒤 `record(cost, kind="chat")`. 테스트는 `monkeypatch.setattr(web_app, "cost_ledger", lambda: CostLedger(..., clock=...))`.
- 질문 예산 `QuestionBudget(ledger, estimate_usd)`: `allow(item)` = 오늘 남은 금액 ≥ 예상 이고 이번 질문 사용액 + 예상 ≤ 질문당 상한. `charge(cost)` 는 질문 사용액과 장부에 함께 더한다. 기사 1건 예상 = `estimate_article_cost(llm.log_path)`: LLM 로그 끝 512KB 의 엔진 호출(extract_claims, judge_narrative, 캐시 재생 제외) 비용 합 ÷ 추출 호출 수. 없으면 $0.02.
- 연결: `add_verdicts` 가 llm 과 ledger 가 있을 때 기존 `allow` 와 예산을 AND 로 묶고, `judge_articles` 에 새 인자 `on_cost(비용)`(LLM 을 부른 기사마다, 실패 포함)을 넘겨 실제 비용을 장부에 적는다. 하루 상한이면 allow 가 모두 False → LLM 호출 없이 캐시만, 나머지는 skipped.
- Analysis JSON 추가: `daily_cap_reached`(시작 때 남은 금액 < 예상이거나 도중에 하루 상한으로 거절), `budget` {estimate_per_article_usd, question_cap_usd, daily_cap_usd, remaining_today_usd}, `notice`(하루 상한이면 "…새 판정은 내일 가능합니다."). 생략 수는 기존 `skipped_articles`.
- LLM 호출 로그: 호출마다 비용 줄은 원래 남는다. 분석 동안 `llm.tag = "live-analysis:<종목코드>:<시각>"` 를 달아 로그에서 분석 단위로 골라낼 수 있게 했다(합계 줄을 따로 쓰면 evaluate 의 호출 수 세기가 틀어져서 쓰지 않음).
- HTTP: `GET /api/refresh`(따라서 `/api/stats.refresh`)에 `cost` 를 더했다. `POST /api/analyze` 는 `cost_ledger()` 를 analyze_company 에 넘긴다.
- 화면: 분석 머리에 하루 상한 안내(빨간 글씨), 상단 상태 줄에 "오늘 비용 $x / 남은 $y". 생략 수 문구는 03 에서 이미 있음. node 문법 검사만 함.
- 한계: 예상 비용으로 막으므로 실제 비용이 예상보다 크면 질문당 합계가 상한을 조금 넘을 수 있다. 동시에 도는 두 분석은 각자 남은 금액을 보고 판정하므로 하루 상한도 기사 1~2건 만큼 넘을 수 있다.
