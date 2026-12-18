"""질문 챗봇: 실시간(2026) 공시·기사 데이터를 도구로 조회해 답한다 (Messages API + SDK tool runner).

로컬 SQLite 를 읽는 도구라 루프는 이 서버에서 돈다. 답에는 근거 접수번호를 붙이게 한다.
"""
from __future__ import annotations

import json
import os
import time

import anthropic
from anthropic import beta_tool

from xcheck import llm as llm_log
from xcheck.web.live_data import LiveData

MODEL = os.environ.get("XCHECK_MODEL_CHAT", "claude-opus-5-5")
MAX_ITERATIONS = 8

SYSTEM = """당신은 한국 상장사의 '단일판매·공급계약' 공시와 그 공시를 다룬 뉴스 기사를 교차검증한 데이터에 답하는 리서치 도우미입니다.

데이터 범위: 2026-01-02 ~ 2026-11-12 사이 DART 공급계약 공시(체결·정정·해지)와, 그 공시 전후 NAVER 뉴스 검색으로 모은 기사(제목+요약)입니다. 기사마다 주장(계약금액·상대방·기간 등)을 공시와 대조한 판정(일치 / 정정 후 일치 / 불일치 / 판단불가)이 붙어 있습니다.

규칙
- 사실은 반드시 도구로 조회한 데이터에서만 말합니다. 데이터에 없으면 없다고 말합니다. 주가 전망이나 투자 조언은 하지 않습니다.
- 공시를 근거로 말할 때는 접수번호를 [20260102800222] 형식으로 붙입니다.
- 금액은 억·조 단위로 읽기 쉽게 씁니다(예: 7,211억 원).
- 한국어로, 짧고 구조적으로 답합니다. 표가 도움이 되면 마크다운 표를 씁니다."""


def make_tools(data: LiveData) -> list:
    """데이터를 닫아 넣은 도구 함수들. 반환값은 JSON 문자열."""

    def dump(x) -> str:
        return json.dumps(x, ensure_ascii=False, default=str)

    @beta_tool
    def list_companies() -> str:
        """데이터에 있는 기업 목록과 기업별 공시 수·기사 수·판정 분포를 돌려줍니다."""
        return dump(data.company_summary())

    @beta_tool
    def search_disclosures(company: str = "", status: str = "", date_from: str = "", date_to: str = "",
                           limit: int = 20) -> str:
        """2026년 공급계약 공시를 찾습니다. 최신순.

        Args:
            company: 기업명 일부(예: 삼성중공업). 비우면 전체.
            status: 체결 / 정정 / 해지 중 하나. 비우면 전체.
            date_from: 시작일 YYYY-MM-DD (포함).
            date_to: 종료일 YYYY-MM-DD (포함).
            limit: 최대 건수(기본 20, 최대 50).
        """
        rows = data.disclosures(company=company, status=status, date_from=date_from, date_to=date_to)
        keep = ("rcept_no", "date", "status", "company", "contract_name", "counterparty", "amount_krw",
                "sales_ratio", "start_date", "end_date", "orig_rcept_no", "n_articles")
        return dump({"total": len(rows), "rows": [{k: r[k] for k in keep} for r in rows[:min(limit, 50)]]})

    @beta_tool
    def search_news(company: str = "", keyword: str = "", label: str = "", limit: int = 10) -> str:
        """공시 관련 기사를 찾고 기사별 교차검증 판정을 돌려줍니다. 최신순.

        Args:
            company: 기업명 일부. 비우면 전체.
            keyword: 제목·요약에 들어간 단어.
            label: 일치 / 정정 후 일치 / 불일치 / 판단불가 중 하나로 거르기.
            limit: 최대 건수(기본 10, 최대 30).
        """
        rows = data.news(company=company, label=label, q=keyword)
        return dump({"total": len(rows), "rows": [
            {"id": a["id"], "published_at": a["published_at"], "company": a["company"], "title": a["title"],
             "label": a["label"], "label_counts": a["label_counts"], "rcept_nos": a["rcept_nos"]}
            for a in rows[:min(limit, 30)]]})

    @beta_tool
    def get_article(article_id: str) -> str:
        """기사 하나의 요약과 주장별 판정·사유·근거 공시를 돌려줍니다.

        Args:
            article_id: search_news 가 돌려준 기사 id (예: a-46c307f24ee0).
        """
        a = data.article(article_id)
        return dump(a) if a else dump({"error": f"기사 없음: {article_id}"})

    @beta_tool
    def live_stats() -> str:
        """데이터 전체 요약: 기사·사건·기업 수, 판정 분포, 공시 수, 월별 공시 수, 계약금액 상위 기업."""
        return dump({"news": data.news_stats(), "disclosures": data.disclosure_stats()})

    return [list_companies, search_disclosures, search_news, get_article, live_stats]


def answer(data: LiveData, messages: list[dict], *, client: anthropic.Anthropic | None = None) -> dict:
    """대화 기록(messages: role/content 텍스트)을 받아 마지막 질문에 답한다."""
    client = client or anthropic.Anthropic()
    t0 = time.monotonic()
    runner = client.beta.messages.tool_runner(
        model=MODEL, max_tokens=16000, system=SYSTEM, tools=make_tools(data),
        messages=[{"role": m["role"], "content": m["content"]} for m in messages],
        output_config={"effort": "low"}, max_iterations=MAX_ITERATIONS,
        betas=[llm_log.FALLBACK_BETA], fallbacks="default",
    )
    calls, usage = [], {k: 0 for k in llm_log.USAGE_KEYS}
    final = None
    for msg in runner:
        final = msg
        for k, v in llm_log.usage_of(msg).items():
            usage[k] += v
        calls += [b.name for b in msg.content if b.type == "tool_use"]
    if final is None:
        return {"text": "응답이 없습니다.", "tools": [], "usage": usage}
    if final.stop_reason == "refusal":
        text = "이 질문에는 답할 수 없습니다."
    else:
        text = "\n".join(b.text for b in final.content if b.type == "text").strip() or "(답 없음)"
    cost = llm_log.cost_usd(final.model, usage)
    _log(usage, final.model, cost, round(time.monotonic() - t0, 2), calls)
    return {"text": text, "tools": calls, "usage": usage, "cost_usd": cost, "model": final.model}


def _log(usage: dict, model: str, cost: float, latency: float, tools: list[str]) -> None:
    path = llm_log.LLM.from_env().log_path
    path.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "purpose": "web_chat", "model": model, "usage": usage,
           "cost_usd": cost, "latency_s": latency, "tools": tools}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
