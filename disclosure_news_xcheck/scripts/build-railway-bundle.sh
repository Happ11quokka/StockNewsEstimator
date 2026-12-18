#!/usr/bin/env bash
# Railway 배포 번들을 만든다: 코드 + 웹 화면 초기 데이터(약 7MB, 서버 볼륨이 비었을 때만 쓰임) + 판정 가이드.
# 데이터는 공개 레포에 넣지 않으므로 git 밖 폴더에 모은다. 그 폴더에서 `railway up` 으로 올린다.
#   bash scripts/build-railway-bundle.sh [출력 폴더, 기본 ~/.cache/xcheck-railway]
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="${1:-$HOME/.cache/xcheck-railway}"
DATA="${XCHECK_DATA_DIR:-$ROOT/data}"

mkdir -p "$OUT"
# 이전 번들의 코드·데이터만 지운다(.railway 링크 정보는 둔다)
rm -rf "$OUT/src" "$OUT/data" "$OUT/.scratch" "$OUT/pyproject.toml" "$OUT/uv.lock" "$OUT/Dockerfile"
mkdir -p "$OUT/data/live" "$OUT/data/labels" "$OUT/.scratch/xcheck-v1/notes"

cp "$ROOT/pyproject.toml" "$ROOT/uv.lock" "$OUT/"
cp "$ROOT/deploy/railway/Dockerfile" "$OUT/Dockerfile"
rsync -a --exclude '__pycache__' "$ROOT/src" "$OUT/"
# 자동 갱신의 Opus 판정이 쓰는 라벨 가이드(시스템 프롬프트)
cp "$ROOT/.scratch/xcheck-v1/notes/05-label-guide.md" "$OUT/.scratch/xcheck-v1/notes/"

cp "$DATA/live/dart_2026.sqlite" "$OUT/data/live/"
cp "$DATA/labels/live.run1.jsonl" "$OUT/data/labels/"
# NAVER 원 응답 캐시(130MB)는 빼고 화면에 쓰는 live_articles 표만 옮긴다
sqlite3 "$OUT/data/live/naver_news.sqlite" \
  "attach '$DATA/live/naver_news.sqlite' as src; create table live_articles as select * from src.live_articles;"

du -sh "$OUT" | awk '{print "번들:", $2, "(" $1 ")"}'
