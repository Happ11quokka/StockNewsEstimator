# 10: 챗봇에서 수동 갱신

**What to build:** 자동 갱신은 하루 두 번(07:30·18:30 KST) 고정이다. 사용자가 챗봇에 "새 공시 갱신해줘"라고 하면 그 자리에서 갱신(DART 공급계약 공시 + 상장사 목록, LLM 없음)을 시작하고, 진행 상황을 물으면 알려 준다. 화면 위 상태 줄은 갱신이 끝날 때까지 따라 바뀐다.

**Blocked by:** 07, 09

**Status:** resolved

- [x] 챗봇 도구 `start_refresh`, `refresh_status` — 갱신 훅이 있을 때만 생긴다. 분석·판정을 시작하는 도구는 여전히 없다
- [x] 이미 돌고 있으면 시작하지 않고 이유를 돌려준다
- [x] 챗봇으로 시작한 갱신 사이 최소 10분(쿨다운) — DART 호출 보호
- [x] 갱신기가 꺼져 있으면 '쓸 수 없음'을 돌려준다
- [x] 화면: 챗 답에서 start_refresh 를 불렀으면 상태 줄을 5초 간격으로 따라 고치고, 끝나면 공시 기간까지 다시 읽는다. 추천 질문에 "지금 새 공시 갱신해줘"

## Comments

- 2026-12-18: 사용자 요청("갱신이 고정인데, 챗봇에서 요청하면 수동 갱신도 가능하게"). 갱신은 LLM 비용이 없어 하루 비용 장부와 무관하다. 갱신은 기사 판정을 바꾸지 않으므로, 새 공시까지 판정하려면 검색창에서 다시 분석하라고 챗봇이 안내한다(시스템 프롬프트).
- 구현: `chat.RefreshHook(start, status)`, `chat.make_tools(..., refresh=)`, `chat.answer(..., refresh=)`; `app.chat_refresh_hook()` 이 `refresher.run_in_background()` 를 쿨다운(`CHAT_REFRESH_COOLDOWN` 10분)·잠금 아래에서 부른다. 테스트 `tests/test_chat_refresh.py`.
