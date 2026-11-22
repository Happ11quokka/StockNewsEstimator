"""판정 엔진 (테스트 경계 1): verify(기사, 기준일) → 판정 목록."""
from xcheck.verify.engine import verify
from xcheck.verify.schema import Article, Claim, Evidence, Verdict

__all__ = ["verify", "Article", "Claim", "Evidence", "Verdict"]
