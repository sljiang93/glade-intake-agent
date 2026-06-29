"""Validation / review gate.

This is the heart of the legal-trust story: the agent decides whether it is
allowed to act on its own extraction, or whether a human must review first.

Rule: a field is "trusted" only if it is present AND its confidence clears the
threshold AND (if it claims a source_quote) that quote is grounded in the intake.
Any required field that isn't trusted blocks the auto-path and is surfaced to a
human with a specific reason. Escalate, don't guess.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from .ground import UNGROUNDED_PREFIX, find_ungrounded
from .schema import IntakeExtraction, PracticeArea

CONFIDENCE_THRESHOLD = 0.70


@dataclass
class Flag:
    field: str
    reason: str


@dataclass
class ReviewResult:
    status: str                       # "ok" | "needs_review"
    flags: List[Flag] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


def validate(x: IntakeExtraction, intake_text: Optional[str] = None,
             threshold: float = CONFIDENCE_THRESHOLD) -> ReviewResult:
    flags: List[Flag] = []

    for name in x.REQUIRED:
        fv = x.field(name)
        if not fv.value:
            flags.append(Flag(name, "missing required field"))
        elif fv.confidence < threshold:
            flags.append(Flag(name, f"low confidence ({fv.confidence:.2f} < {threshold:.2f})"))

    if x.practice_area.value in (PracticeArea.unknown.value, None):
        flags.append(Flag("practice_area", "could not determine practice area"))

    # Non-required but high-value fields: flag for awareness, not as blockers.
    if not x.opposing_party.value:
        flags.append(Flag("opposing_party", "no opposing party found — confirm before conflict check is meaningful"))

    # Grounding: any field whose source_quote isn't actually in the intake is a
    # hallucination signal and always blocks the auto-path. Needs the raw intake.
    if intake_text is not None:
        for field_name, reason in find_ungrounded(x, intake_text):
            flags.append(Flag(field_name, reason))

    blocking = [
        f for f in flags
        if f.field in x.REQUIRED
        or f.reason.startswith("could not")
        or f.reason.startswith(UNGROUNDED_PREFIX)
    ]
    return ReviewResult(status="needs_review" if blocking else "ok", flags=flags)
