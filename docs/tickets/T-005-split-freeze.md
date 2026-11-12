---
id: T-005
title: 시간 분할과 dev 분할, manifest 동결
status: todo
week: W1
depends: [T-004]
spec: §4-2
---
## 할 일
- 사건 날짜(최초 공시일) 기준 2024-07-01 컷 → train / test
- train 내부 80/20 → train / dev (연도·업종 층화, 시드 고정)
- `splits/manifest.json`(사건 ID + SHA-256) 커밋, 업종 구성 비교표 생성

## 완료 기준
manifest 커밋됨. 이후 변경은 스크립트가 해시 불일치로 거부.
