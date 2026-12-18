# 07: 자동 갱신 축소 (DART와 기업 목록만)

**What to build:**
- 하루 두 번 도는 자동 갱신에서 NAVER 기사 검색과 Opus judge 판정 단계를 없앤다. 새 공급계약 공시 병합만 남긴다.
- 상장사 목록(OpenDART 기업 고유번호 목록) 갱신을 하루 1회 추가한다.
- 갱신 상태 응답과 수동 갱신 엔드포인트는 유지한다.

스펙: `../spec.md` (User Stories 35, 36; Implementation Decisions — 자동 갱신 축소)

**Blocked by:** 02

**Status:** resolved

- [x] 자동 갱신 한 번이 NAVER와 LLM 클라이언트를 전혀 부르지 않는다
- [x] 공시 병합과 실패 기록(마지막 성공 시각 유지) 동작은 그대로다
- [x] 상장사 목록이 하루 1회만 다시 받아지고, 새로 상장한 기업이 다음 검색에서 찾아진다
- [x] 기존 자동 갱신 테스트를 새 동작에 맞게 고치고 모두 통과한다

## Comments

- 해결(2026-12-18). `refresh_once` 는 이제 두 단계만 한다. (1) 공시 병합 `update_dart`, (2) 상장사 목록 `update_corp_list_daily`. `clients.naver`/`clients.llm` 은 만들지도 않는다(테스트가 부르면 실패하는 대역으로 확인). 결과 키는 `dart`, `corp_list`, `skipped`, `errors`/`error` 이다. `events`, `news`, `judge` 는 없어졌다. 실패 기록과 `last_success_at` 규칙은 그대로다(DART 실패여도 상장사 목록 단계는 따로 돈다).
- 상장사 목록: `live/corp_list.json` 의 `fetched_at` 날짜가 오늘(KST)보다 이르면 `corp_codes.update_corp_list` 로 다시 받는다. 같은 날 두 번째 실행은 `{"skipped": "오늘 이미 받음"}`. 기업 찾기(`analyze.load_finder`)는 검색마다 파일을 읽으므로 새 상장사가 다음 검색부터 찾아진다(테스트로 확인).
- 01/02 코멘트의 `last_filing_date` 문제 해결: 자동 갱신이 기업 표 전체를 다 받은 날을 `refresh_state.json` 의 `dart_fetched_through` 에 둔다(`rf.dart_fetched_through(paths)`). 창은 그날 - 3일 ~ 오늘이다. 모든 기업을 받은 뒤에만 옮기므로 중간 실패면 다음 실행이 같은 곳부터 다시 받는다. 기록 키가 없던 기존 볼륨은 history 의 마지막 성공 실행 `dart.window` 끝을 쓰고, 그것도 없으면 예전처럼 DB 최대 접수일을 쓴다. 즉석 수집이 12-15 공시를 넣어도 창이 11-10 부터인 테스트가 있다. `write_state` 는 다른 키를 보존한다.
- `refresh_once(max_calls=, since=)` 인자와 `Refresher.max_calls`, `XCHECK_REFRESH_MAX_CALLS` 환경변수를 뺐다. 배포 설정에 그 변수가 있다면 무시된다.
- 남겨 둔 도우미: `refresh_requests`, `find_articles`, `target_events`, `news_since`, `labeled_urls`, `last_labeled_date`, `judge_and_store`, `NAVER_DELAY`, `MAX_CALLS`, `RECENT_DAYS`, `MAX_BACK_DAYS`, `DATE_PAGES`. 자동 갱신은 더 부르지 않는다. 03 이 기업 분석으로 옮겨 쓰는 중이라 그대로 뒀다. 03 이 머지되면 refresh.py 에서 안 쓰는 것을 지우면 된다(테스트 `test_refresh_searches_contract_specific_queries…`, `test_news_search_catches_up…` 도 함께 옮기거나 지운다).
- 테스트: `tests/test_refresh.py` 를 새 동작에 맞게 고쳤다(NAVER·LLM 무호출, DART 실패 기록, 키 없음, 상장사 목록 하루 1회 + 새 상장사 검색, 즉석 수집 뒤 창 유지, 중간 실패 시 기록 유지). `tests/test_company_sync.py` 의 refresh 테스트도 두 번째 호출 전 상태 파일을 지우도록 고쳤다. 전체 376 통과.
