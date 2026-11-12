# 09: NAVER HUB 뉴스 클라이언트와 약관 확인

**What to build:** 2026년 공급계약 공시 하나를 넣으면 NAVER API HUB 뉴스 검색으로 공시일 ±3일 관련 기사 후보가 나온다. 약관(AI 입력·학습, 캐시 기간, 출처 표기) 요약과 10건 회수율을 근거로 실시간 뉴스 소스를 확정한다.

**Blocked by:** 01

**Status:** ready-for-agent

- [x] 경로·파라미터·응답 형식·일일 한도 확인(공식 문서 기준)
- [x] 약관 해당 조항 원문 요약 문서
- [x] DB의 2026-01~06 공급계약 10건으로 회수율 측정
- [x] 회수율이 낮거나 약관에 걸리면 Google 뉴스 RSS로 같은 10건 비교 후 소스 결정
- [x] 테스트는 녹화 응답으로

## Comments

- 2026-11-13: `xcheck.news_api`(NaverHubNewsClient, GoogleNewsRssClient, find_related_news, load_contract_disclosure)와 `xcheck news-search` 구현. 메모: `.scratch/xcheck-v1/notes/09-news-source.md`.
- 회수율(DB 2026 공급계약은 03월까지만 있어 01~03에서 10건): NAVER 10/10, Google RSS 7/10.
- 약관: 개발자센터 검색 API 특약(2026-10-07 개정) 2.3이 "데이터를 AI에 입력하거나 학습, 개선, 평가 … 활용"과 저장·캐시(서버 최대 21일 예외)를 금지한다. API HUB판 개정 원문은 찾지 못했다(6/25판에도 저장·가공 금지와 독립 노출 의무가 있음). → NAVER는 엔진·judge 입력과 평가셋 저장에 쓰지 않는다.
- 결정(제안): 실시간 소스는 Google 뉴스 RSS. 단, Google News ToS(2006) 위험 수용 여부는 사용자 확인 필요. RSS 날짜는 하루 단위이고 ±1일 오차가 있다.
- 녹화 응답: NAVER 결과는 저장할 수 없어서, 공식 응답 형식을 따른 합성 픽스처를 MockTransport로 재생한다.
