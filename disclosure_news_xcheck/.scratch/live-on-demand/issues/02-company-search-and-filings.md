# 02: 기업 검색 → 후보 선택 → 공급계약 공시 목록 (LLM 없음)

**What to build:** 화면 검색창에 기업명, 종목코드, 별칭을 넣으면 회사를 찾는다.
- 모호하면 후보 목록을 돌려주고, 맞는 회사가 없으면 비슷한 이름을 돌려준다.
- 회사가 정해지면 최근 90일 단일판매·공급계약 공시(정정 포함)를 카드로 보여 준다. 공시 DB에 없는 기업은 OpenDART에서 즉석으로 받아 넣는다.
- 공급계약 공시가 없으면 "검증 대상 공시 없음"과 최근 공시 목록(제목, 날짜, DART 링크)을 보여 준다.
- 이 단계에서는 LLM을 쓰지 않는다.

주 경계 `analyze_company(질의, 기준일, 진행 보고)`의 첫 버전이다. 함께 만드는 것:
- 상장사 목록(OpenDART 기업 고유번호 목록) 보관과 기업 찾기
- 분석 시작·작업 조회 HTTP
- 화면 검색창과 공시 카드

이 티켓의 작업 조회는 최종 결과만 돌려줘도 된다. 진행 단계와 부분 결과는 05에서 만든다.

스펙: `../spec.md` (User Stories 1–10, 13, 21)

**Blocked by:** 01

**Status:** resolved

- [x] 이름, 종목코드, 약칭·영문 별칭으로 상장사를 찾는다. 비상장 법인은 후보에 나오지 않는다
- [x] 여러 회사와 맞으면 후보 목록을, 맞는 회사가 없으면 "찾을 수 없음"과 비슷한 이름을 돌려준다
- [x] 70개사 밖 기업은 공시를 즉석에서 받아 DB에 넣고, 다시 물으면 다시 받지 않는다(겹치는 기간 정정 확인은 예외)
- [x] 공급계약 공시가 없으면 최근 공시 목록을 돌려준다
- [x] 분석 시작 HTTP가 작업 ID 또는 후보 목록을 돌려주고, 작업 조회가 결과를 돌려준다. 비밀번호 게이트를 적용하고, DART 키가 없으면 503이다
- [x] 화면에서 검색 → 후보 선택 → 공시 카드가 보인다
- [x] 외부 API는 모두 가짜로 바꿔 `analyze_company` 경계와 TestClient로 테스트한다

## Comments

- 해결(2026-12-18). LLM 없음. 테스트 `tests/test_analyze.py` 24개(전체 374 통과). OpenDART 는 녹화 응답을 기간만 잘라 주는 가짜, 상장사 목록은 작은 XML.
- 상장사 목록 `xcheck/dart_api/corp_codes.py`: `DartClient.corp_code_xml()`(corpCode.xml zip) → `parse_corp_codes`(종목코드 있는 법인만) → 볼륨 `live/corp_list.json`(`Paths.corp_list`). `update_corp_list(client, path)` 가 받아서 저장까지 한다. 목록 파일이 없으면 첫 분석이 받는다. 하루 한 번 갱신은 07에서 refresh 가 `update_corp_list` 를 부르면 된다.
- 기업 찾기 `xcheck/web/company_search.py` `CompanyFinder.find(q) -> Found | Candidates | NotFound`: 종목코드(앞 0 생략 가능) → 정규화 이름 정확 일치 → 앞부분 일치 → 포함(2글자 이상). 별칭은 `dataset.live.NAME_VARIANTS`(삼바, 삼성重 …)와 공시 DB 상장명. 영문명은 CO.,LTD 같은 꼬리를 뗀다. 없으면 difflib 로 비슷한 이름 5개.
- 주 경계 `xcheck/web/analyze.py` `analyze_company(query | CorpEntry, as_of, progress, *, data_dir, clients) -> Candidates | NotFound | Analysis`. 공시 받기는 `fetch_company_filings`([as_of-90, as_of]). 기업별로 받아 둔 기간을 `live/company_fetch.sqlite`(`Paths.company_fetch`)에 두고, 다시 물으면 마지막 받은 날 - 3일부터만 받는다. 카드는 `filing_cards`: 원공시 번호 또는 (상대방, 계약명, 시작일)로 정정을 원공시 카드에 묶는다. 공급계약 공시가 없으면 `list_filings(pblntf_ty=None)` 로 최근 공시 20건. 진행 보고는 `progress(stage, info)`: "company" → "filings". 실패는 `AnalysisError(stage, message)`.
- HTTP: `POST /api/analyze {query}` → `{kind: candidates|not_found}` 또는 `{kind: job, job_id, company}`. `GET /api/analyze/{job_id}` → `{status: running|done|error, stage, info, result, error:{stage,message}}`. 비밀번호 게이트 그대로, DART 키 없으면 503. 작업은 `Jobs`(프로세스 안 스레드). 같은 기업 작업이 돌고 있으면 그 작업을 돌려준다(05 의 공유 기본형). 끝나면 화면 데이터 캐시를 비운다.
- 화면: '기업 분석' 탭(검색창 → 후보/비슷한 이름 버튼 → 1초 주기 조회 → 계약 카드, DART 링크). 브라우저로 직접 눌러 보지는 않았다(JS 문법 검사와 TestClient 만).
- 다음 티켓 참고
  - 03: `analyze_company` 의 filings 단계 뒤에 기사·판정을 넣고 `FilingCard` 에 기사별 판정 필드를, `Analysis` 에 생략 수·비용·하루 상한 필드를 더하면 된다. `Clients.naver/llm` 은 이미 주입된다.
  - 05: `Job.progress(stage, info)` 가 마지막 단계만 들고 있다. 부분 결과는 `info` 나 새 필드로 넣고, 화면 조회 루프가 `stage/info` 를 그리면 된다.
  - 07: 즉석 수집도 공시 DB 기업 표에 기업을 넣으므로, refresh 의 `update_dart` 가 그 기업들까지 매일 받는다. 01 코멘트의 `last_filing_date` 문제(즉석 수집이 최신 공시를 넣으면 refresh 시작일이 당겨짐)는 아직 그대로다.
