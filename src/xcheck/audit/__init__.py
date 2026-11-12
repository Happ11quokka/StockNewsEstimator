"""judge 50건 검수(티켓 08): 테스트 라벨에서 라벨별 층화 표본을 뽑고, 한 화면 검수 페이지로
동의 / 수정(→ 라벨)을 받아, judge 정확도(전체·라벨별)와 오류 메모를 낸다.

공개 진입점
- build_sample(labels, n=, seed=, events=, dart_db=)  층화 표본(검수 단위 = 주장 하나)
- render_page(sample, review=)                        자체 완결 HTML(외부 요청 없음)
- make_server(sample, review_path, port=)             로컬 서버: 페이지 + 결정 자동 저장(POST /save)
- report(sample, review)                              정확도(전체·라벨별·모집단 가중) + 오류 메모
- `xcheck audit sample|page|serve|report`             CLI(audit.cli)
"""
from .page import render_page, sample_id
from .report import THRESHOLD, report
from .sample import SEED, build_sample
from .server import make_server, read_review, write_review

__all__ = ["SEED", "THRESHOLD", "build_sample", "make_server", "read_review", "render_page", "report",
           "sample_id", "write_review"]
