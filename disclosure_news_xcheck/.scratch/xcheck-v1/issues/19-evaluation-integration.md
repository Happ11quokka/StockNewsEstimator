# 19: 평가 통합과 통과 기준 재정의

**What to build:** run_eval 보고서가 네 층(16 FinDVer 별도 보고, 17 숫자 정답 지표, 18 변형 통과율, Claude judge 참고치)을 정답 출처와 독립성 표시와 함께 내고, 모든 지표에 기사 단위 부트스트랩 95% CI 를 붙인다. 통과 기준을 새 지표로 다시 정해 첫 테스트 접근 전에 기록한다.

**Blocked by:** 17, 18

**Status:** done — 단, 통과 기준 v2 숫자는 사용자 확인 대기(아래 제안, 아직 `runs/gate.json` 에 적용 안 함)

- [x] 보고서·실험 로그에 층별 지표와 CI, 정답 출처 표시
- [x] dev 로 새 지표 기준선
- [x] 통과 기준 재정의 구현(runs/gate.json v2, 근거 기록) — 테스트 접근 전. **숫자 확정·적용은 사용자**(`xcheck gate --redefine v2 --reason ...`)
- [x] live 분할 로드 복구: 가이드 v2 정렬로 `mentions_contract`(금액 파서 공유)가 바뀌어 동결된 live manifest 와 기사 선택이 어긋남(9건 들어오고 6건 빠짐 → ManifestError). 선택 결과(사건, url)를 manifest 에 고정하고 load 는 그 목록을 따르게 해, 이미 붙인 live 라벨(561기사)과 맞춘다. 파서가 바뀌어도 동결 분할은 안 바뀌게 테스트.

## 결과 (2026-11-13)

### 보고서 층 (`xcheck.evaluate.layers`, `run_eval` → `metrics.headline` · `metrics.layers`)

| 층 | 정답 출처 | 독립 | 지표 |
|---|---|---|---|
| gold_numeric | 규칙 기반 숫자 정답(17, LLM 없음, 엔진 코드 안 씀). run_eval 이 이 실행의 사건·기사로 바로 만든다(파일 안 읽음, 정답 SHA-256 기록) | 예 | 같은 기사·같은 필드에서 span 같음 → span 위치 겹침 순으로 1:1 짝. 짝 없는 정답 = 엔진 누락 → 판단불가. **decided**(정답 판단불가 제외) 라벨별 P/R/F1·macro-F1·판정 정밀도, **all**(판단불가 포함 4분류), 추출 재현율(전체·판정 주장) |
| metamorphic | 변형 구성(18, 모델 라벨 없음) | 예 | 유형별·전체 통과율. `run_eval(metamorphic_cases=)` 로 같은 실행 안에서 |
| citations | DART DB 결정론 대조 | 예 | 인용 유효성 = 근거 공시가 기준일에 보이고(after_as_of 아님) 근거 필드 값이 그 공시에 있음. judge 확인 단계 없음. as-of 위반 |
| judge_reference | Claude judge 라벨 | **아니오** — "같은 계열 참고치(독립 아님)" | 예전 macro-F1(맨 위 `metrics.macro_f1` 와 같음). 라벨 가이드 v2, 지금 가이드 v2.1(상대방 실명 규칙) 표시 |
| findver | FinDVer(16) | 예 | 별도 명령·별도 보고(표시만) |

- CI: 기사 단위 복원 추출 2000회 백분위(시드 19). 변형은 원본 기사 단위(18 과 같음).
- **테스트 접근 1회 = 기사 + 변형 사례**: `xcheck eval --split test --send --purpose ...` 가 `DATA_DIR/metamorphic/test.jsonl` 을 읽어 같은 실행에서 돌린다. 접근 기록 줄에 `metamorphic_cases`(수)·`metamorphic_cases_sha256`. 사례 분할·사건이 실행 분할과 다르면 verify 전에 거부. `xcheck metamorphic --split test --send` 는 거부(접근 두 번 방지, dry-run·사례 생성은 됨).
- 변형 사례 LLM 비용은 `layers.metamorphic.cost` 로 따로(기사당 비용에 안 섞임).
- 실험 로그·출력에 기사 원문 조각 없음. 주장별 짝은 `runs/eval/<run_id>.json` 의 `gold_pairs`·`metamorphic_cases`.

### dev 새 지표 기준선 (커밋 b75ebb5, run `20261113T022345648080Z`, 엔진 = 가이드 v2 엔진 e5ec2d6 과 같음)

| 지표 | 값 | 95% CI |
|---|---|---|
| 숫자 정답 macro-F1(정답 판단불가 제외, 주장 64) | **0.787** | 0.661–0.879 |
| 숫자 정답 macro-F1(판단불가 포함, 주장 155) | 0.800 | 0.714–0.871 |
| 숫자 정답 판정 정밀도(엔진이 판정한 49주장) | 1.000 | 1.000–1.000 |
| 숫자 정답 추출 재현율(전체 155 / 판정 64) | 0.632 / 0.938 | 0.540–0.727 / 0.848–1.000 |
| 변형 통과율(252) | 0.861 | 0.800–0.914 (counterparty_swap 0/26, 나머지 유형 0.91~1.00) |
| 인용 유효성(근거 133) | 1.000 | 1.000–1.000 |
| as-of 위반 | 0 | |
| judge 대비 macro-F1(참고, 독립 아님) | 0.846 | 0.758–0.914 |

- 숫자 정답 판정 라벨별(decided): 일치 P 1.00 R 0.93(41) · 정정 후 일치 1.00/1.00(7) · **불일치 P 1.00 R 0.25(16)**. 엔진은 판정할 때 틀린 적이 없고(정밀도 1.0), 정답 불일치 16건 중 12건을 판단불가로 낸다. 17 일치도 표의 최다 어긋남(정답 불일치 out_of_range ↔ judge 판단불가, 사건 안 다른 계약 문장)과 같은 유형이라 **정답 쪽 잡음일 가능성이 크다** — macro-F1 의 상한을 깎는 주된 요인.
- 추출 재현율 전체 0.632 은 정답 판단불가 주장(누적·전망·다른 계약 숫자 91건)을 엔진이 안 뽑는 탓. 판정 주장 기준은 0.938.
- judge 대비 0.846 은 11 의 0.812(d9272fb, 가이드 v1 엔진)보다 높다 — v2 엔진·v2 라벨로 처음 잰 값.
- 지출: 첫 실행 $0.44(dev 기사 47건 서술 판정 캐시 미스), 같은 커밋 재실행 $0.00. **합계 $0.44**(상한 $3).

### 통과 기준 v2 제안 (아직 적용 안 함 — 확인 후 `xcheck gate --redefine v2 --reason "..." [--set 이름=값]`)

| 기준 | 제안값 | dev 기준선 | 근거 |
|---|---|---|---|
| min_gold_macro_f1 (점추정, 판단불가 제외) | 0.70 | 0.787 [0.661–0.879] | dev CI 폭 ±0.11, 정답 불일치 클래스에 잡음 가능성 → 0.80 은 dev 점추정보다 높아 잡음만으로 실패. 하한 CI 를 쓰자면 0.60 수준이 같은 엄격도 |
| min_gold_decided_precision | 0.95 | 1.000 | 엔진이 '판정했을 때 맞는가'. 판단불가로 빠지는 것보다 틀린 판정이 더 위험 → 가장 엄격하게 |
| min_gold_extraction_recall_decided | 0.85 | 0.938 [0.848–1.000] | 정답이 판정 가능한 숫자 주장을 엔진이 놓치지 않는가. dev CI 하한 근처 |
| min_metamorphic_pass_rate | 0.90 | 0.861 (상대방 제외 0.960) | ticket 20(상대방 실명 불일치) 반영을 전제. 지금 엔진은 실패 |
| min_metamorphic_type_pass_rate | 0.70 | 최저 0.000(counterparty_swap) | 한 유형이 통째로 무너지는 것을 막는 바닥. 테스트는 유형별 수십~수백 건이라 바닥이 의미 있음 |
| min_citation_validity | 0.95 | 1.000 | 기계 검사라 judge 와 무관. D11 인용 정밀도와 같은 숫자 |
| max_as_of_violations | 0 | 0 | 하드 게이트, 조정·재정의 불가 |
| max_gold_dev_drop_pp (테스트만) | 10 | — | 같은 커밋 dev 대비. dev 숫자 정답 macro-F1 CI 반폭이 약 11%p 라 5%p 는 잡음 범위 안 → 10 |

- judge 참고치는 판정에서 뺀다(같은 계열). 보고서에는 계속 낸다.
- 재정의는 1회, 첫 테스트 접근 전, 이유 필수, 층 지표가 있는 dev 실행이 실험 로그에 있어야 함(기록: `runs/gate.json` 의 `version: 2`, `redefinitions[0]` = ts·commit·reason·baseline_run_id·before·after). 기존 기준 숫자 1회 조정은 별개로 남는다(v2 기준 이름으로).
- `xcheck gate --proposal` = 제안값과 가장 최근 dev 실행의 v2 판정(쓰지 않음). 지금 dev 는 변형 두 기준에서 실패.
- **테스트 접근 비용 주의**: 테스트 1회 = 기사 468 + 변형 사례 1502. 캐시 없는 상한 어림 $10.5 + $33.9 ≈ $44(실제는 그보다 낮을 것, dev 첫 변형 실행은 사례당 약 $0.013 → 1502 ≈ $19). 비용을 줄이려면 테스트 변형 사례를 유형별 상한으로 표본추출하는 결정이 첫 접근 전에 필요(사례 파일을 바꾸면 해시가 바뀌므로 접근 전에만).

### live 분할 복구

- `splits/live_manifest.json` v2: `splits.live.selection` = [(사건 ID, url)] 561건 고정. 라벨 파일(live.run1.jsonl)의 (사건, url) 로 다시 만든 분할의 사건 ID 해시·내용 해시가 **동결 당시와 같음을 확인한 뒤에만** 썼다(`pin_live_selection`, `xcheck dataset live-pin`). 동결 해시 그대로라 분할을 바꾼 것이 아니라 동결 당시 기사 목록을 적어 넣은 것.
- `load_split("live")` 는 목록이 있으면 선별 규칙(`select_articles`/`mentions_contract`) 대신 목록을 따른다 → 186사건/561기사 로드 확인. 새 동결(`live-build --freeze`)도 목록을 함께 쓴다.
- 테스트: 금액 파서를 바꿔도(전부 None) 동결 분할 기사 그대로 · 예전 형식 manifest 는 파서 변경으로 거부되다가 목록 고정 뒤 로드 · 동결본과 다른 목록은 거부하고 파일 그대로.
- gold `_load_events` 의 live 우회는 이제 안 타지만(정상 로드) 남겨 둠.

### 그 밖

- `xcheck label` dry-run 의 Batch 캐시 없는 상한이 호출 1번일 때 캐시 어림보다 작던 문제(가이드 v2.1 로 길어져 드러남, 스위트 1건 실패) → 상한 = 둘 중 큰 값.
- tests: `config.DATA_DIR` 를 tmp 로 고정(레포 data/ 의 실제 변형 사례를 CLI 테스트가 읽지 않게).
