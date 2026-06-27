# 설계: 후속 연구 세그먼트(섹터·규모·스타일) 분석

- 작성일: 2026-06-27
- 대상 디렉토리: `followup_2025_lookahead_audit/`
- 상태: 승인됨 (구현 계획 대기)

## 1. 배경

`followup_2025_lookahead_audit/`는 baseline 논문("Can ChatGPT Forecast Returns in the Korean Stock Market — News-Based Long-Short")의 2025 후속 연구다. 기여는 **KST→UTC 타임존 버그로 인한 룩어헤드 편향을 규명·정정**한 것으로, Raw 누적수익률이 +640% → **+12.78%**(≈ 논문 +11.91%)로 정상화되었다.

문제: 후속 연구는 **집계(aggregate) 수준 결과만** 산출한다(raw / no_filter / with_filter). baseline 논문에 있던 **섹터별·기업규모별·스타일별 분해가 없다.** 본 작업은 이 분해를 **정정된(룩어헤드-세이프) 엔진 위에서** 추가한다.

## 2. 목표

정정 엔진 기준으로 **섹터(업종)·규모·스타일** 3개 차원의 롱숏 성과를 재계산하고, **CSV + 그림 + 보고서 섹션 초안**을 산출한다.

연구적 프레이밍: *"집계 수준에서 입증한 룩어헤드 정정이, 세그먼트 수준에서도 논문의 알파(대형주·성장주·화학 등)를 살아남게 하는가?"*

## 3. 확정된 결정사항

1. **차원 = baseline 분류 체계 사용**: 섹터(`Sector`, 25개 업종 — 논문은 KOSPI+KOSDAQ 기준 26개이나 본 작업은 KOSPI 한정이라 25개, §8 참조), 규모(`규모구분`), 스타일(`스타일`). 세 차원 모두 진행.
2. **포트폴리오 구성(엔진) + 데이터 = 현재 후속 연구 것**: 정정된 `compute_strategy_returns` 일간 델타뉴트럴, 데이터는 `merged_sentiment.xlsx`(KST 정정) + `krx_all_markets_2021_2025.csv`.
3. **산출물 = CSV + 그림 + 보고서 섹션 초안.**
4. **구현 구조 = 전용 모듈**(접근 1): 기존 후속 스크립트는 건드리지 않고 신규 모듈로 분리. (기존 `0_portfolio_raw.py` 등은 파일명이 숫자로 시작해 일반 import 불가 → 전용 모듈 분리의 추가 근거.)

**핵심 불변식**: 분류 라벨만 baseline에서 가져오고, **수익률 숫자는 전부 정정 엔진으로 재계산**한다. baseline의 옛 `long_return`/`short_return`(룩어헤드 정정 이전 값)은 절대 재사용하지 않는다.

## 4. 데이터 소스 & 스키마

### 4.1 입력 — 현재 후속 (레포 내)
- `followup_2025_lookahead_audit/output/merged_sentiment.xlsx` — **디스크에 존재**(~137MB). 컬럼에 `matched_isin`, `matched_company`, `market_time`, `gpt_sentiment`, `published_date` 등 포함. `matched_isin`은 다중매칭 시 콤마결합 문자열일 수 있음(처리는 §7.1).
- `followup_2025_lookahead_audit/output/krx_all_markets_2021_2025.csv` — `date, isin, open, close, volume, market_cap`(+ name 등). `isin`은 6자리 단축코드. KOSPI 한정. **.gitignore 대상이며 현재 디스크에 없음 → 재생성 필요(§4.3).**
- 정정 입력 `merged_sentiment_kst.xlsx` — `recompute_kst.py` 산출물(.gitignore). 엔진 입력. **현재 디스크에 없음 → 재생성 필요(§4.3).**

> ⚠️ 재현성 주의: `download_krx.py`는 `get_market_ticker_list(END="20251231","KOSPI")`로 종목 유니버스를 구성해 **기간 중 상장폐지 종목이 누락(생존편향)** 될 수 있다. 따라서 재생성한 KRX CSV는 커밋된 `raw_daily.csv`(**+12.78%**)를 만든 스냅샷과 **미세하게 다를 수 있다.** 이는 §7.2 reconcile 해석에 반영한다.

### 4.2 입력 — baseline 분류 (레포 밖, 이 맥 로컬)
경로: `/Users/imdonghyeon/Desktop/hanyang univ./Quantlab/final_수정/`
- `news_with_sector.csv` (utf-8) — 조인키 `기업명`, 분류 `Sector`(25종), `규모구분`(대형주/중형주/소형주).
- `news_with_style.csv` (utf-8) — 조인키 `기업명`, 분류 `규모구분`(대형주/중소형), `스타일`(가치주/성장주/성장주+가치주).

> 이 두 파일은 외부 경로다. 추출한 매핑(아래)만 레포에 커밋하며, 원본 대용량 파일은 커밋하지 않는다.

### 4.3 입력 재생성 전제조건 (구현 전 1회)
세그먼트 엔진 실행 전에 누락된 생성물을 만들어야 한다.
0. **외부 baseline 파일 존재 단언**: `build_segment_map.py`는 시작 시 §4.2의 두 외부 파일(`news_with_sector.csv`, `news_with_style.csv`)이 존재하는지 확인하고, 없으면 **명확한 에러로 즉시 중단**(silent 빈 매핑 방지). 경로는 상수/인자로 분리.
1. `python output/download_krx.py` → `krx_all_markets_2021_2025.csv` (pykrx, 수십 분 소요). **생존편향 스냅샷 주의(위 ⚠️).**
2. `python codes/recompute_kst.py` → `merged_sentiment_kst.xlsx` (KST 정정 입력).
3. (선택, 정합 확인용) `python codes/0_portfolio_raw.py` → 재생성 데이터 기준 Raw 누적수익률이 +12.78% 부근인지 확인. 이 값이 §7.2 reconcile의 **로컬 기준선**이 된다(커밋된 +12.78%와 미세차 가능).

## 5. 컴포넌트 설계

### 5.1 `codes/build_segment_map.py` (매핑 1회 추출)
baseline 분류를 **isin 키 매핑**으로 변환해 커밋용 CSV 생성.

절차:
1. `news_with_sector.csv`에서 `기업명 → (Sector, 규모구분)`, `news_with_style.csv`에서 `기업명 → 스타일` 추출.
2. 회사명 정규화: `company_text.py:normalize_text` 규칙 재사용(㈜·`(주)`·공백 제거).
3. 기업별 라벨이 여러 개면 **최빈값(mode)** 으로 단일화 → **정적 매핑**.
4. 규모: **2단계(대형주 vs 중소형)** 를 1차 산출(논문 헤드라인 정합). `news_with_sector.csv`의 3단계(중형+소형→중소형)도 동일 규칙으로 2단계화. 3단계 라벨은 보조 컬럼으로 함께 보존.
5. 현재 데이터의 고유쌍 `(matched_isin, matched_company)`(merged_sentiment에서 추출)에 정규화 회사명으로 조인 → `matched_isin → (sector, size, size3, style)`.
6. 출력: `output/company_segment_map.csv` — 컬럼 `isin, name, sector, size, size3, style`. 각 컬럼은 **원시 단일 라벨**을 저장한다(`style`은 가치주/성장주/성장주+가치주 중 하나, `size`는 대형주/중소형). **커밋 대상.**
7. 콘솔/로그에 **커버리지** 출력: 매핑된 종목 수 / 전체 신호 종목 수, 매핑된 신호 행 비율.

> 스타일의 **오버랩 그룹핑**(성장주 = {성장주, 성장주+가치주}, 가치주 = {가치주, 성장주+가치주})은 맵 단계가 아니라 **드라이버의 멤버십 규칙**(§5.3)에서 실현한다. 맵은 원시 라벨만 보관한다.

### 5.2 `codes/segment_engine.py` (정정 엔진 + 세그먼트 메커니즘)
`0_portfolio_raw.py`(정정본)의 차원-무관 함수들을 옮겨 담음: `load_krx`, `build_price_tables`, `next_trade_day`, `get_price`, `calc_return`, `compute_strategy_returns`. 감성 로더는 KST 정정 입력을 읽도록 유지하며 **현행 매칭 거동을 그대로 보존**(§7.1).

세그먼트 메커니즘 — **세그먼트별 행 부분집합 필터**(disjoint·overlap 통일 처리):
- 세그먼트 라벨 부착: `compute_strategy_returns` 산출물(per-trade, `isin` 보유)에 `company_segment_map.csv`를 `isin`으로 left-join → `sector/size/size3/style` 원시 라벨 컬럼 추가. 미매핑은 NaN.
- `build_daily_portfolio(strat_ret, min_pos=2)` / `build_slot_summary(...)` — **groupby 축을 추가하지 않는다.** 기존 시그니처(ungrouped, 일간 델타뉴트럴 `long.mean()*0.5 - short.mean()*0.5`, `MIN_POSITIONS` 규칙) 그대로 유지하되, **호출 측이 미리 필터링한 행 부분집합**을 받는다.
- 한 세그먼트의 일별 시계열 = `build_daily_portfolio(strat_ret[membership_mask])`. 이 방식이면 섹터/규모(서로소)와 스타일(겹침)을 모두 동일하게 처리한다(겹치는 스타일은 마스크가 겹칠 뿐, 코드 경로 동일).
- `calc_performance(daily, label='')` — 현재는 출력만 하므로 **지표 dict를 반환**하도록 확장: `{누적수익률, 연율화수익률, 연율화변동성, Sharpe, Sortino, MDD, 승률, t_stat, p, n_days}`. 인쇄는 유지(옵션).

### 5.3 `codes/segment_analysis.py` (드라이버)

**차원 정의** = `(차원명, [(세그먼트명, 멤버십 규칙), ...])` 목록. 멤버십 규칙은 per-trade 행의 라벨 컬럼에 대한 집합 포함 조건이다.
- `sector` (서로소): 각 업종 s에 대해 세그먼트 `s` = `{행: row.sector == s}` (25개).
- `size` (서로소): `대형주` = `{size=='대형주'}`, `중소형` = `{size=='중소형'}`. (보조: `size3` 3단계도 동일 형식으로 선택 산출 가능.)
- `style` (**겹침**): `가치주` = `{style ∈ {가치주, 성장주+가치주}}`, `성장주` = `{style ∈ {성장주, 성장주+가치주}}`. 혼합형은 양쪽에 모두 포함.

처리:
1. 정정 입력 + KRX 로드 → per-trade 수익률 계산 → 세그먼트 라벨 join(§5.2).
2. 각 차원의 각 세그먼트에 대해: 멤버십 마스크로 행 필터 → `build_daily_portfolio` → 일별 시계열 + `calc_performance` 지표 dict.
3. 차원별 산출:
   - `<dim>_daily.csv` (세그먼트 × 거래일 누적/일별수익), `<dim>_summary.csv` (세그먼트별 지표 + **유효 거래일 수**).
   - `<dim>_cumulative.png` (세그먼트 누적곡선 오버레이) — 차원당 1장(04~06).
4. 전 차원 통합: 모든 세그먼트의 최종 누적수익률을 모은 **단일 바차트** `07_segment_final_returns.png` 1장.
5. 표본 빈약 세그먼트(유효 거래일 < 임계, 기본 20일) 플래그 → summary와 보고서에 ⚠️ 표시.

## 6. 산출물 레이아웃

```
followup_2025_lookahead_audit/
├── codes/build_segment_map.py        (신규)
├── codes/segment_engine.py           (신규)
├── codes/segment_analysis.py         (신규)
├── output/company_segment_map.csv    (신규, 커밋)
├── output/segment/
│   ├── sector_daily.csv / sector_summary.csv
│   ├── size_daily.csv   / size_summary.csv
│   └── style_daily.csv  / style_summary.csv
├── output/figures/
│   ├── 04_sector_cumulative.png
│   ├── 05_size_cumulative.png
│   ├── 06_style_cumulative.png
│   └── 07_segment_final_returns.png
└── REPORT_세그먼트_분석.md           (신규, 보고서 섹션 초안)
```
- `output/segment/`, `output/figures/04~07`는 산출물 — 그림은 커밋, daily CSV는 `.gitignore` 여부를 기존 관례(`final_return/*.csv`는 커밋됨)에 맞춰 커밋.
- README에는 세그먼트 결과 한 줄 요약 + `REPORT_세그먼트_분석.md` 링크만 추가.
- 기존 `REPORT_수익률_원인분석.md`는 수정하지 않는다.

## 7. 검증 계획

1. **엔진 유니버스 보존(explode 금지)**: 현행 `load_sentiment`는 `matched_isin`에 `astype(str).str.zfill(6)`만 적용 → 콤마 다중매칭 행은 KRX 조인에서 매칭 실패해 사실상 제외된다. 즉 **+12.78%를 만든 엔진 유니버스는 단일-isin 행**이다. 세그먼트 분석도 **이 거동을 그대로 보존**(explode 도입 금지)하여, 유지되는 각 행이 단일 종목→세그먼트로 모호함 없이 매핑되게 한다. (explode를 넣으면 reconcile 격차에 "다중매칭 포함"이라는 둘째 요인이 추가되므로 도입하지 않는다.)
2. **Reconcile (2종)**:
   - (a) **정확 일치**: 동일 재생성 데이터에서, **서로소 차원(sector 또는 size)** 의 세그먼트들을 합쳐 ungrouped 집계와 일치하는지 확인. 여기서 "합치다"는 **per-trade 행을 합집합(union)** 한 뒤 변경 없는 ungrouped `build_daily_portfolio`를 **한 번** 돌리는 것을 뜻한다 — 세그먼트별 **일별 수익률 시계열을 합산하는 것이 아니다**(MIN_POSITIONS=2가 세그먼트-일 단위로 적용되므로 시계열 합산은 일치하지 않음). 서로소·전수분할이므로 행 합집합 = "매핑된 종목만" 부분집합과 동일해 정확히 일치해야 한다. *스타일은 겹치므로 이 검증에 쓰지 않는다.*
   - (b) **커버리지 sanity**: 매핑된-부분집합 ungrouped 누적수익률을 §4.3-3의 **로컬 Raw 기준선(+12.78% 부근)** 과 비교. 격차 요인은 두 가지뿐 — (i) 미매핑 라벨 제외, (ii) KRX 스냅샷 차이(생존편향). 완전 일치는 기대하지 않으며, 두 요인을 보고서에 명시.
3. **라벨 스팟체크**: 예) 삼성전자→전기·전자/대형주, 현대차→운송장비·부품/대형주 등 수 건 수동 확인.
4. **결정성**: 재실행 시 동일 산출.

## 8. 한계 (보고서에 명시)

- **KOSPI 한정**: 현재 KRX 데이터가 KOSPI만 → 논문(KOSPI+KOSDAQ) 대비 일부 업종 표본이 얇음.
- **정적 라벨**: 규모/스타일을 baseline 최빈값으로 고정 → 시점 변동 미반영.
- **표본 제약**: 세그먼트별 `MIN_POSITIONS=2`로 소형 업종은 유효 거래일이 적을 수 있음.
- **총수익(gross)**: 거래비용·슬리피지·유동성·상한가 체결불가 미반영(후속 연구 기존 한계 승계).
- **분류 출처**: 분류만 baseline, 수익률은 정정 엔진 재계산본.

## 9. 범위 외 (YAGNI)

- 기존 4개 포트폴리오 스크립트 리팩터링/통합(이번 작업과 무관).
- KOSDAQ 확장(별도 작업).
- baseline 카테고리별 시장 벤치마크(±초과수익) 이식 — 이번엔 제외(추후 옵션).
- 룩어헤드 외 신규 필터/전략 변형.
- 시점가변(time-varying) 규모/스타일 재분류.
