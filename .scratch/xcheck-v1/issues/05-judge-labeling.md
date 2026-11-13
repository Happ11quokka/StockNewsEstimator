# 05: judge 라벨링

**What to build:** 라벨 가이드(4분류 정의, 반올림·합산·정정 반영 규칙, 판단불가 경계, as-of 규칙, 학습 기간 예시)를 쓰고, Opus judge가 엔진 출력을 보지 않고 기사 + 기준일까지의 사건 공시만 보고 주장별 라벨·근거·사유를 만든다. 명령 하나로 분할별 라벨 파일, 2회 실행 일관성 %, 라벨 분포, 비용 합계가 나온다.

**Blocked by:** 01, 02

**Status:** in-progress — 코드·가이드·오프라인 테스트 완료. Q18(2026-11-13): 데이터 이용 허락 받음 → Message Batches API 경로 추가 후 실제 라벨링 실행

- [x] 라벨 가이드 문서: 경계 사례 포함 예시 8건 이상(학습 기간에서만, 삼바 포함) — `notes/05-label-guide.md`, train 사건 예시 9건. 삼바(화이자)는 dev 라 Q16 에 따라 제외
- [x] judge는 `claude-opus-5-5`, temperature 0, 03의 주장·판정 스키마와 동일한 출력 — 단 이 모델은 temperature 를 받지 않음(400) → effort 고정 + 2회 일관성으로 대체
- [x] judge 입력에 엔진 출력이 들어가지 않음을 테스트로 확인
- [ ] train·dev·test 전 사건 라벨링, 같은 입력 2회 일관성 측정 — 명령(`xcheck label --split … --send`)과 일관성 계산은 구현·테스트, 실제 실행 보류
- [ ] 분할별·라벨별 건수 보고(특히 정정 후 일치 건수), 토큰·비용 합계 — 요약 파일 형식 구현. 실행 전 dry-run 어림: judge 호출 dev 55 / train 280 / test 277, 2회 합계 약 $57(dev $5, train $26, test $26 — 출력 토큰 가정치 기반 어림, $40 초과 가능성: effort low 또는 Batch API 50% 할인 검토)
- [ ] Message Batches API 경로(`--batch`): 제출·대기·결과 회수·캐시 저장, 실패 요청 재시도, 비용 50% 반영
