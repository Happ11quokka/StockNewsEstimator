# 01: API 키 연결 확인

**What to build:** 키 저장 스크립트로 Anthropic·OpenDART·NAVER API HUB 키를 화면에 노출하지 않고 저장하면, 세 API가 모두 정상 응답하는 것이 확인된다. 이후 모든 실시간 호출과 응답 녹화의 전제.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] 키 4개(Anthropic, DART, NAVER HUB ID/Secret)가 프로젝트 루트 환경 파일에 저장되고 git에서 제외됨
- [x] Anthropic 모델 목록 호출 200
- [x] OpenDART 기업개황 호출 status "000"
- [x] NAVER HUB 뉴스 검색 호출 200 (실패 시 경로 문제인지 키 문제인지 기록하고 09로 넘김)
- [x] 값 없이 키 이름만 담은 예시 환경 파일 커밋

## Comments

- 2026-11-13: Anthropic 200, OpenDART 000 확인. NAVER_HUB_CLIENT_SECRET 비어 있음 → 사용자가 키 스크립트로 입력 필요(09 전제). 03은 Anthropic만 필요해 선행 진행.
- 2026-11-13: NAVER_HUB_CLIENT_SECRET 입력 완료. `naverapihub.apigw.ntruss.com/search/v1/news` + X-NCP-APIGW 헤더로 200, 응답 형식은 기존 네이버 뉴스 검색과 동일(lastBuildDate, total, items[title, originallink, link, description, pubDate]). 01 완료.
