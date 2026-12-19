"""한국판 수치 문항과 규칙 채점기(티켓 12, LLM 없음).

선정 규칙·자료 출처·한계는 benchmarks/kr_numeric/README.md.

공개 진입점
- load_questions() / load_gold()   문항(정답 없음) / 정답(칸·허용 오차·출처)
- grade(gold, answer)              답안 글 하나 → Grade(correct, reason, slots)
- grade_all(golds, answers)        {문항 ID: 답안 글} → Grade 목록, 빠진 문항은 no_answer
- summarize(questions, grades)     정답률, 유형별, 사유별 집계
"""
from .data import DATA_DIR, load_gold, load_questions
from .grade import REASONS, Grade, grade, grade_all, summarize

__all__ = ["DATA_DIR", "REASONS", "Grade", "grade", "grade_all", "load_gold", "load_questions", "summarize"]
