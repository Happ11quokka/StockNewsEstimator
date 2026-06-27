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

1. **차원 = baseline 분류 체계 사용**: 섹터(`Sector`, 25개 업종), 규모(`규모구분`), 스타일(`스타일`). 세 차원 모두 진행.
2. **포트폴리오 구성(엔진) + 데이터 = 현재 후속 연구 것**: 정정된 `compute_strategy_returns` 일간 델타뉴트럴, 데이터는 `merged_sentiment.xlsx`(KST 정정) + `krx_all_markets_2021_2025.csv`.
3. **산출물 = CSV + 그림 + 보고서 섹션 초안.**
4. **구현 구조 = 전용 모듈**(접근 1): 기존 후속 스크립트는 건드리지 않고 신규 모듈로 분리. (기존 `0_portfolio_raw.py` 등은 파일명이 숫자로 시작해 일반 import 불가 → 전용 모듈 분리의 추가 근거.)

**핵심 불변식**: 분류 라벨만 baseline에서 가져오고, **수익률 숫자는 전부 정정 엔진으로 재계산**한다. baseline의 옛 `long_return`/`short_return`(룩어헤드 정정 이전 값)은 절대 재사용하지 않는다.

## 4. 데이터 소스 & 스키마

### 4.1 입력 — 현재 후속 (레포 내)
- `followup_2025_lookahead_audit/output/merged_sentiment.xlsx` — 컬럼에 `matched_isin`, `matched_company`, `market_time`, `gpt_sentiment`, `published_date` 등 포함. 한 행 = (뉴스 × 기업) 단위로 가정(검증 항목 7.1).
- `followup_2025_lookahead_audit/output/krx_all_markets_2021_2025.csv` — `date, isin, open, close, volume, market_cap`(+ name 등). `isin`은 6자리 단축코드. KOSPI 한정.
- 정정 입력 `merged_sentiment_kst.xlsx`는 `recompute_kst.py` 산출물(.gitignore). 엔진은 이를 입력으로 씀.

### 4.2 입력 — baseline 분류 (레포 밖, 이 맥 로컬)
경로: `/Users/imdonghyeon/Desktop/hanyang univ./Quantlab/final_수정/`
- `news_with_sector.csv` (utf-8) — 조인키 `기업명`, 분류 `Sector`(25종), `규모구분`(대형주/중형주/소형주).
- `news_with_style.csv` (utf-8) — 조인키 `기업명`, 분류 `규모구분`(대형주/중소형), `스타일`(가치주/성장주/성장주+가치주).

> 이 두 파일은 외부 경로다. 추출한 매핑(아래)만 레포에 커밋하며, 원본 대용량 파일은 커밋하지 않는다.

## 5. 컴포넌트 설계

### 5.1 `codes/build_segment_map.py` (매핑 1회 추출)
baseline 분류를 **isin 키 매핑**으로 변환해 커밋용 CSV 생성.

절차:
1. `news_with_sector.csv`에서 `기업명 → (Sector, 규모구분)`, `news_with_style.csv`에서 `기업명 → 스타일` 추출.
2. 회사명 정규화: `company_text.py:normalize_text` 규칙 재사용(㈜·`(주)`·공백 제거).
3. 기업별 라벨이 여러 개면 **최빈값(mode)** 으로 단일화 → **정적 매핑**.
4. 규모: **2단계(대형주 vs 중소형)** 를 1차 산출(논문 헤드라인 정합). `news_with_sector.csv`의 3단계(중형+소형→중소형)도 동일 규칙으로 2단계화. 3단계 라벨은 보조 컬럼으로 함께 보존.
5. 현재 데이터의 고유쌍 `(matched_isin, matched_company)`(merged_sentiment에서 추출)에 정규화 회사명으로 조인 → `matched_isin → (sector, size, size3, style)`.
6. 출력: `output/company_segment_map.csv` — 컬럼 `isin, name, sector, size, size3, style`. **커밋 대상.**
7. 콘솔/로그에 **커버리지** 출력: 매핑된 종목 수 / 전체 신호 종목 수, 매핑된 신호 행 비율.

스타일 규약(baseline 준수): 성장주 그룹 = {성장주, 성장주+가치주}, 가치주 그룹 = {가치주, 성장주+가치주}(혼합형은 양쪽 모두 포함, 중복 허용).

### 5.2 `codes/segment_engine.py` (정정 엔진 + 카테고리 축)
`0_portfolio_raw.py`(정정본)의 차원-무관 함수들을 옮겨 담음: `load_krx`, `build_price_tables`, `next_trade_day`, `get_price`, `calc_return`, `compute_strategy_returns`, `calc_performance`. 감성 로더는 KST 정정 입력을 읽도록 유지.

확장:
- `build_daily_portfolio(strat_ret, group_col=None, min_pos=2)` — `group_col`이 주어지면 `groupby([trade_date, group_col])`, 없으면 기존대로 `groupby(trade_date)`. 일간 델타뉴트럴 식(`long.mean()*0.5 - short.mean()*0.5`)과 `MIN_POSITIONS` 규칙은 **현행 그대로 유지**.
- `build_slot_summary(strat_ret, group_col=None, min_pos=2)` — 동일하게 카테고리 축 옵션 추가.
- 세그먼트 라벨 부착: `compute_strategy_returns` 산출물(per-trade, `isin` 보유)에 `company_segment_map.csv`를 `isin`으로 left-join → `sector/size/style` 컬럼 추가. 미매핑은 NaN.

### 5.3 `codes/segment_analysis.py` (드라이버)
1. 정정 입력 + KRX 로드 → per-trade 수익률 계산 → 세그먼트 라벨 join.
2. 3개 차원(sector, size, style)을 루프:
   - 차원별 `daily` 시계열 CSV + `summary`(세그먼트별 지표) CSV 저장.
   - 차원별 누적곡선 그림 + 세그먼트 최종수익률 바차트 저장.
3. 세그먼트별 지표: 누적수익률·연율화수익률·연율화변동성·Sharpe·Sortino·MDD·승률·t-stat·**유효 거래일 수**(`calc_performance` 재사용/확장).
4. 표본 빈약 세그먼트(유효 거래일 < 임계, 기본 20일) 플래그.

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

1. **단위 행 가정 검증**: merged_sentiment의 `matched_isin`이 행당 단일 6자리 코드인지 확인(콤마 다중매칭이면 explode 선행 필요 — 발견 시 매핑/로더에서 처리).
2. **Reconcile**: 세그먼트를 무시하고 "매핑된 종목만" 집계한 결과가, 동일 부분집합 직접 집계와 일치하는지 확인. 매핑된-부분집합 집계 누적수익률을 기존 **+12.78%(Raw)** 와 비교해 커버리지 sanity 보고(완전 일치는 미매핑 제외로 기대하지 않음).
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
