"""변형(메타모픽) 테스트 세트(티켓 18, CheckList — Ribeiro et al., ACL 2020).

실제 기사·공시를 프로그램으로 바꿔 정답이 구성상 정해지는 사례를 만들고(정답은 공시 값 + 라벨 가이드 v2 규칙만으로
정한다, 모델 라벨을 쓰지 않음), 엔진이 바뀐 입력에 맞게 판정을 바꾸는지(또는 바꾸지 않는지) 유형별로 잰다.

공개 진입점
- guide_range(표기)                     라벨 가이드 v2 금액 표기 범위 [하한, 상한)
- build_cases(사건, dart_db=, split=)    변형 사례 목록(유형·정답 라벨·대상 표기·기준일)
- TYPES                                 유형 → (필드, 정답 라벨, 설명)
- run_metamorphic(분할, cases=, ...)      사례마다 verify → 유형별 통과율 + 기사 단위 부트스트랩 95% CI, 실패 저장
                                        테스트 분할은 접근 관문(guard) 필수
- estimate(cases)                       dry-run 어림(보내지 않음)
- save_cases / load_cases / default_cases_path(분할)   DATA_DIR/metamorphic/<split>.jsonl
"""
from .amounts import guide_range
from .generate import TYPES, build_cases
from .run import default_cases_path, estimate, load_cases, run_metamorphic, save_cases

__all__ = ["TYPES", "build_cases", "default_cases_path", "estimate", "guide_range", "load_cases",
           "run_metamorphic", "save_cases"]
