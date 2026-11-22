# 07: 테스트 잠금과 통과 기준 판정

**What to build:** 테스트 분할 평가는 최대 2회만 허용되고, 실행할 때마다 시각·커밋·목적이 접근 기록에 남으며, 3번째는 거부된다. 평가 결과에 대해 통과 기준(dev 대비 하락 5%p 이내, macro-F1 ≥ 0.80, 인용 정밀도 ≥ 0.95, as-of 위반 0)이 자동 판정된다.

**Blocked by:** 06

**Status:** done

- [x] 테스트: 1·2회차는 기록이 남고 3회차는 거부
- [x] 통과 기준 자동 판정 출력(기준별 통과/실패와 값)
- [x] 기준 숫자는 기준선 측정 후 1회만, 이유와 함께 조정 가능(2회째 조정 거부)

## 구현 메모 (2026-11-13)

모듈 `xcheck.evaluate` (`access.py` 관문, `gate.py` 판정·조정). 테스트 `tests/test_test_lock.py` — `run_eval` 과 `xcheck eval` / `xcheck gate` CLI 만 부르고, 사건·기사·라벨은 합성, verify 는 가짜(네트워크 없음).

### 테스트 접근 관문 `TestAccess` (run_eval guard)
- 기록 `runs/test_access.jsonl`(커밋 대상, 덧붙이기만). 줄 = `{"kind":"access", n, ts, split, commit{sha,dirty}, manifest_sha256, purpose, events}`, 끝까지 간 실행은 `{"kind":"result", n, ts, run_id, gate}` 한 줄 더. 횟수 = access 줄 수, 최대 2.
- 3번째 → `TestAccessDenied`(verify 0회). 목적(`--purpose`) 없으면 거부.
- **1회 소모 시점 = verify 를 처음 부르기 직전.** dry-run, 실행 전 거부(manifest·few-shot·라벨 없음·목적 없음)는 횟수를 쓰지 않는다. **verify 를 시작한 뒤 죽은 실행은 1회로 센다**(테스트 예측을 일부 봤을 수 있음) — 로그에는 result 줄 없는 access 로 남는다.
- 덧붙이기만 검사: 로그가 git HEAD 에 커밋돼 있으면 HEAD 내용이 지금 파일의 앞부분이어야 한다. 줄을 지우거나 고치면 `TestAccessTampered`. → 테스트 실행 뒤 `runs/test_access.jsonl` 을 바로 커밋할 것.
- run_eval 의 guard 약속: guard(split, info) 가 돌려준 값에 `start()` 가 있으면 verify 직전, `done(report)` 가 있으면 끝에 부른다.

### 통과 기준 판정 (D11) — `report["gate"]`, CLI 는 기준별 `[통과]/[실패] 이름 값 ≤/≥ 기준` 출력
- `dev_drop_pp` = (dev macro-F1 − 테스트 macro-F1)×100 ≤ 5. dev = 실험 로그에서 **같은 커밋 sha + 같은 config(models·manifest_sha256·few_shot)** 의 가장 최근 dev 실행. 없으면 실패("먼저 dev 평가"). 테스트 분할에서만 판정.
- `macro_f1` ≥ 0.80, `citation_precision` ≥ 0.95(값 없으면 실패), `as_of_violations` ≤ 0. dev/train 실행에도 drop 을 뺀 3개를 판정해 보여준다.
- 실험 로그 줄 형식(06)은 바꾸지 않았다. 테스트 실행의 판정은 접근 기록 result 줄에 남는다.

### 기준 숫자 조정 — `runs/gate.json`(커밋 대상), `xcheck gate --set min_macro_f1=0.75 --reason "..."`
- 딱 1회(`adjustments` 에 이미 있으면 `ThresholdsLocked`). 이유 필수. 실험 로그에 dev 실행(기준선)이 있어야 하고 가장 최근 dev run_id 를 함께 기록. **테스트 접근이 1회라도 있으면 거부**(테스트를 보고 기준을 옮기지 않게). as-of 위반 0 은 하드 게이트라 조정 불가. 기록 = ts, commit, reason, baseline_run_id, before, after.
- `xcheck gate`(인자 없음) = 기준 숫자·조정 기록·테스트 접근 n/2 조회. docs/spec.md 의 `runs/LOG.md` 대신 gate.json 의 adjustments 가 이유 기록처다.

### 남은 것
- 실제 테스트 실행은 11(중간)·12(최종)에서. 실행 전 커밋을 깨끗이 하고(로그에 dirty 가 남는다), 같은 커밋으로 dev 를 먼저 돌려야 drop 판정이 된다.
