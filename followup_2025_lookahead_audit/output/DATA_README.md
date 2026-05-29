# 데이터 안내

후속 연구 백테스트 재현에 필요한 데이터입니다.

## 1) 뉴스 + 감성 — `merged_sentiment.xlsx` (Git LFS)

- 출처: BigKinds 경제뉴스(2021~2025) → 본문·기업 문맥 추출 → GPT(`gpt-4.1-nano`) 감성점수(−1/0/+1).
- 본 파일은 **Git LFS**로 관리됩니다. 레포 클론 후 다음으로 내려받으세요:
  ```bash
  git lfs pull
  ```
- 핵심: `published_datetime_raw` 컬럼에 **원본 KST(+09:00) 발행시각이 그대로 보존**되어 있어,
  `codes/recompute_kst.py`가 이로부터 `market_time`(장전/장중/장후/휴장)을 정확히 재계산합니다.
- 원본 뉴스 본문·크롤링 중간산출물(news_raw 등)은 용량·라이선스 문제로 미포함입니다.
  재수집은 `codes/news_context*.py`, `company_*.py`, `merge_sentiment.py`, `sentiment.py` 참고
  (BigKinds 접근 및 OpenAI 키 필요).

## 2) KRX 가격 — `download_krx.py` 로 생성

```bash
python output/download_krx.py        # → output/krx_all_markets_2021_2025.csv
```
- pykrx로 KOSPI 일별 OHLCV + 시가총액 수집 (수백 종목 × 5년, 수십 분 소요).
- 파이프라인이 쓰는 컬럼: `date, isin, open, close, volume, market_cap`.
- 주의: `get_market_ticker_list`가 기준일 상장 종목만 반환 → 기간 중 상장폐지 종목은 누락될 수 있음.

## 3) 생성물 (커밋 제외, `.gitignore` 처리)

- `merged_sentiment_kst.xlsx` — `recompute_kst.py` 산출 (KST 정정본)
- `krx_all_markets_2021_2025.csv` — `download_krx.py` 산출
