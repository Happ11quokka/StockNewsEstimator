"""FinanceBench 의 정답을 채점 기준으로 바꾼다. 채점 설정(grade_id)에 들어가므로 조사 코드와 파일을 나눴다."""
from __future__ import annotations


def rubric(row: dict) -> list[dict]:
    """정답 하나를 채점 기준 둘로. 어느 방식의 보고서든 같은 글이다."""
    return [{"operator": "correctness", "criteria": "The report answers the question with the same conclusion and the same key "
             f"figures as this reference answer (rounding differences, caveats and a different level of detail are fine as long as the "
             f"stated facts support that conclusion; not giving a figure the question asks for is not fine): {row['answer']}"},
            {"operator": "contradiction", "criteria": f"Reference answer: {row['answer']}"}]
