"""기업 찾기는 xcheck.company_search 로 옮겼다(종합 분석 xcheck.research 도 쓴다). 기존 import 를 위해 이름만 다시 내보낸다."""
from xcheck.company_search import (MAX_CANDIDATES, MAX_SIMILAR, Candidates, CompanyFinder, Found, NotFound,
                                   default_aliases, normalize)

__all__ = ["MAX_CANDIDATES", "MAX_SIMILAR", "Candidates", "CompanyFinder", "Found", "NotFound", "default_aliases",
           "normalize"]
