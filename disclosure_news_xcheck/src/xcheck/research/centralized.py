"""중앙형 조사: 메인이 세부 과제를 나누고, 세 전문 에이전트가 동시에 조사한다. 종합은 단일 방식과 같은 synthesize 다.

계획 → 병렬 조사 → 종합의 흐름은 Kim et al., "Towards a Science of Scaling Agent Systems"(arXiv 2512.08296)의 중앙형 구조
(코드 ybkim95/agent-scaling, MIT, 커밋 a7d3890)를 참고했다. 코드와 프롬프트는 가져오지 않고 새로 썼다. 원본은 역할까지
메인이 정하지만 여기서는 역할 셋이 고정이고 세부 과제만 메인이 정한다.

전문 에이전트끼리는 결과를 주고받지 않는다. 근거 저장소와 예산만 함께 쓴다.
"""
from __future__ import annotations

from concurrent.futures import FIRST_EXCEPTION, Future, ThreadPoolExecutor, wait
from typing import Mapping

from pydantic import BaseModel, ConfigDict, ValidationError

from .agent import COMMON_RULES, Run, investigate, text_of
from .types import ROLES, Findings, ProgressEvent, RoleTools, StageError

MAIN = "메인"  # 메인 에이전트의 이름(기록·진행 보고). 계획과 종합을 맡는다
PLAN_STAGE = "계획"
PLAN_MAX_TOKENS = 4000

SCOPES = {
    "news_regulation": "최근 뉴스, 그리고 거기에 나온 규제·정책의 변화",
    "filings_finance": "공시 원문과 재무제표로 본 실적과 재무 상태의 변화",
    "business_impact": "사업부문, 수주, 생산능력 같은 사업 자체에 미치는 영향",
}

PLAN_SYSTEM = """당신은 기업 조사를 이끄는 메인 에이전트입니다. 질문을 세 전문 담당의 세부 과제로 나눕니다.

규칙
""" + COMMON_RULES + """
- 세 담당은 동시에 조사하고 서로의 결과를 볼 수 없습니다. 다른 담당의 결과가 있어야 할 수 있는 과제는 주지 않습니다.
- 담당마다 자기 자료로 확인할 수 있는 것만 맡깁니다.
- 과제는 질문에 답하는 데 필요한 것부터, 무엇을 어느 기간에 대해 확인할지 두세 문장으로 씁니다. 담당끼리 겹치지 않게 합니다.
- 질문이 어떤 담당의 영역과 거리가 멀어도, 그 영역에서 답에 보탤 수 있는 것을 과제로 줍니다.
- 아직 조사하지 않았으므로 답이나 수치를 짐작해 적지 않습니다."""


class Plan(BaseModel):
    """역할마다 세부 과제 하나. 칸이 고정이라 역할을 빼거나 늘릴 수 없다."""
    model_config = ConfigDict(extra="forbid")
    news_regulation: str
    filings_finance: str
    business_impact: str


def check_roles(roles: Mapping[str, RoleTools], tools: list) -> None:
    """도구 묶음이 선언한 역할과 실제 도구가 맞는지. 어긋나면 두 방식의 도구가 달라지므로 시작하지 않는다."""
    if set(roles) != set(ROLES):
        raise ValueError(f"도구 묶음의 역할이 맞지 않습니다: {sorted(roles)}")
    built, declared = {t.name for t in tools}, {n for r in roles.values() for n in r.tools}
    if built != declared:
        raise ValueError(f"역할의 도구와 묶음의 도구가 다릅니다: {sorted(built ^ declared)}")


def investigate_team(run: Run, *, task: str, tools: list, roles: Mapping[str, RoleTools],
                     findings: list[Findings]) -> None:
    """과제를 나눠 세 역할을 동시에 조사시키고, 조사 메모를 역할 순서로 findings 에 더한다(실패로 끝나도 남긴다)."""
    assignments = plan(run, task=task, roles=roles)
    investigate_roles(run, task=task, assignments=assignments, tools=tools, roles=roles, findings=findings)


def plan(run: Run, *, task: str, roles: Mapping[str, RoleTools]) -> dict[str, str]:
    """역할 → 세부 과제. 호출 실패·거절·형식 오류는 StageError("계획")."""
    def report(status):
        run.report(ProgressEvent(MAIN, PLAN_STAGE, status))

    sections = "\n\n".join(f"## {key} ({name})\n맡는 영역: {SCOPES[key]}\n쓸 수 있는 자료\n{roles[key].guide}"
                           for key, name in ROLES.items())
    report("started")
    try:
        msg = run.call(MAIN, PLAN_STAGE, system=PLAN_SYSTEM, max_tokens=PLAN_MAX_TOKENS,
                       messages=[{"role": "user", "content": f"{task}\n\n<담당>\n{sections}\n</담당>"}],
                       output_config={"effort": "medium", "format": {
                           "type": "json_schema", "schema": Plan.model_json_schema()}})
        if msg.stop_reason == "max_tokens":
            raise StageError(PLAN_STAGE, "세부 과제가 출력 한도에서 잘렸습니다")
        try:
            out = Plan.model_validate_json(text_of(msg))
        except ValidationError as e:
            raise StageError(PLAN_STAGE, "세부 과제의 형식이 맞지 않습니다") from e
    except StageError:
        report("failed")
        raise
    report("finished")
    return out.model_dump()


def investigate_roles(run: Run, *, task: str, assignments: Mapping[str, str], tools: list,
                      roles: Mapping[str, RoleTools], findings: list[Findings], round: int = 1) -> None:
    """assignments 의 역할을 동시에 조사시킨다.

    하나라도 실패하면 예산을 닫아 나머지를 다음 호출 앞에서 멈추고, 모두 끝난 뒤에 예외를 던진다. 이미 보낸 LLM 호출은
    끊지 않고 기다려 비용을 정산한다. 그래서 돌아온 뒤에는 남은 스레드도 열린 예약도 없다.
    """
    by_name = {t.name: t for t in tools}

    def work(key: str) -> Findings:
        return investigate(run, agent=ROLES[key], task=_assignment(task, key, assignments[key]),
                           tools=[by_name[n] for n in roles[key].tools], guide=roles[key].guide, round=round)

    order = [key for key in ROLES if key in assignments]
    futures: list[Future] = []
    with ThreadPoolExecutor(max_workers=len(order), thread_name_prefix="research") as pool:
        try:
            futures += [pool.submit(work, key) for key in order]
            done, _ = wait(futures, return_when=FIRST_EXCEPTION)
            first = [e for f in futures if f in done and (e := f.exception())]
            if first:
                run.budget.close()
        except BaseException:  # 기다리던 중의 Ctrl-C 등
            run.budget.close()
            raise
    findings += [f.result() for f in futures if f.exception() is None]
    if first:  # 조사 실패보다 코드 오류를 먼저 알린다
        errors = first + [e for f in futures if (e := f.exception()) and e not in first]
        raise next((e for e in errors if not isinstance(e, StageError)), errors[0])


def _assignment(task: str, key: str, objective: str) -> str:
    return (f"{task}\n\n당신은 세 담당 가운데 '{ROLES[key]}' 담당입니다.\n맡은 영역: {SCOPES[key]}\n"
            "다른 영역은 다른 담당이 동시에 조사하고 있고 그 결과는 볼 수 없습니다. 맡은 영역의 자료를 직접 찾아 조사 메모를 쓰세요.\n\n"
            f"<세부 과제>\n{objective.strip() or '맡은 영역에서 질문에 답할 자료를 찾습니다.'}\n</세부 과제>")
