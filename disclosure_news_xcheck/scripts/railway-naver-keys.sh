#!/bin/bash
# NAVER API HUB 새 키를 클립보드에서 받아 Railway 서버와 로컬 .env 에 넣는다. 키보드 입력이 필요 없다.
#
#   bash scripts/railway-naver-keys.sh
#
# 실행하면 클립보드가 바뀌기를 기다린다:
#   1) 콘솔에서 Client ID 의 복사 버튼을 누른다   → ID 로 받음
#   2) 이어서 Client Secret 의 복사 버튼을 누른다 → Secret 으로 받음
# 두 값으로 NAVER 를 한 번 호출해 확인하고(실패하면 아무것도 바꾸지 않음), Railway 변수 2개와 로컬 .env 를 바꾼 뒤
# 클립보드를 비운다. 키 값은 화면에 찍지 않는다(끝 4자리만).
set -u

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="$ROOT/.env"
BUNDLE="${XCHECK_RAILWAY_BUNDLE:-$HOME/.cache/xcheck-railway}"
SERVICE="a6061b86-b32b-4371-8067-907a7c2a0f24"
ENVIRONMENT="31161b05-e375-4af0-bd15-c4d84937254d"
WAIT_SECONDS=600

clip() { pbpaste 2>/dev/null | tr -d '[:space:]'; }
mask() { printf '****%s' "${1: -4}"; }

wait_change() { # $1=이전 값 → 바뀐 클립보드 값을 출력. 시간이 지나면 빈 값
  local prev="$1" now i
  for ((i = 0; i < WAIT_SECONDS; i++)); do
    now="$(clip)"
    if [ -n "$now" ] && [ "$now" != "$prev" ]; then printf '%s' "$now"; return 0; fi
    sleep 1
  done
  return 1
}

echo "[1/2] NAVER 콘솔에서 Client ID 의 복사 버튼을 누르세요. (최대 ${WAIT_SECONDS}초 기다림)"
ID="$(wait_change "$(clip)")" || { echo "시간 초과. 아무것도 바꾸지 않았습니다."; exit 1; }
echo "      받음: $(mask "$ID")"
echo "[2/2] 이제 Client Secret 의 복사 버튼을 누르세요."
SECRET="$(wait_change "$ID")" || { echo "시간 초과. 아무것도 바꾸지 않았습니다."; exit 1; }
echo "      받음: $(mask "$SECRET")"

case "$ID$SECRET" in *\"*|*\'*|*\\*) echo "따옴표나 역슬래시가 들어 있어 키가 아닌 것 같습니다. 중단."; exit 1;; esac

echo "NAVER 호출로 확인 중…"
code="$(printf 'url = "https://naverapihub.apigw.ntruss.com/search/v1/news?query=%%EC%%82%%BC%%EC%%84%%B1%%EC%%A0%%84%%EC%%9E%%90&display=1"\nheader = "X-NCP-APIGW-API-KEY-ID: %s"\nheader = "X-NCP-APIGW-API-KEY: %s"\n' \
  "$ID" "$SECRET" | curl -sS --max-time 15 -o /dev/null -w '%{http_code}' --config - 2>/dev/null)"
if [ "$code" != "200" ]; then
  echo "NAVER 가 HTTP $code 로 거부했습니다(순서가 바뀌었거나 구독·애플리케이션 설정 문제). 아무것도 바꾸지 않았습니다."
  exit 1
fi
echo "NAVER 확인: HTTP 200"

cd "$BUNDLE" || { echo "Railway 번들 폴더가 없습니다: $BUNDLE"; exit 1; }
printf '%s' "$ID" | railway variable set NAVER_HUB_CLIENT_ID --stdin -s "$SERVICE" -e "$ENVIRONMENT" --skip-deploys >/dev/null \
  && printf '%s' "$SECRET" | railway variable set NAVER_HUB_CLIENT_SECRET --stdin -s "$SERVICE" -e "$ENVIRONMENT" >/dev/null \
  || { echo "Railway 변수 설정 실패."; exit 1; }
echo "Railway 변수 2개 설정 → 서버가 다시 시작되고 약 30초 뒤 기사 갱신이 돕니다."

touch "$ENV_FILE" && chmod 600 "$ENV_FILE"
TMP="$(mktemp "$ROOT/.env.XXXXXX")"
grep -vE '^(NAVER_HUB_CLIENT_ID|NAVER_HUB_CLIENT_SECRET)=' "$ENV_FILE" > "$TMP"
{ echo "NAVER_HUB_CLIENT_ID=$ID"; echo "NAVER_HUB_CLIENT_SECRET=$SECRET"; } >> "$TMP"
chmod 600 "$TMP" && mv "$TMP" "$ENV_FILE"
echo "로컬 .env 도 바꿨습니다."

printf '' | pbcopy
echo "클립보드를 비웠습니다. 끝."
