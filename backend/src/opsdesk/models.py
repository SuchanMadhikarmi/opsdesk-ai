from typing import Literal

from pydantic import BaseModel, Field, field_validator


class Ticket(BaseModel):
    id: int
    title: str
    body: str
    customer: str = ""
    status: Literal["open", "in_progress", "resolved"] = "open"
    created_at: str = ""


class Evidence(BaseModel):
    source: str
    snippet: str


class TriageReport(BaseModel):
    ticket_id: int
    severity: Literal["low", "medium", "high", "critical"]
    category: str
    likely_cause: str
    evidence: list[Evidence] = Field(default_factory=list)
    recommended_steps: list[str] = Field(default_factory=list)
    draft_reply: str
    confidence: float = Field(ge=0.0, le=1.0)
    needs_human_approval: bool = True

    @field_validator("confidence", mode="before")
    @classmethod
    def _normalize_confidence(cls, value: object) -> object:
        """Accept model output like 9 or 85 (percent) and normalize to 0..1."""
        if isinstance(value, str):
            value = value.strip().rstrip("%")
            try:
                value = float(value)
            except ValueError:
                return value
        if isinstance(value, (int, float)) and value > 1:
            value = value / 100
        return value


class QAResult(BaseModel):
    ok: bool
    issues: list[str] = Field(default_factory=list)
    feedback: str
