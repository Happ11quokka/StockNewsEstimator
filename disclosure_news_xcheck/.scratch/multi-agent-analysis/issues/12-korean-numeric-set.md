# 12: 한국판 수치 문항과 규칙 채점기

**What to build:** 원본의 질문 유형을 빌려 한국 상장사 수치 문항을 만든다. 정답은 OpenDART 공식 수치에서 계산한다. 답안 파일을 넣으면 LLM 없이 점수가 나온다. 목표는 50문항이다.

스펙: `../spec.md` (User Stories 39, 41, 43)

**Blocked by:** None (can start immediately)

**Status:** resolved

- [x] 기업과 문항을 고르는 규칙을 먼저 정하고, 에이전트 점수를 보고 고르지 않는다
- [x] 문항마다 유형, 기준일, 정답, 단위, 기간, 허용 오차, 공식 출처가 있다
- [x] 정답에 쓴 공식 수치를 고정해 두어 같은 정답을 다시 만들 수 있다
- [x] 정답 코드는 에이전트의 재무·계산 도구 코드를 쓰지 않는다
- [x] 정정공시, 연결·별도, 누적·분기 값이 헷갈리는 문항은 조건을 밝히거나 뺀다
- [x] 값, 단위, 기간을 규칙으로 채점하고 LLM을 부르지 않는다
- [x] 단위 변환, 반올림, 기간 오류, 답 없음을 테스트한다
- [x] 자료 출처와 한계를 문항 세트와 함께 남긴다

## Comments

- 해결(2026-12-19). 50문항(Simple retrieval - Quantitative 20, Numerical Reasoning 15, Trends 5, Market Analysis 5, Financial Modeling 5), 기업 20곳, 기준일은 모두 2026-11-30. 테스트 `tests/test_krnum.py` 78개(전체 545 통과, 모두 오프라인).
- 파일: `benchmarks/kr_numeric/` 의 `questions.jsonl`, `gold.jsonl`, `snapshot.json`, `selection.json`, `README.md`(선정 규칙·출처·허용 오차·한계). 선정 규칙은 문항을 만들기 전에 먼저 커밋했고(9a317a3) 그 뒤 바꾸지 않았다.
- 14가 쓸 진입점(`from xcheck.krnum import …`)
  - `load_questions()` → `id, type, template, stock_code, stock_name, as_of, question`. `question` 을 그대로 `research` 에 넘긴다. 끝에 답 형식 안내가 붙어 있고 정답은 없다.
  - `load_gold()` → `id, slots[{period, value, unit, tolerance}], sources[…]`. 에이전트 쪽에 넘기지 않는다.
  - `grade(gold, answer) → Grade(id, correct, reason, slots)`, `grade_all(golds, {id: 답안 글})`, `summarize(questions, grades)`. 답안에 없거나 None·빈 글이면 `no_answer` 오답이므로 실패와 상한 도달은 None 으로 넘기면 된다. 모르는 ID 는 ValueError.
  - 사유: `ok, no_answer, format, conflict, period, unit, value`. CLI 는 `xcheck krnum build | grade --answers <jsonl> | fetch`(fetch 만 네트워크).
  - 해시로 고정할 것: `questions.jsonl`, `gold.jsonl`, `src/xcheck/krnum/grade.py`(허용 오차는 gold 안에 있다).
- 14가 알아야 할 점
  - 채점기는 글 속 `정답: 기간=값` 줄만 읽는다. 보고서를 글로 펼칠 때 한 줄 결론에 이 줄이 남아야 한다. 근거 검사(04 이후)가 그 문장을 빼거나 "확인 못 함"으로 바꾸면 오답이 된다. `[E1]` 같은 대괄호 근거 표시는 무시한다. `no_answer`·`format` 이 많으면 능력보다 형식 문제일 수 있으니 시범 실행에서 본다.
  - 문항에 필요한 자료가 03의 도구로 모두 닿는지 확인해야 한다. 별도 재무제표(`separate_net`), 유통주식수(`float_shares`, 사업보고서 '주식의 총수'), 현금배당금총액(`payout`, '배당에 관한 사항'), 3분기 3개월 값(`quarter_revenue`)이 해당한다. 도구가 못 닿아도 문항은 빼지 않았다(점수를 예상해 고르지 않는다는 규칙).
  - 기업이 겹쳐 문항끼리 완전히 독립은 아니다(20곳에 50문항). 신뢰구간을 해석할 때 밝힌다.
  - 시범 5문항은 틀이나 유형이 겹치지 않게 ID 로 미리 고정하면 된다. 여기서는 고르지 않았다.
- 2026-12-19 리뷰 뒤(실행 전): 채점기가 띄어쓰기 없는 쉼표 구분(`24.12%,2025년=`)과, 기간 뒤 괄호가 회차나 같은 기간의 날짜뿐인 표기(`2025년(제57기)=`, `2025년 (2025.01.01~2025.12.31)=`)를 받아들인다. 괄호의 날짜가 기간과 어긋나면 받지 않는다. 값 뒤 괄호에 두 번째 값을 적은 답은 전처럼 `format` 이다.
- 정답 확인: 정정·재작성·누적 불일치·항등식 위반은 코드로 뺀다(7건 제외, 이유는 `selection.json`). 출처 값 150개를 보고서 원문 29건과 대조해 147개가 그대로 있고, 3개는 소수점 표기만 다르다(86.60 과 86.6). 이 대조는 한 번 돌린 확인이고 자동 테스트에는 없다.
- 독립성: 정답·채점 코드는 `xcheck.config`, `xcheck.fsutil` 말고 다른 xcheck 모듈을 import 하지 않는다(테스트로 확인). `fetch.py` 만 요청을 보내려고 기존 `DartClient` 를 쓰고(`_get`, `list_filings`, `corp_code_xml`), 재무 응답 해석은 따로 한다. 03은 `xcheck.krnum` 을 쓰면 안 된다.
- 스펙과 다른 점: 원본의 기업 비교 문항(6번, 42번)은 `research` 가 기업 하나를 받으므로 옮기지 않았다. 42번 배당성향은 기업 하나의 값으로 바꿨다. Beat or Miss 는 공식 가이던스 수치가 없어, Adjustments 는 공식 수치만으로 답이 정해지지 않아 뺐다.
