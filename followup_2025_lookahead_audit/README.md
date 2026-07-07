# 후속 연구 (2025): 타임존 룩어헤드 편향 감사 및 수익률 정정

작년 baseline 연구(루트 `StockNewsEstimator`)의 후속으로, 2025년 뉴스 감성 KRX 롱숏 파이프라인
백테스트에서 관측된 **비정상적으로 높은 수익률(+640% ~ +2183%)의 원인을 규명·수정**한 작업입니다.

## 핵심 결과 (한 줄)

뉴스 발행시각 **타임존 버그(KST→UTC, −9시간)** 로 장중·장후 뉴스가 `PRE(장전)`로 대량 오분류되었고,
`PRE`는 *당일 시가→종가* 로 거래되므로 **아직 공개되지 않은 뉴스의 가격반응을 미리 먹는 룩어헤드 편향**이
발생했습니다. 수정 시 누적수익률이 **+640% → +12.8%** (작년 논문 GPT 롱숏 +11.91%와 정합)로 정상화됩니다.

| 변형 | 버그(룩어헤드) | KST 정정 |
|---|---|---|
| Raw (필터 없음) | +640% | **+12.78%** |
| 만장일치 | +2183% | **−26.74%** |
| 만장일치 + CAR/VOL | +1854% | **−13.04%** |

상세 분석: **[REPORT_수익률_원인분석.md](REPORT_수익률_원인분석.md)**

## 세그먼트 분석 (섹터·규모·스타일)

baseline 논문의 분류 체계를 정정(룩어헤드-세이프) 엔진 위에서 재계산했다.
**논문의 화려한 세그먼트 알파(화학 +106.74%, 성장주 +58.28%, 대형주 +26.13%)는 정정 후 대부분 사라지고**
(화학 −1.5% · 건설 −1.8% · 대형주 +7.6% · 성장주 +22.3%), 어떤 세그먼트도 통계적 유의성(p<0.1)을 보이지 않는다.

상세: **[REPORT_세그먼트_분석.md](REPORT_세그먼트_분석.md)** · 코드 `codes/segment_*.py`, 매핑 `output/company_segment_map.csv`

## 폴더 구조

```
followup_2025_lookahead_audit/
├── REPORT_수익률_원인분석.md      # 원인분석 보고서 (증거·수치·그림 포함)
├── codes/                         # 파이프라인 + 분석 스크립트
│   ├── news_context_dates.py      #  ← 타임존 버그 수정
│   ├── fill_missing_dates.py      #  ← 타임존 버그 수정
│   ├── recompute_kst.py           #  ← (신규) KST 정정 입력 생성
│   ├── 0~3_portfolio_*.py         #  백테스트 (수익률 엔진 동일)
│   ├── 2_signal_filter.py         #  CAR/VOL(선반영) 필터
│   └── visualize.py               #  ← (신규) 결과 시각화
└── output/
    ├── figures/                   # 결과 그래프 3종
    ├── final_return/              # 정정 결과 CSV (+ _buggy/: 수정 전 비교본)
    ├── download_krx.py            # KRX 가격데이터 다운로드 (pykrx)
    ├── DATA_README.md             # 데이터 출처/재현 안내
    └── merged_sentiment.xlsx      # 뉴스+감성 데이터 (Git LFS)
```

## 기본 정정 파이프라인 재현 방법

```bash
pip install -r requirements.txt
git lfs pull                          # merged_sentiment.xlsx 내려받기
python output/download_krx.py         # → output/krx_all_markets_2021_2025.csv (수십 분)
python codes/recompute_kst.py         # → output/merged_sentiment_kst.xlsx (KST 정정)
python codes/0_portfolio_raw.py       # 정정 Raw ≈ +12.78%
python codes/1_portfolio_no_filter.py
python codes/2_signal_filter.py
python codes/3_portfolio_with_filter.py
python codes/visualize.py             # → output/figures/*.png
```

검증 포인트: 재계산 후 `market_time` 분포가 **PRE≈8% / IN≈30% / AFTER≈48% / DAY-OFF≈14%**,
Raw 누적수익률 ≈ **+12.8%**.

## 최종 선반영 필터 코드 실행

`codes_latest_최종본/` 은 ISIN 6자리 정규화와 causal expanding rank 방식의
look-ahead 정정이 반영된 최종 백테스트 코드다.

### 1. 환경 준비

저장소 루트에서 다음을 실행한다.

```bash
cd followup_2025_lookahead_audit
python3 -m venv .venv
source .venv/bin/activate       # Windows: .venv\Scripts\activate
python -m pip install -r requirements.txt
```

### 2. 입력 데이터 준비

`codes_latest_최종본/1_filter.py`의 `NEWS_PATH`, `PRICE_PATH`를 실제 파일 경로로 바꾼다.

- `merged_sentiment_kst.csv`: `published_date`, `matched_isin`, `gpt_sentiment`, `market_time`
- `krx_all_markets_2021_2025.csv`: `date`, `isin`, `open`, `close`, `volume`, `market_cap`

결과 저장 경로도 `1_filter.py` 하단의 네 개 `to_csv()` 경로에서 실행 환경에 맞게
변경한다. 저장 디렉터리는 실행 전에 생성해야 한다.

### 3. 최종 필터 백테스트

```bash
python codes_latest_최종본/1_filter.py
```

산출물은 필터 전·후 포트폴리오와 신호 CSV 네 개다.

- `filter_raw_portfolio.csv`
- `filter_applied_portfolio.csv`
- `filter_raw_signals.csv`
- `filter_applied_signals.csv`

`1_filter_lookahead_orig.py`는 룩어헤드 비교용 원본이므로 최종 결과 산출에 사용하지 않는다.

### 4. 정정 상태 검증

```bash
pytest -q codes_latest_최종본/tests codes/tests
python -m compileall -q codes_latest_최종본
```

개별 스크립트 설명과 재현 주의사항은
[`codes_latest_최종본/README_안내.md`](codes_latest_최종본/README_안내.md)를 참고한다.

## ⚠️ 보안

`codes/sentiment.py`의 OpenAI API 키는 환경변수로 치환되어 있습니다:
```bash
export OPENAI_API_KEY="sk-..."
```
과거 하드코딩되어 있던 키는 **폐기/재발급(rotate)** 해야 합니다.

## 한계

정정된 +12.8%(Raw)도 **거래비용·슬리피지·시가총액/유동성 필터·상한가 체결불가를 반영하지 않은
총수익(gross)** 입니다. 과대수익의 *원인*은 룩어헤드 버그가 전부이지만, 발표/논문용으로는
현실성 요소 보강을 권장합니다(REPORT 6장).
