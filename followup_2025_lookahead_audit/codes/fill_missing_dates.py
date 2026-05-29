import re
import subprocess
from datetime import datetime
from zoneinfo import ZoneInfo
from pathlib import Path

import pandas as pd

# ============================================
# 🔧 여기만 바꿔서 사용하세요
# ============================================
INPUT_FILE = "/Users/tigon2/Downloads/비즈랩/pre2/pre2_2510_by_company.xlsx"
OUTPUT_FILE ="/Users/tigon2/Downloads/비즈랩/pre/2510.xlsx"
# None이면 자동 생성됨 (같은 폴더 + _filled)

# ============================================

KST = ZoneInfo("Asia/Seoul")

COLUMN_CANDIDATES = {
    "url": ["URL", "url", "link", "기사링크", "기사URL", "뉴스URL"],
    "date_source": ["일자", "date", "작성일", "수집일", "기사일자"],
    "published_datetime_raw": [
        "published_datetime_raw",
        "published_raw",
        "date_published_raw",
    ],
    "published_datetime": [
        "published_datetime",
        "published_at",
        "article_datetime",
        "datetime",
    ],
    "published_date": ["published_date", "article_date"],
    "published_time": ["published_time", "article_time"],
}

DATE_PATTERNS = [
    r'"datePublished"\s*:\s*"([^"]+)"',
    r'"dateModified"\s*:\s*"([^"]+)"',
    r'property="article:published_time"\s+content="([^"]+)"',
    r'property="og:published_time"\s+content="([^"]+)"',
    r'property="article:modified_time"\s+content="([^"]+)"',
    r'property="og:updated_time"\s+content="([^"]+)"',
    r'name="pubdate"\s+content="([^"]+)"',
    r'<time[^>]*datetime="([^"]+)"',
]

FALLBACK_ISO_REGEX = re.compile(
    r'(\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+\-]\d{2}:?\d{2})?)'
)


def find_column(df, candidates):
    cols_map = {str(c).strip().lower(): c for c in df.columns}

    for cand in candidates:
        if cand.lower() in cols_map:
            return cols_map[cand.lower()]

    for actual_lower, actual in cols_map.items():
        for cand in candidates:
            if cand.lower() in actual_lower:
                return actual
    return None


def curl_fetch(url):
    try:
        result = subprocess.run(
            ["curl", "-sL", "--max-time", "10", "-A", "Mozilla/5.0", url],
            capture_output=True,
            text=True,
        )
        return result.stdout
    except:
        return ""


def extract_datetime(html):
    if not html:
        return None

    for pattern in DATE_PATTERNS:
        m = re.search(pattern, html, re.IGNORECASE)
        if m:
            return m.group(1)

    m = FALLBACK_ISO_REGEX.search(html)
    if m:
        return m.group(1)

    return None


def fetch_date(url):
    html = curl_fetch(url)
    return extract_datetime(html)


def parse_date(raw):
    if not raw:
        return None

    raw = raw.replace("Z", "+00:00")

    try:
        dt = datetime.fromisoformat(raw)
    except:
        return None

    # 원본 발행시각은 한국시간(KST). tz 정보가 없으면 KST로 간주하고, 있으면 KST로 변환한다.
    # (이전 버그: UTC로 변환해 -9시간 밀려 장중/장후 뉴스가 PRE로 오분류 → 룩어헤드 편향)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)

    dt = dt.astimezone(KST)

    return {
        "published_datetime_raw": raw,
        "published_datetime": dt.strftime("%Y-%m-%d %H:%M:%S"),
        "published_date": dt.strftime("%Y-%m-%d"),
        "published_time": dt.strftime("%H:%M:%S"),
    }


def main():
    input_path = Path(INPUT_FILE)

    # 출력 파일 자동 생성
    if OUTPUT_FILE:
        output_path = Path(OUTPUT_FILE)
    else:
        output_path = input_path.with_name(
            f"{input_path.stem}_filled{input_path.suffix}"
        )

    df = pd.read_excel(input_path, engine="openpyxl")

    url_col = find_column(df, COLUMN_CANDIDATES["url"])
    dt_col = find_column(df, COLUMN_CANDIDATES["published_datetime"])

    if url_col is None:
        print("❌ URL 컬럼 못 찾음")
        return

    if dt_col is None:
        df["published_datetime"] = pd.NA
        dt_col = "published_datetime"

    missing = df[dt_col].isnull()

    print(f"누락: {missing.sum()}개")

    cache = {}

    for idx in df[missing].index:
        url = df.at[idx, url_col]

        if url not in cache:
            print(f"크롤링: {url}")
            raw = fetch_date(url)
            cache[url] = parse_date(raw) if raw else None

        data = cache[url]

        if data:
            for k, v in data.items():
                df.at[idx, k] = v
        else:
            df.at[idx, "published_datetime_raw"] = "404"

    df.to_excel(output_path, index=False)
    print(f"저장 완료: {output_path}")


if __name__ == "__main__":
    main()