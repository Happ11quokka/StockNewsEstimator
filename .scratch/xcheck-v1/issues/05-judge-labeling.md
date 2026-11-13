# 05: judge 라벨링

**What to build:** 라벨 가이드(4분류 정의, 반올림·합산·정정 반영 규칙, 판단불가 경계, as-of 규칙, 학습 기간 예시)를 쓰고, Opus judge가 엔진 출력을 보지 않고 기사 + 기준일까지의 사건 공시만 보고 주장별 라벨·근거·사유를 만든다. 명령 하나로 분할별 라벨 파일, 2회 실행 일관성 %, 라벨 분포, 비용 합계가 나온다.

**Blocked by:** 01, 02

**Status:** in-progress — 코드·가이드·오프라인 테스트 완료. Q18(2026-11-13): 데이터 이용 허락 받음 → Message Batches API 경로 추가 후 실제 라벨링 실행

- [x] 라벨 가이드 문서: 경계 사례 포함 예시 8건 이상(학습 기간에서만, 삼바 포함) — `notes/05-label-guide.md`, train 사건 예시 9건. 삼바(화이자)는 dev 라 Q16 에 따라 제외
- [x] judge는 `claude-opus-5-5`, temperature 0, 03의 주장·판정 스키마와 동일한 출력 — 단 이 모델은 temperature 를 받지 않음(400) → effort 고정 + 2회 일관성으로 대체
- [x] judge 입력에 엔진 출력이 들어가지 않음을 테스트로 확인
- [ ] train·dev·test 전 사건 라벨링, 같은 입력 2회 일관성 측정 — 명령(`xcheck label --split … --send`)과 일관성 계산은 구현·테스트, 실제 실행 보류
- [ ] 분할별·라벨별 건수 보고(특히 정정 후 일치 건수), 토큰·비용 합계 — 요약 파일 형식 구현. 실행 전 dry-run 어림: judge 호출 dev 55 / train 280 / test 277, 2회 합계 약 $57(dev $5, train $26, test $26 — 출력 토큰 가정치 기반 어림, $40 초과 가능성: effort low 또는 Batch API 50% 할인 검토)
- [x] Message Batches API 경로(`--batch`): 제출·대기·결과 회수·캐시 저장, 실패 요청 재시도, 비용 50% 반영 — 오프라인 테스트 완료(가짜 배치 클라이언트), 실제 실행은 머지 뒤 사용자가

## 구현 메모 — Batch 경로 (2026-11-13, Q18)

- 명령: `uv run xcheck label --split dev --split train --split test --send --batch`. `--batch` 만 주면(= `--send` 없이) dry-run 이고 Batch 어림 가격도 보여 준다.
- 실측 dry-run(2026-11-13, 2회 실행 합계): 정가 $56.87 → **Batch $28.44 ~ $37.49** (dev $2.48~3.28 / train $13.19~17.34 / test $12.77~16.87). 범위의 위쪽은 배치 안 프롬프트 캐시가 한 번도 안 맞는 경우(배치 캐시 적중은 best-effort). 출력 토큰은 여전히 가정치.
- 흐름(`xcheck.llm_batch.run_batches`, `xcheck.label.submit_batch` / `label_split(batch=True)`)
  1. 분할마다 모든 실행(run1, run2)의 judge 요청을 `LLM.prepare` 로 만든다 = 동기 경로와 **같은 요청 본문·같은 캐시 키**. 이미 캐시에 있는 요청은 뺀다.
  2. CLI 는 모든 분할을 먼저 제출만 하고(`submit_batch`), 그다음 분할 순서대로 폴링·회수한다 → 기다림은 한 번.
  3. 배치 한도(10만 건 / 256MB, 코드는 200MB 여유)를 넘으면 여러 배치로 나눈다.
  4. 제출 직후 배치 id·custom_id 를 `DATA_DIR/labels/<split>.batch.json` 에 저장. 중단(Ctrl-C, 터미널 종료)되면 **같은 명령을 다시** 돌리면 저장된 배치를 이어서 폴링하고, 어느 배치에도 없는 요청만 새로 제출한다.
  5. 회수한 결과는 `LLM.store` 로 각 실행의 캐시에 쓴다(run1 = `llm_cache/`, run2 = `llm_cache/judge_run2/` — 기존 동기 경로와 같은 분리라 2회 실행이 서로 다른 응답을 유지). 캐시 레코드에 `batch_id`, 로그 줄에 `batch: true, run: n` 과 50% 단가 비용.
  6. 이어서 평소 라벨 루프가 돈다 → 캐시 재생으로 라벨 파일·요약을 쓴다. 그래서 `--batch` 없이 다시 돌려도 같은 라벨 파일이 나온다.
- custom_id = `r<run>-<캐시 키 앞 56자>`(64자 이내, 영숫자·하이픈). 한 배치에 run1·run2 의 같은 본문이 함께 들어가도 구분된다.
- 실패 처리(결정): errored / expired / canceled / refusal / 출력 JSON 파싱 실패는 캐시에 쓰지 않고, 라벨 루프에서 **동기 호출로 다시** 묻는다(정가, server-side fallback 포함 — Batch 요청에는 `fallbacks` 를 넣을 수 없어서 거절 대체도 동기 쪽이 맡는다). 실패가 많으면(예: 배치 만료) 동기 비용이 커지므로, 요약의 `batch.failed` 를 확인한다. 배치를 다시 제출하는 방식은 쓰지 않았다(단순성 우선).
- 요약(`<split>.summary.json`) 추가 항목: `batch` = {batch_ids, requests, already_cached, succeeded, failed}, `cost_by_run[n].batch` = Batch 로 받은 응답 수. `cost_usd` = Batch 비용(50%) + 동기 대체 비용(정가). 토큰 합계는 라벨 루프의 캐시 재생 줄에서 센다(이중 계산 없음).
- 주의: 다 받은 뒤 같은 명령을 다시 돌리면 전부 캐시 재생이라 요약의 `cost_usd` 가 0 으로 덮인다(동기 경로와 같은 의미 = 이번 실행에서 쓴 돈). 실제 지출은 `runs/llm_calls.jsonl` 의 `batch: true` 줄과 `<split>.batch.json` 에 남는다.
- 테스트: tests/test_label.py 의 `FakeAnthropic`(messages.batches.create/retrieve/results + 동기 beta.messages.create 대역). 캐시 재생 동일성, 50% 비용, 2회 독립, 실패 → 동기 대체, 중단 후 재개, 한도 분할, 오프라인 거부, 제출만/회수, dry-run Batch 가격, CLI `--send --batch`.
