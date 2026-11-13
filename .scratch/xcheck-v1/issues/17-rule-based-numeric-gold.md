# 17: 규칙 기반 숫자 정답 (LLM 없음)

**What to build:** 기사 문장에서 금액·매출액 대비 비율·계약기간 표현을 정규식으로 뽑고, 기준일까지의 사건 공시 필드와 라벨 가이드 v2 숫자 규칙(반올림·절사 범위, 끝자리 0, 단위, 같은 날 합산, 정정 반영, 원대·이상)으로 결정론적으로 비교해 주장별 정답 라벨을 만든다. 엔진(xcheck.verify) 코드는 읽지도 가져다 쓰지도 않는 독립 구현이다.

**Blocked by:** None (can start immediately)

**Status:** done

- [x] 독립 모듈: 숫자 표현 추출(span·값·단위·종류) + 비교 규칙, 가이드 예시 전부를 단위 테스트로
- [x] dev·train·test·live 전 분할에 숫자 정답 파일 생성(분할별 건수·라벨 분포)
- [x] Claude judge 숫자 라벨과의 일치도 표(어긋난 사례 유형별) — 어느 쪽이 맞는지 판단은 하지 않고 기록만
- [x] 정규식이 놓치거나 애매한 표현은 판단불가로 두고 비율 보고

## 결과 (2026-11-13)

구현: `src/xcheck/gold/`(numbers·extract·compare·build·cli), 테스트 `tests/test_gold.py`(80개, 가이드 §3 숫자 예시·§6 예시 1~9 + 경계 사례).
엔진(`xcheck.verify`)·judge 프롬프트·LLM 을 import 하지 않는다(테스트로 확인). 데이터는 `xcheck.dataset` 사건·기사, DART DB `contract_events` 보기·`corrections`·`correction_items`·기타사항(외화 금액)만 읽고, 기사 본문은 `xcheck.label.to_article` 로 같은 변환을 써서 span 위치를 맞춘다.

명령: `uv run xcheck gold build --split dev|train|test|live|all` → `DATA_DIR/gold/<split>.jsonl`(주장 한 줄: 기사·span·source·start/end·field·kind·value·range·label·reason·evidence[rcept_no/field/value]·corrected_after·later_corrections) + `<split>.summary.json`.
`uv run xcheck gold agree --split dev|train` → `DATA_DIR/gold/<split>.agreement.json` + 혼동표 출력(test·live 는 거부). 엔진을 돌리지 않으므로 test 정답 생성은 테스트 접근이 아니다.

규칙 요약(가이드 v2 그대로 + 확장 표시)
- 금액 범위 = 마지막 유효 자리 u(끝자리 0 비유효) 기준 [v−u/2, v+u). 원대·여 = [v, v+u), 이상·돌파·넘는 = 하한만. 비율은 쓴 소수 자리 기준 같은 범위. 기간: N개월·N년간은 [N−0.5, N+1), "YYYY년 (M월|상반기|말)까지"·인도/준공 시점은 종료일 연·월 비교.
- 후보: 원공시 / 같은 날 체결 합 → 일치. 정정 후 값 / 같은 날 묶음 정정 반영 합 / 같은 날 원공시 + 정정 증액분 / (확장) 정정 증감분 자체 → 정정 후 일치. 날짜가 다른 공시는 더하지 않음, 해지는 쓰지 않음. 기준일 이후 정정 → corrected_after.
- 판단불가 사유: kind(누적·합계·전망·추정 문맥), far_from_filings(가장 가까운 공시 값이 1/2~2배 밖 — 다른 계약·합계로 봄), other_contract_hint(지난 3월·기존·당시 등), withheld, foreign_no_filing_value, no_filing(_value), ratio_base_differs. 실적·주가·다른 회사(◇회사= 요약 줄) 등은 field "범위 밖"으로 기록만.
- 문맥 낱말 규칙은 dev·train 의 judge 어긋남을 보고 다듬었다(test 는 집계만 봄). 1/2~2배 문턱은 엔진 메모(engine.OTHER_CONTRACT_RATIO)와 같은 값이 됐다 — 구현 뒤 노트에서 알게 됨, 코드는 보지 않음.

분할별(범위 안 숫자 주장 기준, 범위 밖 표현은 따로)

| 분할 | 기사 | 주장 | 일치 | 정정 후 일치 | 불일치 | 판단불가 | 판단불가율 | 범위 밖 |
|---|---|---|---|---|---|---|---|---|
| dev | 85 | 155 | 41 | 7 | 16 | 91 | 58.7% | 99 |
| train | 415 | 805 | 248 | 21 | 94 | 442 | 54.9% | 564 |
| test | 468 | 1039 | 430 | 15 | 79 | 515 | 49.6% | 801 |
| live | 561 | 1140 | 938 | 28 | 30 | 144 | 12.6% | 149 |

판단불가의 대부분은 far_from_filings 와 kind(누적·합계·전망). live 는 NAVER 제목+요약문이라 짧고 공시 값 그대로 쓴 기사가 많다.
live 는 `load_split("live")` 이 manifest 불일치(동결 뒤 `mentions_contract` 가 v2 금액 동치로 바뀌어 선별 기사 9건 들고 6건 빠짐)로 실패해서, 동결 당시 라벨 파일의 (사건, 기사) 561건으로 같은 기사 집합을 다시 만들었다(summary.note). 이 문제는 13/11 쪽에서 고쳐야 한다.

judge(run1) 와의 일치도 — span 겹침으로 짝, 기록만

| | 짝 | 라벨 일치 | 둘 다 판단한(판단불가 아님) 짝 | 그중 일치 | judge 만 | 정답만 |
|---|---|---|---|---|---|---|
| dev | 103 | 87.4% | 51 | 94.1% | 5 | 52 |
| train | 466 | 88.6% | 262 | 98.1% | 21 | 353 |

가장 큰 어긋남 유형: 정답 불일치(out_of_range) ↔ judge 판단불가(dev 9, train 32) — 사건 안 다른 계약(앞선 계약·자회사 계약)을 말하는 문장을 규칙은 1/2~2배 안이면 불일치로, judge 는 대응 공시 없음으로 본다. 그다음 정답 범위 밖(실적·투자 문맥) ↔ judge 일치, 정답 kind 판단불가 ↔ judge 일치. 정답만 있는 주장 대부분은 judge 가 뽑지 않은 판단불가(다른 회사·누적 숫자). 사례는 `<split>.agreement.json` 의 examples.
