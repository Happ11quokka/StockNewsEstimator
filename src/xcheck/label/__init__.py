"""judge 라벨링(티켓 05): Opus judge 가 엔진 출력 없이 기사 + 기준일까지의 사건 공시만 보고
주장별 라벨·근거·사유를 만든다. 출력 모양은 엔진(xcheck.verify)의 Claim/Verdict 와 같다.

공개 진입점
- label_events(events, dart_db=, llm=)   사건 → 기사별 LabeledArticle
- label_split(split, ...)                분할 전체 라벨 파일 + 요약(라벨 분포, 2회 일관성, 비용)
                                         batch=True 면 Message Batches 로 받아 캐시에 넣은 뒤 같은 경로로 재생
- submit_batch(split, ...)               Batch 제출만(기다리지 않음). 이어지는 label_split(batch=True) 가 회수
- consistency(run_a, run_b)              같은 입력 2회 실행 일관성
- estimate(split, ...)                   보내지 않고 호출 수·토큰·비용 어림(dry-run)
- to_article(news)                       뉴스 행 → verify.Article (run_eval 도 같은 변환을 쓴다)
- guide_prompt()                         라벨 가이드 문서의 judge 프롬프트 구간
"""
from .judge import LabeledArticle, guide_prompt, label_events, to_article
from .run import consistency, estimate, label_split, submit_batch, summarize

__all__ = ["LabeledArticle", "consistency", "estimate", "guide_prompt", "label_events", "label_split",
           "submit_batch", "summarize", "to_article"]
