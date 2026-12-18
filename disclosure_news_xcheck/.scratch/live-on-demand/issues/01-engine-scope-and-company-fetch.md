# 01: 엔진 기업 범위를 공시 DB 전체로 넓히고, 기업 단위 공시 수집을 분리 (사전 정리)

**What to build:** 이후 티켓을 쉽게 하기 위한 사전 정리다. 사용자에게 보이는 동작 변화는 없다.
- 판정 엔진의 기업 식별을 바꾼다. 지금은 "대상 70개사 밖이면 판단불가"인데, 공시 DB에 있는 기업이면 판정하도록 넓힌다. 판정 규칙 자체는 바꾸지 않는다.
- 자동 갱신 안에 묶여 있는 OpenDART 공급계약 공시 수집·병합(정정 포함, 겹치는 기간 다시 받기)을 "한 기업, 기간"으로 부를 수 있는 함수로 꺼낸다.
- 자동 갱신은 꺼낸 함수를 그대로 쓴다.

스펙: `../spec.md` (Implementation Decisions — 공시 DB 확장, 엔진의 기업 식별)

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] 공시 DB에 넣은 70개사 밖 기업의 기사가 판단불가가 아니라 정상 판정된다(녹화된 LLM 응답으로 테스트)
- [x] 공시 DB에 없는 기업은 지금과 같이 판단불가와 사유를 돌려준다(사유 문구에서 "70개사"를 뺌)
- [x] 기업 단위 수집 함수가 가짜 DART 클라이언트로 공시와 정정을 받아 병합하고, 이미 있는 공시는 중복으로 넣지 않는다
- [x] 자동 갱신이 새 함수를 쓰고, 기존 자동 갱신·엔진 테스트가 모두 통과한다

## Comments

- 해결(2026-12-18). 엔진은 원래 공시 DB의 기업 표(companies)로 기업을 찾고 있었다. 그래서 바뀐 것은 판단불가 사유 문구뿐이다: "기업을 식별할 수 없음(…): 공시 DB에 없는 기업이거나 이름이 모호함". 판정 규칙은 그대로다.
- 새 모듈 `src/xcheck/dart_api/sync.py`
  - `fetch_company_filings(client, dart_db, company: CompanyRef | str, since: date, until: date, *, work_dir, raw_dir=None) -> SyncResult`: 한 기업의 [since, until] 공급계약 공시(정정·해지 포함)를 받아 공시 DB에 합친다. DB에 있는 접수번호는 원문을 다시 받지 않는다. 기업 표에 없는 기업이면 한 행을 넣는다. 겹치는 기간을 얼마로 할지는 부르는 쪽이 since로 정한다.
  - `CompanyRef(corp_code, stock_code=None, corp_name=None)`, `SyncResult(listed, downloaded, new_filings, registered, …)`
  - `register_company(dart_db, CompanyRef) -> bool`, `merge_new_filings(dart_db, fetched_db)`(refresh에서 옮김, `rf.merge_new_filings`로도 계속 부를 수 있음), `known_rcept_nos(dart_db, corp_code)`
  - `fetch_contracts`에 `skip=`(이미 가진 접수번호) 인자를 더했다.
- `refresh.update_dart`는 기업 표의 기업마다 `fetch_company_filings`를 부른다. 창(마지막 공시일 - 3일 ~ 오늘)과 결과 키는 그대로다.
- 테스트는 `tests/test_company_sync.py` 5개다. 70개사 밖 기업은 녹화 LLM으로 정상 판정되고, DB에 없는 기업은 사유를 돌려준다. 신규 기업 등록과 정정 병합, 재수집 때 중복 없이 빠진 원문만 받는지, refresh가 새 함수를 쓰는지도 확인한다.
- 다음 티켓 참고(02/07): `last_filing_date`는 DB 전체의 최대 접수일이다. 그래서 즉석 수집(02)이 최신 공시를 넣으면 자동 갱신의 시작일이 앞당겨져서, 다른 기업의 그 사이 공시를 놓칠 수 있다. 07에서 자동 갱신이 쓸 마지막 수집일을 refresh_state에 따로 두거나 기업별 최대 접수일을 써야 한다.
