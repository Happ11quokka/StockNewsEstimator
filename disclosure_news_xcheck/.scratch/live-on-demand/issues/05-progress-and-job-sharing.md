# 05: 진행 표시, 부분 결과, 같은 기업 작업 공유, 실패 단계 보고

**What to build:**
- 분석을 시작하면 바로 작업 ID를 받는다.
- 화면에 "공시 N건 찾음 → 기사 M건 → 판정 k/M" 진행이 보이고, 판정이 끝난 공시 카드부터 차례로 나온다.
- 같은 기업 분석이 진행 중일 때 다시 요청하면 새 작업을 만들지 않고 진행 중인 작업을 돌려준다.
- DART, NAVER, LLM 중 한 단계가 실패하면 작업 조회가 실패한 단계와 그때까지의 부분 결과를 돌려준다.

진행 상태는 프로세스 메모리에 두고, 화면은 작업 조회를 주기적으로 부른다.

스펙: `../spec.md` (User Stories 21–24, 26)

**Blocked by:** 03

**Status:** resolved

- [x] `analyze_company`의 진행 보고가 단계 순서대로 오고, 공시별 부분 결과를 담는다
- [x] 작업 조회가 진행 중 상태(단계, 개수, 부분 결과)와 최종 상태를 구분해 돌려준다
- [x] 같은 기업에 동시 요청 2건이면 작업이 하나만 생기고 LLM 호출도 한 벌만 일어난다
- [x] 단계 하나를 실패시키면 실패 단계와 부분 결과가 돌아오고, 서버는 계속 동작한다
- [x] 화면에 진행 표시와 점진적 카드가 보인다

## Comments

- 해결(2026-12-18). 테스트 `tests/test_analyze_progress.py` 6개(전체 395 통과). 가짜는 03 과 같다(녹화 DART, `FakeNaver`, 기사 속 금액을 주장으로 돌려주는 가짜 LLM). 동시 요청 테스트는 첫 LLM 호출에서 멈추는 가짜로 작업이 '진행 중'인 동안 두 스레드 + 한 번 더 POST 한다.
- 부분 결과: `analyze_company(..., on_partial=콜백)` 가 결과 JSON 을 낸다 — 공시 카드가 나온 뒤, 기사를 찾은 뒤, 그리고 카드 하나의 기사가 모두 판정될 때마다. 카드 JSON 에 `pending`(판정 남음) 필드를 더했다. 최종 결과는 모두 `pending: false`. 진행 보고 `progress(stage, info)` 형식은 그대로다.
- 판정 순서는 바꾸지 않았다: `judge_articles` 가 여전히 카드와 상관없이 **전체 기사를 최신순**으로 판정하고 기사마다 `allow` 를 묻는다(04 비용 장부 그대로). 카드별 완료는 `judge_articles(..., on_judged=(기사, judgment))` 새 훅으로 알아내므로, 카드가 끝나는 순서 = 그 카드의 가장 이른 기사가 판정되는 순서다.
- 카드 기사 JSON 은 `analyze.card_article(article, judgment)` 한 곳에서 만든다(부분·최종 공용).
- `Job`: 그 자체가 Progress(`job(stage, info)`), `steps` [{stage, info}] 단계마다 마지막 info(온 순서), `set_partial` 은 running 동안 `result` 에 부분 결과를 둔다. 실패하면 `AnalysisError.partial` 이 있으면 그것, 없으면 마지막 부분 결과를 남긴다. `requests` = 붙은 요청 수. `Jobs.start_or_join(...) -> (job, joined)`; `Jobs.start` 는 그 래퍼. `run` 콜백은 이제 `run(job)` (job 이 Progress 라 `lambda p: analyze_company(..., p, ...)` 도 그대로 동작).
- LLM 클라이언트 생성 실패도 `AnalysisError("verdicts", partial=카드+기사)` 로 보고한다(전에는 단계 불명 오류).
- HTTP: `POST /api/analyze` 응답에 `joined`, `GET /api/analyze/{id}` 에 `steps`, `requests`, running 중 `result`(부분 결과).
- 화면: "삼성중공업 찾음 → 공시 6건 찾음 → 기사 6건 → 판정 3/6" 진행 줄 + 진행 중에도 카드를 그리고, 판정이 남은 카드는 "관련 기사 N건 판정 중", 실패 시 "판정 못 함". node 문법 검사만(브라우저로 눌러 보지는 않음).
- 병합 참고
  - 06: Opus 라벨은 최종 루프(`card.articles = [card_article(...)]`)에서 덧붙이면 최종 결과에는 나온다. 진행 중 부분 결과에도 보이게 하려면 `card_article` 에서 붙이면 된다.
  - 04: `allow` 호출 위치·순서는 그대로. 하루 상한 때문에 llm 을 넘기지 않는 경우도 카드 pending 이 정상적으로 풀린다(unjudged 도 on_judged 를 거침).
