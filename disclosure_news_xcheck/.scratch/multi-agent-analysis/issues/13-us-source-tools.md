# 13: 미국 기업 자료 도구

**What to build:** 단일 에이전트가 미국 기업 질문을 2025-04-07 기준으로 조사해 답한다.
- Tavily 웹 검색, SEC 공식 공시 조회, 웹 문서 읽기를 추가한다.
- 계산과 근거 기록은 한국판과 같은 것을 쓴다.
- 이 도구 묶음은 연구에서만 쓰고 사이트에는 넣지 않는다.

스펙: `../spec.md` (User Stories 36, 38)

**Blocked by:** 03

**Status:** resolved

- [x] 명령줄에서 미국 도구 묶음으로 질문 하나에 답할 수 있다
- [x] 2025-04-07 이후 자료를 막고, 날짜를 확인할 수 없는 웹 문서는 표시한다
- [x] 벤치마크 저장소와 정답을 옮긴 페이지를 막고 차단 기록을 남긴다
- [x] 내부망 주소와 지나치게 큰 문서는 읽지 않는다. 다른 주소로 넘어갈 때도 검사한다
- [x] SEC 연락처가 설정되지 않으면 이메일을 임의로 넣지 않고 멈춘다
- [x] Tavily 키가 없으면 이유를 알리고 멈춘다
- [ ] 녹화 응답으로 테스트한다 (공식 문서의 형식으로 만든 가짜 응답으로만 테스트했다. 아래 참고)

## Comments

- 해결(2026-12-19). SEC 와 Tavily 는 한 번도 부르지 않았다(연락처와 키가 아직 없다). 그래서 "녹화 응답" 칸은 비워 두었다. 테스트 `tests/test_research_us.py` 는 문서의 형식대로 지어낸 기업의 응답을 쓴다. 문서 받기만 중립 사이트(example.com 등)에서 한 번 손으로 확인했다: 검사한 IP 로 연결, 잘못된 인증서 거부, 127.0.0.1 로 풀리는 이름 거부.
- 명령줄: `xcheck research --sources us --company ACME --question "…" [--send]`. `--company` 는 티커, CIK, 영문 이름. 기준일 기본값은 2025-04-07 이고 그보다 늦으면 멈춘다(`USToolset.build` 도 `ValueError`). dry-run 은 빠진 설정도 알려 준다.
- 사람이 정할 환경변수: `TAVILY_API_KEY`, `XCHECK_SEC_CONTACT`(SEC 에 보내는 User-Agent, 영문 '이름 이메일'). 없거나 모양이 틀리면 `SecClient` 를 만들 수 없다. 연락처는 SEC 에만 보낸다.

도구와 역할 (05 가 합칠 때)

| 도구 | 뉴스·규제 | 공시·재무 | 사업 영향 |
|---|---|---|---|
| `web_search`, `read_web_page` | O | | O |
| `find_sec_company` | O | O | O |
| `list_sec_filings`, `list_sec_documents`, `read_sec_filing` | | O | O |
| `search_sec_filings` | O | O | O |
| `get_sec_financials` | | O | |
| `calculate` | O | O | O |

- 이름은 모듈마다 `TOOL_NAMES` 에 있다(`web_tools`, `sec_tools`, `sec_facts`). 안내문도 모듈마다 `GUIDE` 다. 뉴스·규제 담당이 `search_sec_filings` 로 찾은 공시를 읽게 하려면 `read_sec_filing` 도 주어야 한다.
- 전문 검색의 문서는 첨부일 수 있다. 검색에서만 본 공시를 문서 이름 없이 읽거나 파일 목록을 물으면, 기업의 공시 목록에서 본문을 찾아 쓴다(요청이 한 번 더 든다).
- 한 번의 `build()` 가 돌려준 도구들은 확인한 공시와 읽은 문서를 함께 쓴다. 역할마다 따로 `build()` 하면 다시 받는다. 클라이언트와 차단 기록은 스레드 안전하다.

14(연구 실행기)가 알아야 할 점

- `USToolset(sec, search, pages, blocklist, log)`. `Blocklist(texts=(문항 글, …))` 를 주면 같은 글이 든 검색 결과와 문서를 막는다(공백·대소문자 무시). 출처를 지우고 문항을 옮긴 페이지는 이것이 없으면 못 거른다. 모델에게는 보이지 않는다.
- 차단 기록은 `toolset.log.rows` 와 `BlockLog(path)` 의 JSONL(명령줄은 `DATA_DIR/research/blocked.jsonl`): `at, tool, where(검색 결과 / 요청 주소 / 이동한 주소 / 본문 / 주소 검사), url, reason, company, as_of`. 기준일 뒤 자료와 내부망 주소도 같은 곳에 남는다. 문항 번호는 없으니 문항마다 `BlockLog` 를 새로 만들어야 이어진다. 막은 검색 결과를 모두 기록하려고 Tavily 의 `exclude_domains` 는 쓰지 않았다.
- 문항에 기업이 정해져 있지 않으면 `Company("…")` 처럼 `stock_code` 를 비운다. 그러면 SEC 도구가 `company` 를 달라고 한다. 여러 기업도 조회할 수 있다.
- Tavily 비용은 LLM 예산에 들어가지 않는다. basic 검색 1회가 1 크레딧이고 `TavilyClient.credits` 에 쌓인다.
- 종합 프롬프트(`synthesis.SYSTEM`)는 한국어 문장을 쓰게 한다. 자료를 어디까지 읽었는지는 도구 묶음이 `scope_note` 로 준다: 한국판은 "기사는 제목과 요약만", 미국판은 "웹 문서와 공시 원문은 본문, 검색 결과는 제목과 발췌만"(2026-12-19 리뷰 뒤).

막는 범위 (`research/blocklist.py`)

- 주소 어디든(여러 번 인코딩한 것 포함) vals.ai·vals-ai, agent-scaling, 이 프로젝트 공개 저장소 이름이 있으면 막는다. 제목과 본문에 있어도 막는다.
- **스펙보다 넓게 정한 것**: 코드·데이터셋 호스트(GitHub, GitLab, Hugging Face, Kaggle, jsDelivr 등)와 원래 주소를 숨기는 보관소(archive.ph 등)는 통째로 막는다. 이름을 바꾼 사본을 이름으로는 거를 수 없고, 기업 조사에는 거의 쓰이지 않기 때문이다.
- 검색 결과, 요청한 주소, 넘어가는 주소마다 검사한다. 중계 주소(`web.archive.org/web/…/https://github.com/…`, `r.jina.ai/https://…`) 안에 든 호스트와 `github-com.translate.goog` 꼴도 같은 목록으로 막는다. `?utm_source=github.com` 처럼 이름만 나온 것은 막지 않는다.

기준일

- SEC 는 제출일(`filingDate`, `filed`, `file_date`)로 거른다. 수치는 (항목, 기간)마다 기준일까지 제출된 값 중 가장 늦은 것을 쓰고, 앞서 다른 값이었으면 함께 적는다.
- 웹은 검색 서비스가 어림한 게시일, 주소에 든 날짜, 문서의 메타 정보(게시일, 수정일)를 본다. **하나라도 기준일 뒤면 막는다.** 게시일이 앞서도 나중에 고쳤으면 막으므로 멀쩡한 기사도 일부 빠진다.
- 날짜를 모르면 `Evidence.date=""` 이고 제목 앞에 `[날짜 확인 안 됨]` 이 붙는다(07·08 의 화면은 빈 날짜를 다뤄야 한다). **날짜 칸이 있는데 읽지 못하면** 기준일을 확인할 수 없으므로 막는다(검색의 게시일도 같다). `April 9, 2025`, `2025-4-9`, 유닉스 시각 등 흔한 형식을 읽고, `04/09/2025` 처럼 월·일 순서가 애매하면 늦은 쪽을 그 날짜로 본다. `2025-04` 처럼 일이 없으면 그달 마지막 날이다. 숫자가 없거나(`null`, `{{date}}`, 사람 이름) `0`, `1970-01-01`, 해만 있는 칸은 칸이 없는 것으로 보고 다른 칸의 날짜를 쓴다(해만 적힌 기준일 뒤 문서는 날짜 모름으로 나온다). 화면에만 보이는 날짜("April 9, 2025")는 읽지 않아 날짜 모름이 된다. 메타 정보 없이 고친 문서는 알 수 없다.
- SEC 의 기업 목록과 이름은 지금 것이다. 상장폐지되거나 이름이 바뀐 기업은 목록에 없을 수 있다.

문서 받기 (`PageFetcher`): http/https, 기본 포트, 이름 주소만. 풀린 IP 가 모두 공개 주소여야 하고 검사한 IP 로 연결한다. 5MB, 30초, 이동 5번까지. 환경변수 프록시와 .netrc 는 쓰지 않는다(프록시가 꼭 필요한 망에서는 돌지 않는다). HTML 과 일반 글만 읽고 **PDF 는 못 읽는다**. sec.gov 는 SEC 도구로 돌려보낸다.

함께 쓰는 코드에서 바꾼 것

- `numbers.py`: 영문 표 위의 `(in millions, except per share data)` 를 읽는다. `$` 가 붙은 수치에도 배수를 곱한다(전에는 백만달러 표의 `$391` 을 391달러로 읽었다). 주당 값이나 주식 수가 섞인 표는 후보를 모두 주므로 계산할 때 `unit`(백만달러, 달러/주, 백만주 등)을 골라야 한다. `percent`, `percentage points`, `shares` 도 읽는다.
  - 표에 단위 표시가 없고 앞 문단이나 각주에만 있으면 적힌 숫자를 그대로 달러로 읽는다. 표시가 없는 달러 표와 구별할 방법이 없다.
- `dart_text.split_parts`: 영문 단위 줄도 다음 부분에 다시 적고, `[표 끝]` 뒤로는 이어 쓰지 않는다.
- 나머지: `cli.py` 에 `--sources`, `types.py` 는 `date` 설명만.

실제 응답으로 확인해야 할 것

- **SEC 전문 검색(`efts.sec.gov/LATEST/search-index`)**: 공식 안내에는 검색 문법만 있고 주소, 매개변수(`q, dateRange, startdt, enddt, forms, ciks`), 응답(`hits.hits[]._id, _source`)의 설명이 없다. 알려진 형식으로 썼고 공식 문서로 확인하지 못했다. 다르면 "형식이 예상과 다릅니다" 오류가 난다.
- submissions, companyfacts, `company_tickers.json`, `index.json`: 주소와 내용은 공식 문서로 확인했지만 칸 이름(`accessionNumber`, `filingTo`, `accn`, `cik_str`, `directory.item` 등)은 문서에 없어 알려진 형식으로 썼다. `-index.htm` 링크도 같다.
- Tavily: 매개변수와 응답은 공식 문서대로다. `end_date` 가 그날을 포함하는지는 분명하지 않다(문서는 "before this date"). 포함하지 않으면 기준일 당일 자료가 빠진다. `published_date` 는 베타 기능의 어림값이다.
- 실제 10-K 의 표가 잘 읽히는지, 큰 기업의 companyfacts 를 받는 시간, SEC 의 403 동작, 조사가 도구 30회 안에 끝나는지.
- 키와 연락처가 정해지면 응답 몇 개를 녹화해 남은 칸을 채운다(09 또는 15 전에).
- 전체 테스트 739개 통과.
- 2026-12-19 병합 때: `USToolset.roles` 를 05 의 역할에 연결했다. 표와 달리 SEC 공시 도구(`sec_tools`)는 셋 모두에 준다. 안내문이 가리키는 도구가 역할에 없는 일을 막고, 뉴스·규제 담당도 찾은 공시를 읽게 하려는 것이다. 남은 "녹화 응답" 확인은 15 로 옮겼다.
