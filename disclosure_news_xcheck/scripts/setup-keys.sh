#!/bin/bash
# API 키를 프로젝트 루트 .env 에 저장하고, 각 키가 실제로 동작하는지 한 번씩 호출해 확인한다.
# - 입력은 화면에 표시되지 않는다(read -s).
# - 그냥 Enter 를 누르면 기존 값을 유지한다.
# - 키는 명령줄 인자로 넘기지 않는다(curl --config - 로 stdin 전달).
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"
touch "$ENV_FILE"
chmod 600 "$ENV_FILE"

get_existing() { grep -E "^$1=" "$ENV_FILE" | tail -1 | cut -d= -f2-; }
mask() { local v="$1"; if [ -z "$v" ]; then echo "(없음)"; else echo "****${v: -4}"; fi; }

ask() { # $1=변수명 $2=설명
  local name="$1" desc="$2" cur new
  cur="$(get_existing "$name")"
  printf '\n%s\n  %s  현재: %s\n  새 값 입력 (Enter=유지): ' "$desc" "$name" "$(mask "$cur")"
  IFS= read -rs new; echo
  new="$(printf '%s' "$new" | tr -d '[:space:]')"
  case "$new" in *\"*|*\'*|*\\*) echo "  ✗ 따옴표나 역슬래시는 쓸 수 없어요. 기존 값 유지."; new="";; esac
  if [ -n "$new" ]; then eval "$name=\$new"; else eval "$name=\$cur"; fi
}

echo "=== API 키 저장 → $ENV_FILE ==="
ask ANTHROPIC_API_KEY       "[1/4] Anthropic API 키 (console.anthropic.com → API Keys)"
ask DART_API_KEY            "[2/4] OpenDART 인증키 40자 (opendart.fss.or.kr → 인증키 신청/관리)"
ask NAVER_HUB_CLIENT_ID     "[3/4] NAVER API HUB Client ID (ncloud 콘솔 → NAVER API HUB → Application → 인증 정보)"
ask NAVER_HUB_CLIENT_SECRET "[4/4] NAVER API HUB Client Secret"

# 다른 줄(직접 추가한 설정)은 보존하고 위 4개만 교체
TMP="$(mktemp "$ROOT/.env.XXXXXX")"
grep -vE '^(ANTHROPIC_API_KEY|DART_API_KEY|NAVER_HUB_CLIENT_ID|NAVER_HUB_CLIENT_SECRET)=' "$ENV_FILE" > "$TMP"
{
  echo "ANTHROPIC_API_KEY=$ANTHROPIC_API_KEY"
  echo "DART_API_KEY=$DART_API_KEY"
  echo "NAVER_HUB_CLIENT_ID=$NAVER_HUB_CLIENT_ID"
  echo "NAVER_HUB_CLIENT_SECRET=$NAVER_HUB_CLIENT_SECRET"
} >> "$TMP"
chmod 600 "$TMP" && mv "$TMP" "$ENV_FILE"
echo; echo "저장 완료 (권한 600)."

echo; echo "=== 연결 확인 ==="
check() { # $1=이름, stdin=curl config ; HTTP 코드와 본문 앞부분 출력
  local out code body
  out="$(curl -sS --max-time 15 -w $'\n%{http_code}' --config - 2>&1)"
  code="$(printf '%s' "$out" | tail -1)"; body="$(printf '%s' "$out" | sed '$d' | head -c 160)"
  printf '  %-12s HTTP %s  %s\n' "$1" "$code" "$body"
}

if [ -n "$ANTHROPIC_API_KEY" ]; then
  printf 'url = "https://api.anthropic.com/v1/models?limit=1"\nheader = "x-api-key: %s"\nheader = "anthropic-version: 2023-06-01"\n' \
    "$ANTHROPIC_API_KEY" | check Anthropic
else echo "  Anthropic    (키 없음, 건너뜀)"; fi

if [ -n "$DART_API_KEY" ]; then
  # 삼성전자 기업개황: status "000" 이면 정상
  printf 'url = "https://opendart.fss.or.kr/api/company.json?crtfc_key=%s&corp_code=00126380"\n' \
    "$DART_API_KEY" | check OpenDART
else echo "  OpenDART     (키 없음, 건너뜀)"; fi

if [ -n "$NAVER_HUB_CLIENT_ID" ] && [ -n "$NAVER_HUB_CLIENT_SECRET" ]; then
  printf 'url = "https://naverapihub.apigw.ntruss.com/search/v1/news?query=%%EC%%82%%BC%%EC%%84%%B1%%EC%%A0%%84%%EC%%9E%%90&display=1"\nheader = "X-NCP-APIGW-API-KEY-ID: %s"\nheader = "X-NCP-APIGW-API-KEY: %s"\n' \
    "$NAVER_HUB_CLIENT_ID" "$NAVER_HUB_CLIENT_SECRET" | check NAVER_HUB
else echo "  NAVER_HUB    (키 없음, 건너뜀)"; fi

echo
echo "판독: Anthropic 200 / OpenDART 200 + \"status\":\"000\" / NAVER_HUB 200 이면 정상."
echo "이 창은 닫아도 됩니다."
