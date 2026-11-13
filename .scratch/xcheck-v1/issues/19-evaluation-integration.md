# 19: 평가 통합과 통과 기준 재정의

**What to build:** run_eval 보고서가 네 층(16 FinDVer 별도 보고, 17 숫자 정답 지표, 18 변형 통과율, Claude judge 참고치)을 정답 출처와 독립성 표시와 함께 내고, 모든 지표에 기사 단위 부트스트랩 95% CI 를 붙인다. 통과 기준을 새 지표로 다시 정해 첫 테스트 접근 전에 기록한다.

**Blocked by:** 17, 18

**Status:** ready-for-agent

- [ ] 보고서·실험 로그에 층별 지표와 CI, 정답 출처 표시
- [ ] dev 로 새 지표 기준선
- [ ] 통과 기준 재정의(runs/gate.json, 근거 기록) — 테스트 접근 전
- [ ] live 분할 로드 복구: 가이드 v2 정렬로 `mentions_contract`(금액 파서 공유)가 바뀌어 동결된 live manifest 와 기사 선택이 어긋남(9건 들어오고 6건 빠짐 → ManifestError). 선택 결과(사건, url)를 manifest 에 고정하고 load 는 그 목록을 따르게 해, 이미 붙인 live 라벨(561기사)과 맞춘다. 파서가 바뀌어도 동결 분할은 안 바뀌게 테스트.
