---
id: T-007
title: Opus judge 라벨링 실행 (train·dev·test)
status: todo
week: W2
depends: [T-005, T-006]
spec: §6
---
## 할 일
- LLM 어댑터 + 응답 캐시(입력 해시) 구현
- 전 사건에 judge 독립 라벨링(에이전트 출력 미노출), 2회 실행 일관성 측정
- 라벨 분포(분할별·라벨별), 토큰·비용 로그

## 완료 기준
`labels/` 에 분할별 라벨 파일, 일관성 %, 비용 합계. 정정 후 일치 라벨 건수 보고.
