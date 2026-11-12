# 01: API 키 연결 확인

**What to build:** 키 저장 스크립트로 Anthropic·OpenDART·NAVER API HUB 키를 화면에 노출하지 않고 저장하면, 세 API가 모두 정상 응답하는 것이 확인된다. 이후 모든 실시간 호출과 응답 녹화의 전제.

**Blocked by:** None (can start immediately)

**Status:** ready-for-human

- [ ] 키 4개(Anthropic, DART, NAVER HUB ID/Secret)가 프로젝트 루트 환경 파일에 저장되고 git에서 제외됨
- [ ] Anthropic 모델 목록 호출 200
- [ ] OpenDART 기업개황 호출 status "000"
- [ ] NAVER HUB 뉴스 검색 호출 200 (실패 시 경로 문제인지 키 문제인지 기록하고 09로 넘김)
- [ ] 값 없이 키 이름만 담은 예시 환경 파일 커밋
