# 03: 기사 검색과 엔진 판정, 판정 캐시

**What to build:** 분석한 기업의 공시 카드마다 관련 기사의 판정을 보여 준다.
- 공시일 0~+3일 사이 NAVER 기사(계약·수주·공급 관련)를 공시당 최대 5건 찾는다.
- 각 기사를 튜닝한 엔진으로 판정해, 주장별 판정(일치 / 불일치 / 정정 후 일치 / 판단불가), 근거 공시, DART·기사 링크, 출처 "엔진"을 카드에 붙인다.
- 판정은 (기사 URL, 엔진 버전)으로 볼륨의 sqlite에 영구 캐시한다. 같은 기업을 다시 물으면 LLM을 부르지 않는다.
- 엔진 버전 상수를 올리면 다음 질문 때 다시 판정한다.

NAVER 검색은 자동 갱신의 계약 관련 검색어와 최신순 로직을 재사용한다.

스펙: `../spec.md` (User Stories 11, 12, 14–16, 19, 20, 25, 31, 32, 43)

**Blocked by:** 02

**Status:** resolved

- [x] 공시당 기사가 최대 5건이고, 계약과 무관한 기사는 빠진다
- [x] 판정 결과 형식이 지금 엔진과 같고, 기준일 이후 공시를 근거로 쓰지 않으며, 사후 정정 표시가 유지된다
- [x] 두 번째 같은 질문에서는 가짜 LLM이 호출되지 않는다
- [x] 엔진 버전을 바꾸면 다시 판정한다
- [x] 캐시는 데이터 폴더(볼륨)에 있어 프로세스를 다시 띄워도 남는다
- [x] NAVER나 Anthropic 키가 없으면 판정 단계만 503/생략되고 공시 목록은 나온다
- [x] 화면 공시 카드에 기사별 판정이 보인다

## Comments

- 해결(2026-12-18). 테스트 `tests/test_analyze_verdicts.py` 13개(전체 387 통과). NAVER 는 `test_live.FakeNaver`, LLM 은 기사 속 'N억원'을 계약금액 주장으로 돌려주는 가짜(호출 수·비용 로그 기록), 캐시는 임시 데이터 폴더의 실제 sqlite.
- 기사 찾기 `xcheck/web/article_search.py` (`find_card_articles(naver, ev, cards, as_of)`). 07 이 refresh.py 를 DART 전용으로 줄이므로 `refresh_requests`/`find_articles` 를 import 하지 않고, 한 기업용으로 최소 로직을 옮겼다. 규칙 조각은 `dataset.live`(query_names, mention_names, mentions, mentions_contract, _contract_keyword, GENERIC_KEYWORDS), `dataset.events`(KEYWORDS, NEWS_WINDOW_DAYS), `news_api`(_counterparty_keyword, _amount_keywords, parse_naver_items)에서 가져온다. `DATE_PAGES=2`, `NAVER_DELAY` 는 복사한 상수다.
  - 검색어: 기업 이름 × (공급계약, 수주) 최신순 2쪽 + 공시별 (상대방, 금액, 계약명) 정확도순 1쪽.
  - 고르기: 기업 이름 언급 + 계약 키워드 + 카드의 어떤 공시일 0~+3일(기준일 이전) + 그날까지의 카드 공시 금액·상대방 언급. 한 기사는 가장 가까운 앞 공시의 카드 하나에만. **"공시당 5건"은 카드(계약 = 원공시 + 정정)당 5건**으로 했다. 제목이 다른 이른 기사부터.
- 엔진 버전 `xcheck.verify.engine.ENGINE_VERSION`(명시 상수, 지금 "engine-2026-12-18"). 판정 규칙·프롬프트를 바꾸면 올린다.
- 판정·캐시 `xcheck/web/verdicts.py`: `VerdictCache(live/verdict_cache.sqlite)` 키 (url, engine_version), 값 verdicts JSON·as_of·judged_at·cost_usd. 실패한 판정은 캐시하지 않는다(다음 질문 때 다시). 기준일 = 기사 날짜(KST), 엔진 `verify()` 출력 그대로(+ 근거마다 DART `url`).
  - `judge_articles(items, *, stock_code, llm, store, cache, allow=None, report)`: 캐시 적중 먼저, 나머지는 **최신 기사부터** 하나씩. 기사마다 `allow(item) -> bool` 를 묻고 False 면 status "skipped". 비용은 LLM 로그(`llm.log_path`)의 엔진 호출(extract_claims, judge_narrative) 증분으로 잰다. 같은 로그에 동시 작업이 쓰면 기사별 비용이 섞일 수 있다(합계는 맞음).
- `analyze_company(..., allow=None)` → filings 뒤 `add_verdicts`. 진행: "articles" {articles, cards} → "verdicts" {done, total, judged, cached, skipped, failed, unjudged}(기사마다). NAVER 키 없음 → `skipped` 에 "기사: …", 카드는 그대로. ANTHROPIC 키 없음 → 기사는 나오고 새 판정은 "unjudged", 캐시 판정은 보여 줌. NAVER 오류 → `AnalysisError("articles", …, partial=Analysis)`, `Jobs` 는 error 여도 `result` 에 partial 을 담는다.
- JSON: 카드 `articles: [{url, title, description, published_at, link, as_of, judgments: [{source: "engine", source_label: "엔진", engine_version, status, cached, verdicts, as_of, judged_at, cost_usd, error?}]}]`, Analysis `articles` {found, judged, cached, skipped, failed, unjudged}, `skipped_articles`, `cost_usd`, `skipped`.
- 화면: 카드 아래 관련 기사와 출처 "엔진" 태그, 주장별 판정·사유·사후 정정·근거 DART 링크. 실행 중엔 단계 문구(기사 판정 k/M), 실패 시 부분 결과도 그린다. node 로 문법 검사와 테스트 결과 렌더만 확인했다(브라우저로 눌러 보지는 않음).
- 다음 티켓 참고
  - 04: `allow` 훅에 비용 장부(질문당·하루 남은 예산 ≥ 기사당 예상 비용)를 넣고, 판정 뒤 실제 비용은 judgment `cost_usd` 또는 `Analysis.cost_usd` 로 기록. 하루 상한 도달이면 llm 을 넘기지 않거나 allow 가 모두 False → 캐시만 나온다. `daily_cap_reached` 필드는 아직 없다.
  - 05: `report("verdicts", counts)` 가 기사마다 온다. 카드별 부분 결과는 `add_verdicts` 에서 카드 단위로 판정해 report 에 카드 JSON 을 실으면 된다(지금은 전체 기사를 한 번에 최신순으로 판정).
  - 06: 카드 기사의 `judgments` 목록에 `{source: "opus", source_label: "이전 판정(Opus)", verdicts…}` 를 URL 로 찾아 덧붙이면 나란히 나온다(화면 `drawJudgment` 는 source_label 만 읽음).
