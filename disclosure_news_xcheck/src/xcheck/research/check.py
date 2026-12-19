"""근거 검사: 보고서의 근거 ID 가 이번 실행에서 실제로 조회한 자료인지, 사실에 근거가 붙어 있는지, 문장의 수치가
붙인 근거(원자료에 적힌 값, 계산 도구의 결과)에 있는지 코드로 본다. "어긋나는 점"은 서로 다른 근거가 둘 이상이어야 한다.

모델이 직접 계산한 값은 어느 근거에도 없으므로 여기서 걸린다. 다만 그 값이 붙인 근거의 다른 수치와 우연히 같으면 못 거른다.
문장의 뜻(대상, 기간, 증가와 감소)이 근거와 맞는지는 보지 않는다. 통과한 문장도 내용이 맞다고 확인된 것은 아니다.
"""
from __future__ import annotations

import re

from .numbers import unsupported
from .types import CheckFailure, Evidence, Report, Sentence

UNKNOWN_PREFIX = "확인 못 함: "
CONFLICTS = "어긋나는 점"
UNKNOWNS = "확인 못 한 점"
NO_CONCLUSION = "근거를 갖춘 결론을 내지 못했습니다."
# 확인하지 못했다는 말이 문장에 들어 있는지. '확인 못 한 점' 의 문장이 수치를 사실처럼 말하는 것과 가른다
_DOUBT = re.compile(r"확인\s?(?:못|불가|필요|되지|하지|할 수|이 안|이 필요)|미확인|불분명|불확실|불명|알 수 없|알지 못|찾지 못|못 찾|모른다|"
                    r"나오지 않|나와 있지 않|공개되지|공개하지|밝히지|밝혀지지|여부")
_INLINE = re.compile(r"[\[(]\s*(E\d+(?:\s*[,·]\s*E\d+)*)\s*[\])]")  # 본문에 쓴 [E1], (E1, E2)


def _failure(s: Sentence, known: dict[str, Evidence]) -> str | None:
    cited = set(s.evidence_ids) | {i for m in _INLINE.finditer(s.text) for i in re.findall(r"E\d+", m.group(1))}
    if missing := sorted(cited - set(known)):
        return f"조회하지 않은 근거: {', '.join(missing)}"
    if s.kind == "사실" and not s.evidence_ids:
        return "근거 없는 사실"
    return _numbers(s, [known[i] for i in sorted(cited)])


def _numbers(s: Sentence, cited: list[Evidence]) -> str | None:
    sources = [(f"{e.title}\n{e.content}" if e.quotable else "", e.values) for e in cited]
    if numbers := unsupported(_INLINE.sub("", s.text), sources):
        return f"붙인 근거와 계산 결과에 없는 수치: {', '.join(numbers)}"
    return None


def _unknown(s: Sentence, known: dict[str, Evidence]) -> tuple[Sentence, str | None]:
    """처음부터 '확인 못 한 점' 에 쓴 문장. 없는 근거 ID 만 빼고 그대로 둔다: 확인하지 못했다는 말에 또 표시를 붙이거나 실패로 적지
    않는다. 근거를 갖추지 못한 '사실' 은 '해석' 으로 바꾼다. 다만 근거에 없는 수치를 확인 못 했다는 말도 없이 적었으면
    다른 칸에서 옮긴 문장처럼 다룬다."""
    def real(m: re.Match) -> str:
        left = [i for i in re.findall(r"E\d+", m[1]) if i in known]
        return f"{m[0][0]}{', '.join(left)}{m[0][-1]}" if left else ""

    out = Sentence(text=_INLINE.sub(real, s.text).strip(), kind=s.kind, evidence_ids=[i for i in s.evidence_ids if i in known])
    cited = {*out.evidence_ids, *(i for m in _INLINE.finditer(out.text) for i in re.findall(r"E\d+", m[1]))}
    reason = _numbers(out, [known[i] for i in sorted(cited)])
    if reason and not _DOUBT.search(out.text):
        return Sentence(text=UNKNOWN_PREFIX + _INLINE.sub("", out.text).strip(), kind="해석", evidence_ids=[]), reason
    return out.model_copy(update={"kind": "해석"}) if reason or not out.evidence_ids else out, None


def check_report(report: Report, evidence: list[Evidence]) -> tuple[Report, list[CheckFailure]]:
    """실패한 문장을 '확인 못 한 점'으로 옮긴 보고서와 실패 목록. 한 줄 결론이 실패하면 고정 문구로 바꾼다.

    옮긴 문장은 근거가 있는 것처럼 보이지 않게 근거 ID 를 모두 뺀다. 처음부터 그 칸에 있던 문장은 _unknown 이 다룬다.
    """
    known = {e.id: e for e in evidence}
    failures: list[CheckFailure] = []
    moved: list[Sentence] = []

    def keep(head: str, rows: list[Sentence]) -> list[Sentence]:
        kept = []
        for s in rows:
            if head == UNKNOWNS:
                fixed, reason = _unknown(s, known)
                kept.append(fixed)
                if reason:
                    failures.append(CheckFailure(head, s.text, reason))
                continue
            reason = _failure(s, known)
            if not reason and head == CONFLICTS and len(set(s.evidence_ids)) < 2:
                reason = "어긋나는 양쪽의 근거가 붙어 있지 않음"
            if reason:
                failures.append(CheckFailure(head, s.text, reason))
                text = _INLINE.sub("", s.text).strip()
                moved.append(Sentence(text=UNKNOWN_PREFIX + text, kind="해석", evidence_ids=[]))
            else:
                kept.append(s)
        return kept

    checked = {name: keep(head, rows) for name, (head, rows) in zip(Report.model_fields, report.sections())}
    conclusion = checked.pop("conclusion") or [Sentence(text=NO_CONCLUSION, kind="해석", evidence_ids=[])]
    checked["unknowns"] = checked["unknowns"] + moved
    return Report(conclusion=conclusion[0], **checked), failures
