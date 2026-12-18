# 06: 이전 Opus 판정과 엔진 판정을 출처별로 나란히 표시

**What to build:** 지금까지 자동 갱신이 Opus judge로 만든 기사 판정은 지우지 않는다.
- 분석 결과 카드에 "이전 판정(Opus)" 출처로 합친다.
- 같은 기사에 Opus 판정과 엔진 판정이 둘 다 있으면 덮어쓰지 않고 나란히 보여 준다.
- Opus 판정만 있는 기사는 그대로 보여 주고, 엔진 판정은 03 규칙(캐시, 예산)에 따라 추가된다.

스펙: `../spec.md` (User Stories 16–18)

**Blocked by:** 03

**Status:** resolved

- [x] 기존 라벨 파일에 있는 기사가 분석 결과에 "이전 판정(Opus)" 출처로 나온다
- [x] 같은 기사에 두 출처가 있으면 둘 다 나오고, 어느 쪽도 바뀌지 않는다
- [x] 기존 라벨 파일은 읽기만 하고 수정하지 않는다
- [x] 화면 카드에 출처 표시가 보인다

## Comments

- 해결(2026-12-18). 테스트 `tests/test_analyze_prior_labels.py` 8개(전체 397 통과). 대역은 03 과 같고(가짜 NAVER·엔진 LLM), 라벨 파일·기사 메타는 임시 데이터 폴더에 만든다.
- 모듈 `xcheck/web/prior_labels.py`, `analyze_company` 에는 `add_verdicts` 뒤 `add_prior_labels(result, paths)` 한 단계만 더했다(`try/finally` 라 기사 단계가 실패해도 partial 에 붙는다. 라벨 파일이 깨지면 `skipped` 에 남기고 계속).
- 라벨 → judgment 매핑. 라벨 파일(`Paths.labels` = `labels/live.run1.jsonl`, `LabeledArticle.to_json`)의 verdicts 는 엔진과 같은 `xcheck.verify.schema.Verdict` 모양이라 내용은 그대로 두고 근거마다 DART `url` 만 더한다. 엔진 judgment 와 다른 칸은 이렇게 채운다:
  - `source: "opus"`, `source_label: "이전 판정(Opus)"`, `status: "prior"`, `cached: False`, `engine_version: None`, `judged_at: None`(라벨에 판정 시각이 없음), `cost_usd: 0.0`(이번 분석 비용 아님), `as_of`(라벨 기준일), `event_id`(예전 사건 ID).
  - 라벨의 `article`(id·title·text·stock_code), `split`, `dropped` 는 judgment 에 싣지 않는다.
- 어느 카드에 붙나: 같은 회사(`article.stock_code`) + 라벨 기준일 ≤ 분석 기준일 + (사건 첫 공시 `event_id[2:]` 또는 근거 접수번호)가 카드 공시 중 하나. 맞는 카드가 없으면(분석 기간 밖 공시 등) 안 나온다. 같은 URL 이 파일에 여러 번이면 마지막 줄.
  - 오늘 검색된 기사와 URL 이 같으면 그 기사 `judgments` 끝에 덧붙인다(엔진 판정 먼저, 엔진 판정·캐시는 건드리지 않음).
  - 검색에 없던 기사(스토리 17)는 Opus 판정만 가진 기사로 카드 끝에 더한다(발행 시각 순). 제목·요약·발행 시각·링크는 `live/naver_news.sqlite` 의 `live_articles` (event_id, url) 메타가 있으면 쓰고, 없으면 라벨의 title/text, 기준일, url. 이 기사들은 `judge_articles` 에 들어가지 않으므로 LLM·`allow`(예산)·`articles` 개수·`cost_usd` 에 영향이 없다. NAVER·ANTHROPIC 키가 없어도 나온다.
- JSON: Analysis 에 `prior_labels: {articles: Opus 판정이 붙은 기사 수, only: 그중 Opus 만 있는 기사 수}` 를 더했다.
- 라벨 파일과 news_db 는 읽기만 한다(news_db 는 `mode=ro`). 테스트가 두 번 분석 뒤 파일 바이트·mtime 이 같은지 확인한다.
- 화면: 한 기사의 judgments 를 가로로 나란히(flex-wrap, 좁으면 아래로), Opus 출처 태그는 연보라 배경 + "기준일 YYYY-MM-DD", 머리 요약에 "이전 판정(Opus) 기사 N건". node 로 문법 검사만 했다(브라우저 확인 안 함).
- 08(챗봇 조회) 참고: 기업 하나의 이전 판정은 `prior_labels.load_labels(paths.labels, stock_code, as_of_iso)` → 라벨 줄 목록, 화면과 같은 모양은 `prior_labels.judgment(rec)`. 엔진 판정은 `VerdictCache(cache_path(data_dir)).get(url, engine.ENGINE_VERSION)`. 분석된 카드 전체가 필요하면 `analyze.filing_cards(...)` 뒤 `merge_prior_labels(cards, labels_path=, news_db=, stock_code=, as_of=)` 로 LLM 없이 같은 결과를 만들 수 있다(엔진 판정은 기사 목록이 NAVER 검색 결과라 캐시만으로는 카드에 못 붙음 — 08 에서 정할 것).
