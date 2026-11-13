# 08: judge 50건 검수

**What to build:** 테스트 라벨에서 라벨별 층화로 50건을 뽑아, 한 페이지에서 기사·공시 필드·judge 라벨과 사유를 보며 동의/수정을 고를 수 있게 한다. 본인이 검수를 마치면 judge 정확도와 오류 유형이 기록된다.

**Blocked by:** 05

**Status:** ready-for-agent

- [x] 층화 50건 추출(시드 고정)
- [x] Q18: 코드가 판단불가로 고정한 주장(전망·추정, 누적·합계)은 표본 모집단에서 제외 — 제외 건수는 sample.json `excluded`
- [x] 검수 페이지: 30분 안에 끝낼 수 있는 한 화면 구성, 결과 저장
- [ ] (사람) 본인이 50건 검수 완료
- [ ] judge 정확도 % + 라벨별 오류 메모; 85% 미만이면 가이드 수정 후 05 재실행 여부를 사용자에게 제시

## 구현 메모 (2026-11-13, 코드 완료 · 실제 라벨 대기)

코드는 `xcheck.audit` + `xcheck audit` CLI. 합성 라벨로만 테스트(tests/test_audit.py). 실제 검수는 05 의 `test.run1.jsonl` 이 생긴 뒤.

검수자 순서
1. `uv run xcheck audit sample` — `DATA_DIR/labels/test.run1.jsonl` 에서 judge 라벨별 층화 50건(시드 20240701). 층마다 같은 몫, 모자란 층은 전부 넣고 남는 몫은 큰 층부터. `DATA_DIR/news.sqlite` 가 있으면 `load_split` 으로 사건을 다시 만들어 judge 가 본 공시(같은 사건, 기준일까지) 전체를 붙이고, 없으면 judge 근거 공시만 붙인다. 이미 표본이 있으면 거부(`--force`).
2. `uv run xcheck audit serve` — 127.0.0.1:8765 로컬 서버(표준 라이브러리), 브라우저 자동 열림. 결정마다 `DATA_DIR/audit/review.json` 에 자동 저장, 새로 고침·재실행해도 이어서. 외부 요청 없음.
   - 단축키: A 동의 · 1~4 정답 라벨(judge 와 다르면 수정) · Q~I 오류 유형 · N 메모 · Enter/→ 다음 · ← 이전 · F 공시 전체 필드 · U 미검수로.
   - 서버 없이: `audit/audit.html` 을 파일로 열면 브라우저 저장소에 두고 「결과 내보내기」로 review.json 을 받는다(`audit report --review <파일>`).
3. `uv run xcheck audit report` — 정확도(검수 항목 기준) + 모집단 라벨 비중 가중 추정, judge 라벨별 정확도, 혼동표, 오류 유형·메모 → `DATA_DIR/audit/report.json`. 통과 판단은 두 정확도 중 낮은 값 ≥ 85%, 50건을 다 본 뒤에만. 미달이면 「가이드 수정 후 05 재실행 여부를 사용자에게 제시」를 next_step 으로 낸다.

검수 단위는 judge 주장 하나. 전망·추정/누적·합계 주장(코드가 판단불가로 고정)은 judge 판단이 아니므로 모집단에서 뺀다(Q18). 뺀 건수는 `sample.json` 의 `excluded` = {forced_unknown, by_kind{전망·추정, 누적·합계}} 에 남고 `audit sample` 출력에도 찍힌다. `population`(가중 정확도의 기준)도 제외 뒤 숫자다.
