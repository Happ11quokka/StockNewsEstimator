"""주장·판정 데이터 계약 (스펙 Implementation Decisions › 데이터 계약)."""
from __future__ import annotations

import hashlib
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

Field_ = Literal["계약금액", "매출액 대비 비율", "계약기간", "계약상대방", "계약 내용"]
FIELDS: tuple[str, ...] = ("계약금액", "매출액 대비 비율", "계약기간", "계약상대방", "계약 내용")
Label = Literal["일치", "불일치", "정정 후 일치", "판단불가"]


class Article(BaseModel):
    """판정 입력 기사. stock_code 가 없으면 기사에서 뽑은 회사명으로 기업을 찾는다."""
    id: str = ""
    title: str = ""
    text: str = ""
    stock_code: Optional[str] = None

    @model_validator(mode="after")
    def _fill(self) -> "Article":
        if self.stock_code:
            self.stock_code = self.stock_code.strip().zfill(6)
        if not self.id:
            self.id = "a-" + hashlib.sha256(f"{self.title}\n{self.text}".encode()).hexdigest()[:12]
        return self

    @property
    def full_text(self) -> str:
        return "\n".join(p for p in (self.title, self.text) if p)


class Claim(BaseModel):
    """기사 속 검증 가능한 주장 하나. span 은 기사 원문 그대로의 부분 문자열."""
    id: str
    article_id: str
    field: Field_
    value: Union[float, str, None] = None  # 계약금액은 원 단위 숫자
    unit: Optional[str] = None
    span: str


class Evidence(BaseModel):
    rcept_no: str
    field: str
    value: Union[float, str, None]
    rcept_dt: str  # YYYY-MM-DD
    note: Optional[str] = None


class Verdict(BaseModel):
    claim: Claim
    label: Label
    evidence: list[Evidence] = Field(default_factory=list)
    reason: str
    corrected_after: bool = False  # 사후 정정 플래그: 기준일 이후 정정공시가 있음

    @property
    def claim_id(self) -> str:
        return self.claim.id
