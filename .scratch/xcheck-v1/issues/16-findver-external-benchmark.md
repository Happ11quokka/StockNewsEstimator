# 16: FinDVer 외부 벤치마크

**What to build:** 공개 벤치마크 FinDVer(SEC 10-K/10-Q, 전문가 정답 entailed/refuted)로 엔진의 판정 코어를 평가해, 논문 기준선과 같은 조건(같은 top-10 근거 문단)에서 비교되는 정확도를 낸다. 엔진 없이 같은 모델에 프롬프트만 준 대조군, Opus judge 의 FinDVer 정확도(= judge 를 사람 정답으로 외부 검증)도 함께 낸다.

**Blocked by:** None (can start immediately)

**Status:** ready-for-agent

- [ ] FinDVer 데이터(testmini·test, 공식 검색 결과 포함) 받기와 로더, 라이선스·출처 기록
- [ ] 엔진 판정 코어의 영어 공시 모드(주장 + 근거 문단 → 지지/반박/판단불가), 라벨 변환(일치·정정 후 일치→entailed, 불일치→refuted, 판단불가 비율 별도 보고)
- [ ] testmini 로 개발, test 1회 보고: 엔진 / 같은 모델 프롬프트만 대조군 / 논문 기준선 표, 부트스트랩 95% CI
- [ ] Opus judge 의 FinDVer 정확도(testmini)
- [ ] Batch 사용, 실지출 기록(이 티켓 상한 $45)
