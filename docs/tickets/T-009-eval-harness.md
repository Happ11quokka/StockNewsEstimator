---
id: T-009
title: 평가 하네스와 테스트 잠금
status: todo
week: W2
depends: [T-005]
spec: §7, §8
---
## 할 일
- macro-F1(4분류)·라벨별 F1·혼동행렬, 인용 정밀도(결정론 + 서술형 judge), as-of 위반 검사, 비용·지연
- `--split test` 실행 시 `runs/TEST_ACCESS.md` 자동 기록, 3번째 실행 거부
- 실험 로그 형식(`runs/*.jsonl`, `runs/LOG.md`)

## 완료 기준
가짜 예측으로 지표가 계산되고, test 3회차가 거부되는 테스트 통과.
