"""근거 검사: 보고서의 근거 ID 가 이번 실행에서 실제로 조회한 자료인지, 사실에 근거가 붙어 있는지, 문장의 수치가
붙인 근거(원자료에 적힌 값, 계산 도구의 결과)에 있는지 코드로 본다. "어긋나는 점"은 서로 다른 근거가 둘 이상이어야 한다.

모델이 직접 계산한 값은 어느 근거에도 없으므로 여기서 걸린다. 다만 그 값이 붙인 근거의 다른 수치와 우연히 같으면 못 거른다.
문장의 뜻(대상, 기간, 증가와 감소)이 근거와 맞는지는 보지 않는다. 통과한 문장도 내용이 맞다고 확인된 것은 아니다.
"""
from __future__ import annotations

import re

from .numbers import unsupported
from .types import CONFLICTS, INLINE_IDS, UNKNOWNS, CheckFailure, Evidence, Report, Sentence, cited_ids

UNKNOWN_PREFIX = "확인 못 함: "
NO_CONCLUSION = "근거를 갖춘 결론을 내지 못했습니다."


def failure_of(s: Sentence, known: dict[str, Evidence]) -> str | None:
    cited = set(s.evidence_ids) | {i for m in INLINE_IDS.finditer(s.text) for i in cited_ids(m[1])}
    if missing := sorted(cited - set(known)):
        return f"조회하지 않은 근거: {', '.join(missing)}"
    if s.kind == "사실" and not s.evidence_ids:
        return "근거 없는 사실"
    return _numbers(s, [known[i] for i in sorted(cited)])


def _numbers(s: Sentence, cited: list[Evidence]) -> str | None:
    sources = [(f"{e.title}\n{e.content}" if e.quotable else "", e.values) for e in cited]
    if numbers := unsupported(INLINE_IDS.sub("", s.text), sources):
        return f"붙인 근거와 계산 결과에 없는 수치: {', '.join(numbers)}"
    return None


def clean_unknown(s: Sentence, known: dict[str, Evidence]) -> Sentence:
    """처음부터 '확인 못 한 점' 에 쓴 문장. 글을 더 붙이거나 실패로 적지 않는다. 없는 근거 ID 를 빼고, 근거에 없는 수치가 있으면
    근거가 받쳐 주는 것처럼 보이지 않게 근거 ID 를 모두 뺀다. 근거가 남지 않은 '사실' 은 '해석' 으로 바꾼다."""
    cited = {*s.evidence_ids, *(i for m in INLINE_IDS.finditer(s.text) for i in cited_ids(m[1]))} & set(known)
    if _numbers(s, [known[i] for i in sorted(cited)]):
        known = {}

    def real(m: re.Match) -> str:
        left = [i for i in cited_ids(m[1]) if i in known]
        return f"{m[0][0]}{', '.join(left)}{m[0][-1]}" if left else ""

    ids = [i for i in s.evidence_ids if i in known]
    return Sentence(text=INLINE_IDS.sub(real, s.text).strip(), kind=s.kind if ids else "해석", evidence_ids=ids)


def check_report(report: Report, evidence: list[Evidence]) -> tuple[Report, list[CheckFailure]]:
    """실패한 문장을 '확인 못 한 점'으로 옮긴 보고서와 실패 목록. 한 줄 결론이 실패하면 고정 문구로 바꾼다.

    옮긴 문장은 근거가 있는 것처럼 보이지 않게 근거 ID 를 모두 뺀다. 처음부터 그 칸에 있던 문장은 clean_unknown 이 다룬다.
    """
    known = {e.id: e for e in evidence}
    failures: list[CheckFailure] = []
    moved: list[Sentence] = []

    def keep(head: str, rows: list[Sentence]) -> list[Sentence]:
        kept = []
        for s in rows:
            if head == UNKNOWNS:
                kept.append(clean_unknown(s, known))
                continue
            reason = failure_of(s, known)
            if not reason and head == CONFLICTS and len(set(s.evidence_ids)) < 2:
                reason = "어긋나는 양쪽의 근거가 붙어 있지 않음"
            if reason:
                failures.append(CheckFailure(head, s.text, reason))
                text = INLINE_IDS.sub("", s.text).strip()
                moved.append(Sentence(text=UNKNOWN_PREFIX + text, kind="해석", evidence_ids=[]))
            else:
                kept.append(s)
        return kept

    checked = {name: keep(head, rows) for name, (head, rows) in zip(Report.model_fields, report.sections())}
    conclusion = checked.pop("conclusion") or [Sentence(text=NO_CONCLUSION, kind="해석", evidence_ids=[])]
    checked["unknowns"] = checked["unknowns"] + moved
    return Report(conclusion=conclusion[0], **checked), failures
