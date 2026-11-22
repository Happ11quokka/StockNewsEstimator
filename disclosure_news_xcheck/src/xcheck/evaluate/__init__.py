"""실험 실행 (테스트 경계 2): run_eval(분할).

manifest 검증 → few-shot 학습 분할 검사 → (테스트 분할이면 접근 관문) → 사건 로드 → verify 일괄 실행
→ judge 라벨과 주장 짝짓기 → 지표 → 실험 로그 한 줄 + 상세 파일.

공개 진입점
- run_eval(split, ...)      평가 실행. 보고서(dict)를 돌려준다
- estimate(split, ...)      보내지 않고 verify 호출 수와 어림 비용만(dry-run)
- engine_few_shot_events()  엔진·judge 프롬프트에 든 few-shot 사건 ID

짝짓기 규칙과 지표 정의는 xcheck.evaluate.metrics, 인용 검사는 xcheck.evaluate.citations,
실험 로그 형식은 xcheck.evaluate.log 에 있다.
- TestAccess(path)          테스트 분할 관문(최대 2회, runs/test_access.jsonl). run_eval(guard=TestAccess())
                            접근 소모 규칙은 xcheck.evaluate.access, 통과 기준 판정·1회 조정은 xcheck.evaluate.gate.
"""
from .run import (EvalRefused, FewShotLeak, LabelsMissing, TestSplitLocked, engine_few_shot_events, estimate,
                  run_eval)
from .access import TestAccess, TestAccessDenied, TestAccessTampered
from .gate import GateRedefinitionLocked, ThresholdAdjustRefused, ThresholdsLocked

__all__ = ["EvalRefused", "FewShotLeak", "GateRedefinitionLocked", "LabelsMissing", "TestAccess", "TestAccessDenied", "TestAccessTampered",
           "TestSplitLocked", "ThresholdAdjustRefused", "ThresholdsLocked", "engine_few_shot_events", "estimate",
           "run_eval"]
