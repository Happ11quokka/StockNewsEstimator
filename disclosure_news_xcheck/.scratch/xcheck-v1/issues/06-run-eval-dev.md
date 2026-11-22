# 06: dev 평가 run_eval

**What to build:** 명령 하나로 manifest를 검증하고 dev 사건 전체에 verify를 돌려 judge 라벨과 비교해 macro-F1(4분류)·라벨별 F1·혼동행렬·인용 정밀도·as-of 위반·기사당 비용과 지연을 내고, 실험 로그에 한 줄을 남긴다. 기준선 첫 수치가 여기서 나온다.

**Blocked by:** 02, 04, 05

**Status:** in-progress — 코드·오프라인 테스트 완료, dev 기준선 실행은 보류(데이터 이용 조건 사용자 결정 + 05 judge 라벨 대기)

- [x] 인용 정밀도: 근거 필드 값 결정론 대조 + 서술형은 judge 확인
- [x] few-shot 예시에 학습 분할 밖 사건이 들어가면 실행 거부
- [x] 테스트: 정답을 아는 가짜 예측에 대해 지표가 손 계산 값과 같음
- [x] 실험 로그 형식(설정, 지표, 커밋) 확정
- [ ] dev 기준선 지표 보고 — **보류**: 기사 원문(BigKinds/매경)을 API로 보내도 되는지 사용자 확인 대기. 05 judge 라벨(`data/labels/dev.run1.jsonl`)도 같은 이유로 아직 없음

## 구현 메모 (2026-11-13)

모듈 `xcheck.evaluate` (테스트 `tests/test_evaluate.py`, 경계 `run_eval` + `xcheck eval` CLI만 부름)

- `run_eval(split, dart_db=, news_db=, manifest_path=, labels_dir=, label_run=1, verify=, llm=, few_shot_events=, guard=, purpose=, note=, log_path=, out_dir=)`
- 실행 전 검사(순서 고정, 하나라도 걸리면 verify 0회): manifest 검증(`load_split`) → few-shot 학습 분할 검사(`FewShotLeak`) → 테스트 분할 관문(`TestSplitLocked`) → judge 라벨 파일(`LabelsMissing`)
- 평가 대상 = 분할 기사 중 judge 라벨 줄이 있는 기사(`label.to_article` 로 같은 기사 ID). 라벨 없는 기사는 `articles_unlabeled` 로 세고 verify 하지 않음. 기준일 = 기사 발행일(KST).

### 주장 짝짓기 규칙 (`evaluate/metrics.py`)
같은 기사 + 같은 필드 안에서 1:1, 우선순위 순으로 탐욕적으로: ① span 같음(공백 무시) ② span 겹침(포함 또는 원문 구간 겹침) ③ 숫자 필드(계약금액·매출액 대비 비율)는 정규화 값 같음(제목 "1조2천억" ↔ 본문 "1조2000억원").
- 짝 없는 judge 주장 = 엔진 누락 → 예측 '판단불가'로 4분류 지표에 포함(놓치면 점수가 깎임)
- 짝 없는 엔진 주장 = 정답 없음 → 4분류 지표에서 빼고 `extraction.extra`·`extra_labels` 로만 보고
- macro-F1 = 정답이나 예측에 한 번이라도 나온 라벨의 F1 평균. 혼동행렬은 행=judge, 열=엔진

### 인용 정밀도·as-of (`evaluate/citations.py`)
엔진 근거 하나하나: DB `contract_events` 에 있음 → 접수일 ≤ 기준일(아니면 as-of 위반) → 접수일 일치 → 값 결정론 대조(금액 ±1원, 비율, 계약기간 시작·종료일, 상대방·계약명 공백 정규화). 서술 필드는 judge 가 같은 주장에서 같은 접수번호를 인용했는지까지 확인(다르면 `judge_disagrees`, judge 근거가 없으면 `unconfirmed` → `precision` 분모 제외, `precision_strict` 에선 틀림).
한계: judge 확인은 05 라벨의 근거를 재사용한다(추가 judge 호출 없음). 엔진이 같은 상대방의 옛 공시까지 인용하고 judge 가 하나만 들면 틀림으로 셀 수 있음 → 기준선 후 오류 분석(11)에서 확인.

### 실험 로그 (`evaluate/log.py`)
`runs/experiments.jsonl`(커밋 대상) 한 줄 = `ts, run_id, split, commit{sha,dirty}, config{models, label_file{run,sha256}, manifest_sha256, few_shot, purpose, note}, metrics`. metrics = macro_f1, accuracy, per_label, confusion, citations, as_of_violations(+_claims), extraction, by_sector, articles(+_unlabeled), verify_calls, cost(llm_calls, cached, 토큰, cost_usd_nominal/spent, per_article_*), latency_s(mean/p50/p95/total). 기사 원문 조각은 로그에 넣지 않고 주장별 짝은 `runs/eval/<run_id>.json`(gitignore)에.
비용: nominal = 캐시 적중도 토큰 단가로 친 값(재실행해도 같은 기사당 비용), spent = 이번에 실제 낸 돈.

### dry-run
`xcheck eval --split dev` 는 기본 dry-run(아무것도 보내지 않음, 로그도 안 남김). 실제 실행은 `--send`, `--dry-run` 이 우선. few-shot 누수는 dry-run 에선 경고로 표시.
실측 어림(2026-11-13, 로컬 데이터, 라벨 파일 없음 → 전체 기사 기준): **dev 85기사 → verify 85회, LLM 약 170회(sonnet), 약 $1.57(기사당 $0.018)**. train 415기사 약 $7.69. 실제 호출은 녹화 캐시(`data/llm_cache`)에 남아 재실행 비용 0.

### 티켓 07 연결 지점
- `run_eval(..., guard=fn, purpose=...)`: split=="test" 면 guard 없이 `TestSplitLocked`. guard(split, info{manifest_sha256, commit, purpose, events}) 는 manifest·few-shot 검사 뒤, 라벨 읽기·verify 전에 불림. 예외를 내면 실행 거부(3번째 접근).
- CLI: `xcheck/evaluate/cli.py` 의 `SPLITS` 에 "test" 추가 + `--purpose` + guard 연결.
- 통과 기준 판정은 run_eval 보고서(`metrics.macro_f1`, `citations.precision`, `as_of_violations`)를 읽으면 됨.

### 티켓 11 연결 지점
엔진에 few-shot 을 넣을 때는 프롬프트 예시마다 사건 ID(`EV…`)를 적거나 `xcheck.verify.FEW_SHOT_EVENTS` 에 올린다 → run_eval 이 manifest train 과 대조해 거부. judge 가이드 예시도 같은 검사를 받는다.
