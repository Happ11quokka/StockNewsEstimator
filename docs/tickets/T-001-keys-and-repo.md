---
id: T-001
title: 저장소 초기화와 API 키 연결 확인
status: in-progress
week: W1
depends: []
spec: §2 D2·D14, §10
---
## 목표
세 API 키가 `.env`에 저장되고 실제로 호출된다.

## 할 일
- [x] 프로젝트 루트 `git init`, `.gitignore`(.env, 중첩 레포, 대용량 데이터 제외)
- [x] `scripts/setup-keys.sh` — 키 입력(숨김) + 연결 확인
- [ ] 스크립트 실행 결과: Anthropic 200 / OpenDART status 000 / NAVER_HUB 200
- [ ] `.env.example` 작성(값 없이 이름만)

## 완료 기준
세 API 모두 정상 응답. NAVER_HUB가 실패하면 T-002에서 경로부터 확인.
