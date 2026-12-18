# 08: 챗봇을 Sonnet 5.5와 조회 전용 도구로

**What to build:**
- 챗봇은 이미 분석된 결과(판정 캐시와 이전 Opus 라벨)만 조회해 설명한다.
- 분석된 적 없는 기업을 물으면 "검색창에서 먼저 분석하세요"라고 안내한다. 분석을 시작하는 도구는 두지 않는다.
- 모델을 Sonnet 5.5로 바꾸고 출력 상한을 줄인다.
- 챗봇 비용도 하루 비용 장부에 넣는다. 하루 상한에 닿으면 챗봇도 안내와 함께 거절한다.

스펙: `../spec.md` (User Stories 37–40)

**Blocked by:** 04, 06

**Status:** resolved

- [x] 챗봇 요청의 모델이 Sonnet 5.5이고, 출력 상한이 지금(16000)보다 작다
- [x] 챗봇 도구가 판정 캐시와 이전 라벨을 조회하며, 분석을 시작하는 도구는 없다
- [x] 분석 안 된 기업 질문에 검색창 안내가 나온다(가짜 tool runner로 테스트)
- [x] 챗봇 비용이 하루 장부에 더해지고, 상한 초과 시 LLM을 부르지 않는다

## Comments

- 해결(2026-12-18). 테스트 `tests/test_chat_readonly.py` 8개(전체 415 통과). LLM 은 가짜 tool runner(받은 인자 기록, 필요하면 넘겨받은 도구를 실제로 부름), 장부는 임시 데이터 폴더의 실제 sqlite + 고정 시계.
- 모델·상한: `chat.MODEL` 기본값 `claude-sonnet-5-5`(`XCHECK_MODEL_CHAT` 로 바꿀 수 있음), `chat.MAX_TOKENS = 3000`(예전 16000). 나머지 호출 모양(`client.beta.messages.tool_runner`, `output_config={"effort": "low"}`, 서버 쪽 fallback 베타 + `fallbacks="default"`, `max_iterations=8`)은 그대로 — Sonnet 5.5 에서도 유효(effort 는 채팅에 `low` 권장, fallback 은 `"default"` 형 권장).
- 06 의 열린 점(엔진 판정 캐시가 URL 키라 기업 단위로 못 찾음) 해결: **분석이 끝나면 기업마다 마지막 Analysis JSON 을 `live/analyses/<종목코드>.json` 에 저장**(`Paths.analyses`, `analyze.save_analysis/load_analysis/list_analyses`, `saved_at` 추가, 임시 파일 → 교체). `analyze_company` 가 끝까지 간 경우(공급계약 공시가 없는 경우 포함)에만 저장하고, 단계 실패(AnalysisError)면 이전 저장본을 그대로 둔다. 저장본에는 엔진 판정(캐시 적중 포함)과 이전 판정(Opus)이 이미 합쳐져 있으므로 챗봇은 이것만 읽는다. 엔진 버전이 바뀐 뒤에도 다시 분석하기 전까지는 예전 판정이 보인다(기준일·`saved_at` 을 함께 줌).
- 도구(모두 읽기만): 기존 `list_companies`, `search_disclosures`, `search_news`, `get_article`, `live_stats`(이전 Opus 라벨·2026 공시, LiveData) + 새 `list_analyzed_companies`, `get_company_analysis(company)`. 분석·판정·갱신을 시작하는 도구는 없다(테스트로 이름 집합 확인).
  - `get_company_analysis`: 이름 풀이는 기업 찾기(상장사 목록 + 별칭, LLM 없음) → 저장본. 목록 파일이 없으면 저장본 이름·코드만 본다. 결과는 카드(계약 머리값, 공시 접수번호) → 기사(제목·발행 시각·URL) → judgments(출처 라벨, 상태, 기준일, 주장별 field/span/value/label/reason/근거 접수번호, 사후 정정). 화면용 칸은 뺐다. 저장본이 없으면 `{analyzed: false, message: "…검색창(기업 분석)에서 … 먼저 분석하세요.", company?}`, 저장본이 여럿 맞으면 `ambiguous` 후보.
  - 시스템 프롬프트: 새 분석·판정을 시작할 수 없음, 기업 질문은 `get_company_analysis` 먼저, 분석 안 됐으면 검색창 안내, 판정 출처와 기준일을 밝힘.
- 비용: `POST /api/chat` 이 `cost_ledger()` 를 보고 `remaining() <= 0` 이면 LLM 을 부르지 않고 200 `{text: 안내("…내일(KST 자정 이후) 다시…"), refused: "daily_cap", cost_usd: 0, cost: 장부 상태}` (화면은 text 를 그대로 보여 줌). 부른 뒤 `record(cost_usd, kind="chat", note=모델)`. LLM 클라이언트는 `app.chat_client()` 로 바꿀 수 있게 뺐다. 한계: 남은 금액이 조금이라도 있으면 부르므로 챗 1회분(Sonnet, 출력 3000 상한이면 대개 $0.05 미만)만큼 하루 상한을 넘을 수 있다.
- 정리(07 코멘트): `refresh.py` 에서 쓰이지 않던 `labeled_urls`, `last_labeled_date`, `news_since`, `target_events`, `refresh_requests`, `find_articles`, `judge_and_store`, `DATE_PAGES`, `NAVER_DELAY`, `MAX_CALLS`, `RECENT_DAYS`, `MAX_BACK_DAYS` 를 지웠다(src·tests·scripts grep 으로 확인). 테스트 `test_refresh_searches_contract_specific_queries…`, `test_news_search_catches_up…` 와 `_no_delay` 픽스처도 지웠다. `last_filing_date`, `merge_new_filings` 는 테스트·갱신이 쓰므로 남겼다. `article_search.py` 의 옛 참조 주석도 고쳤다.
- 화면은 바꾸지 않았다(챗봇 탭은 응답의 text 를 그대로 그림). 실제 API 로는 부르지 않았다.
