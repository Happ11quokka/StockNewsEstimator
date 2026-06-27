"""baseline 분류 → isin 매핑 추출 (커밋용 company_segment_map.csv).

외부 baseline(news_with_sector.csv / news_with_style.csv, §4.2)의 기업명별
Sector/규모구분/스타일을 최빈값으로 단일화하고, 현재 후속 데이터의
(matched_isin, matched_company)에 정규화 회사명으로 조인해
isin → (sector, size, size3, style) 정적 매핑을 만든다.
"""
from pathlib import Path
import sys
import re
import pandas as pd
import openpyxl

BASE = Path(__file__).resolve().parents[1]
# 외부 baseline (레포 밖, §4.2)
EXT = Path("/Users/imdonghyeon/Desktop/hanyang univ./Quantlab/final_수정")
SECTOR_CSV = EXT / "news_with_sector.csv"   # 기업명, Sector, 규모구분(대형/중형/소형)
STYLE_CSV = EXT / "news_with_style.csv"     # 기업명, 스타일, 규모구분(대형/중소형)
SENT = BASE / "output" / "merged_sentiment.xlsx"
OUT = BASE / "output" / "company_segment_map.csv"


def normalize_text(t):
    if t is None or isinstance(t, float):
        return ""
    t = str(t).strip()
    t = re.sub(r"\(주\)|㈜", "", t)
    t = re.sub(r"\s+", "", t)
    return t


def size_to_2level(v):
    return "대형주" if str(v).strip() == "대형주" else "중소형"


def mode_label(s):
    s = s.dropna()
    return s.mode().iloc[0] if len(s) else None


def _name_to_labels(df, name_col, label_cols):
    df = df.copy()
    df["_k"] = df[name_col].map(normalize_text)
    df = df[df["_k"] != ""]
    out = {}
    for k, g in df.groupby("_k"):
        out[k] = {c: mode_label(g[c]) for c in label_cols}
    return out


def distinct_isin_name(path):
    wb = openpyxl.load_workbook(path, read_only=True)
    ws = wb.active
    hdr = [c.value for c in next(ws.iter_rows(min_row=1, max_row=1))]
    ii, ic = hdr.index("matched_isin"), hdr.index("matched_company")
    seen = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        v = row[ii]
        if v is None:
            continue
        s = str(v).strip()
        if not s or "," in s:
            continue
        code = s.zfill(6)
        if code not in seen:
            seen[code] = row[ic]
    wb.close()
    return seen  # isin -> name


def main():
    for p in (SECTOR_CSV, STYLE_CSV):
        if not p.exists():
            sys.exit(f"ERROR: 외부 baseline 파일 없음: {p}")
    sec = pd.read_csv(SECTOR_CSV)
    sty = pd.read_csv(STYLE_CSV)
    sec_map = _name_to_labels(sec, "기업명", ["Sector", "규모구분"])
    sty_map = _name_to_labels(sty, "기업명", ["스타일"])
    isin_name = distinct_isin_name(SENT)

    rows = []
    for code, name in isin_name.items():
        k = normalize_text(name)
        sm = sec_map.get(k, {})
        size3 = sm.get("규모구분")
        rows.append({
            "isin": code, "name": name,
            "sector": sm.get("Sector"),
            "size": size_to_2level(size3) if size3 is not None else None,
            "size3": size3,
            "style": sty_map.get(k, {}).get("스타일"),
        })
    out = pd.DataFrame(rows).sort_values("isin")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False, encoding="utf-8-sig")

    n = len(out)
    print(f"종목 {n}  sector매핑 {out['sector'].notna().sum()}  "
          f"size {out['size'].notna().sum()}  style {out['style'].notna().sum()}")
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
