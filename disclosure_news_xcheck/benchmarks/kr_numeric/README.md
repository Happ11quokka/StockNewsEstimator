# 한국판 수치 문항 (kr_numeric)

한국 상장사의 공식 수치로만 답할 수 있는 문항과 정답이다. 정답과 채점에 LLM을 쓰지 않는다.
티켓: `.scratch/multi-agent-analysis/issues/12-korean-numeric-set.md`

## 선정 규칙

이 절은 문항을 만들기 전에 먼저 커밋했다. 그때까지 본 자료는 API 응답 모양을 보려고 조회한 삼성전자뿐이다.
에이전트에게 문항을 풀려 보지 않았고, 예상 난이도나 예상 점수로 기업·문항을 고르지 않는다.

**기준일**은 모든 문항이 2026-11-30이다. 2026년 3분기보고서 제출 기한(2026-11-16)이 지난 뒤다.

### 기업

1. OpenDART 고유번호 파일에서 종목코드가 있는 모든 법인의 2025년 사업보고서 주요계정을 조회한다.
2. 연결 매출액(원화) 내림차순으로 순위를 매긴다.
3. 1~100위를 5개씩 20구간으로 나누고, 구간마다 순위가 높은 쪽부터 조건을 모두 만족하는 첫 기업을 뽑는다.
   없으면 그 구간은 비운다.
   - 유가증권시장 또는 코스닥 상장(법인구분 Y, K)
   - 12월 결산
   - 금융·보험업이 아님(업종코드 64, 65, 66으로 시작하지 않음)
   - 2023~2025년 사업보고서와 2026년 반기·3분기보고서의 연결 재무제표가 조회됨

### 문항 유형

Finance Agent 공개 50문항(vals-ai/finance-agent, MIT, 커밋 72239d1)의 유형에서, 공식 재무 수치로 답이 하나로 정해지는
것만 빌린다. 경영진 가이던스가 필요한 유형(Beat or Miss), 서술형, 미국 기업 고유 지표, 여러 기업을 비교하는
문항은 뺀다(조사 함수가 기업 하나를 받는다).

| 틀 | 원본 유형 | 원본 예 | 한국판 |
|---|---|---|---|
| annual_op | Simple retrieval - Quantitative | 28번 | 2025년 연결 영업이익 |
| quarter_revenue | Simple retrieval - Quantitative | 41번 | 2026년 3분기(7~9월) 3개월 연결 매출액 |
| separate_net | Simple retrieval - Quantitative | 37번 | 2025년 별도 당기순이익 |
| float_shares | Simple retrieval - Quantitative | 11번 | 2025년 말 보통주 유통주식수 |
| revenue_cagr | Numerical Reasoning | 10번 | 2023~2025년 연결 매출액 연평균 성장률 |
| inventory_turnover | Numerical Reasoning | 15번 | 2025년 재고자산회전율(매출원가 ÷ 평균 재고) |
| effective_tax | Numerical Reasoning | 20번 | 2024·2025년 유효법인세율과 변화(bp) |
| fcf_margin | Trends | 14번 | 2023~2025년 잉여현금흐름 마진 |
| payout | Market Analysis | 42번 | 2025년 연결 현금배당성향(기업 하나) |
| gross_projection | Financial Modeling Projections | 31번 | 매출 연 10% 성장, 매출총이익률 200bp 하락 때 2027년 매출총이익 |

틀마다 5문항, 모두 50문항이 목표다. 기업을 매출 순으로 0~n-1번이라 할 때 k번째 틀(0부터)은
`(k + 7j) mod n` (j = 0, 1, 2, …) 순서로 훑어, 아래 제외 조건에 걸리지 않는 첫 5개 기업을 쓴다.
5개가 안 되면 모자란 채로 둔다.

### 제외 조건

정답을 하나로 정할 수 없는 문항은 코드로 뺀다. 뺀 이유는 `selection.json` 에 남긴다.

- 쓰는 보고서에 기준일까지 접수된 [기재정정]이 있거나, API가 준 값의 접수일이 기준일보다 늦다.
- 필요한 표준 계정코드가 해당 재무제표에 없거나 두 줄 이상이다. 원화가 아니다.
- 전년·전전년 값이 그해 사업보고서의 값과 0.1% 넘게 다르다(재작성).
- 3분기 3개월 값이 `3분기 누적 − 반기 누적` 과 0.1% 넘게 다르다.
- 항등식이 0.1% 넘게 어긋난다: 매출액 − 매출원가 = 매출총이익, 세전이익 − 법인세비용 = 계속영업이익(없으면 당기순이익).
- 유통주식수가 발행주식총수 − 자기주식수와 다르다.
- 비율의 분모가 0 이하이거나, 유효법인세율이 0~100% 밖이다.
- 배당성향을 다시 계산한 값이 회사가 적은 값과 0.2%p 넘게 다르거나, 현금배당이 없다.

## 결과

50문항, 기업 20곳. 틀마다 5문항이 찼다. 유형별로 Simple retrieval - Quantitative 20, Numerical Reasoning 15,
Trends 5, Market Analysis 5, Financial Modeling Projections 5다. 훑다가 뺀 7건의 이유는 `selection.json` 에 있다.

규칙을 커밋한 뒤 선정 규칙은 바꾸지 않았다(위 표에서 separate_net 의 원본 번호를 45에서 37로 바로잡았을 뿐이다. 45번은
Adjustments 유형이다). 구간 둘(21~25위, 91~95위)에서 첫 후보가 빠졌는데, HD한국조선해양과 코오롱은
지주회사라 업종코드가 64992(금융)여서다.

## 파일

| 파일 | 내용 |
|---|---|
| `questions.jsonl` | 문항: id, type, template, stock_code, stock_name, as_of, question(답 형식 안내 포함). 정답은 없다 |
| `gold.jsonl` | 정답: id, slots(period, value, unit, tolerance), sources(API, 보고서, 접수번호, 접수일, 계정, 원값, DART 링크) |
| `selection.json` | 틀별로 뽑힌 기업과 뺀 이유 |
| `snapshot.json` | 정답 계산과 확인에 쓴 OpenDART 값, 매출 순위 100곳, 공시 목록 |

```
uv run xcheck krnum build                          # 스냅샷 → 문항·정답(오프라인)
uv run xcheck krnum grade --answers answers.jsonl  # 줄마다 {"id", "answer"}, 오프라인
uv run xcheck krnum fetch                          # 스냅샷 새로 받기(OpenDART 약 250회, 정답이 바뀔 수 있음)
```

## 허용 오차

| 단위 | 허용 오차 |
|---|---|
| 원 | 정답의 0.5%와 5천만원 중 큰 값 |
| % | 0.1%p (배당성향은 0.2%p) |
| bp | 10bp |
| 회 | 0.05회 |
| 주 | 정답의 0.1% |

칸이 여러 개인 문항은 모두 맞아야 정답이다. 기간은 연간·분기·누적·시점을 구분한다.

## 자료 출처

금융감독원 OpenDART API: corpCode, fnlttMultiAcnt(순위), company, fnlttSinglAcntAll(재무제표), alotMatter(배당),
stockTotqySttus(주식 총수), list(공시 목록). 2026-12-19에 받았다.

정답에 쓴 값 150개(문항 사이 중복 포함)를 보고서 원문(document.xml) 29건과 대조했다. 147개는 같은 숫자가 원문에 있고,
나머지 3개는 배당성향의 소수점 표기만 다르다(API 86.60, 원문 86.6).

질문 유형은 Finance Agent(https://github.com/vals-ai/finance-agent, MIT, 커밋 72239d1)의 공개 문항에서 빌렸고,
문장은 한국 공시에 맞춰 새로 썼다.

## 한계

- 질문을 우리가 만들었고 재무 수치에 치우친다. 뉴스나 사업 영향을 조사하는 능력은 재지 않는다.
- 매출 100위 안의 비금융 기업뿐이다. 지주회사 일부도 업종코드 때문에 빠졌다.
- 주요계정 API에 원화 '매출액'이 없는 기업은 순위에 들어가지 않는다.
- 재작성이나 기재정정이 있으면 빼므로 실제보다 깔끔한 사례에 치우친다.
- 한 기업이 여러 문항에 나와 문항끼리 완전히 독립은 아니다.
- 채점기는 '정답:' 줄만 읽는다. 값이 맞아도 형식을 지키지 않으면 오답이 되므로 사유(`no_answer`, `format`)를 함께 본다.
- 채점기는 연결·별도 표기를 읽지 않고 값으로만 가린다.
- 문항과 정답이 공개 레포에 있다. 인터넷을 검색하는 에이전트에게 쓰려면 이 레포를 막아야 한다.
