"""Typed data model for the intake pipeline.

Every extracted field carries its own confidence and the source quote it came
from, so a human reviewer (and an audit log) can see *why* the agent believes a
value — provenance is non-negotiable in a legal-trust setting.
"""
from __future__ import annotations

from enum import Enum
from typing import ClassVar, Optional, Tuple

from pydantic import BaseModel, Field


class PracticeArea(str, Enum):
    immigration = "immigration"
    bankruptcy = "bankruptcy"
    family = "family"
    estate = "estate"
    personal_injury = "personal_injury"
    other = "other"
    unknown = "unknown"


class FieldValue(BaseModel):
    """One extracted field plus the evidence behind it."""
    value: Optional[str] = None
    confidence: float = Field(0.0, ge=0.0, le=1.0)
    source_quote: Optional[str] = None  # the span of the intake this came from


class IntakeExtraction(BaseModel):
    """Structured view of a raw client intake."""
    client_name: FieldValue = FieldValue()
    client_email: FieldValue = FieldValue()
    client_phone: FieldValue = FieldValue()
    practice_area: FieldValue = FieldValue()      # one of PracticeArea
    matter_summary: FieldValue = FieldValue()
    opposing_party: FieldValue = FieldValue()     # used for the conflict check
    jurisdiction: FieldValue = FieldValue()
    key_date: FieldValue = FieldValue()           # e.g. incident / hearing / deadline

    # Fields that must be present (and confident) before we will create a matter.
    REQUIRED: ClassVar[Tuple[str, ...]] = ("client_name", "client_email", "practice_area", "matter_summary")

    def field(self, name: str) -> FieldValue:
        return getattr(self, name)


class Matter(BaseModel):
    """The record the agent proposes to write into the practice-management
    system (Clio, in production). Deliberately small and explicit."""
    client_name: str
    client_email: str
    practice_area: str
    description: str
    opposing_party: Optional[str] = None
    jurisdiction: Optional[str] = None
    key_date: Optional[str] = None

    @classmethod
    def from_extraction(cls, x: "IntakeExtraction") -> "Matter":
        return cls(
            client_name=x.client_name.value or "",
            client_email=x.client_email.value or "",
            practice_area=x.practice_area.value or PracticeArea.unknown.value,
            description=x.matter_summary.value or "",
            opposing_party=x.opposing_party.value,
            jurisdiction=x.jurisdiction.value,
            key_date=x.key_date.value,
        )
