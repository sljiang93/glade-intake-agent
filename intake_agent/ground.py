"""Grounding check — the anti-hallucination guard.

Every extracted field may carry a `source_quote`: the exact span of the intake
the value was drawn from. This module verifies that claim. If a field has a value
*and* a source_quote, that quote must actually appear in the intake. A quote that
is NOT in the intake means the model fabricated its own evidence — the single most
dangerous failure mode for legal automation — so the field is flagged as
ungrounded and the auto-path is blocked.

Notes on scope:
  * A *missing* quote is a softer signal, left to the confidence gate in
    validate.py — not treated as a hallucination here.
  * `matter_summary` is excluded on purpose: a good summary paraphrases the
    intake rather than quoting a verbatim span, so a substring check would
    false-positive on it.
  * This runs regardless of which extractor produced the fields, so the guard
    protects the pipeline even if a future model hallucinates.
"""
from __future__ import annotations

from typing import List, Tuple

from .schema import IntakeExtraction

# Value fields that should be traceable to a verbatim span of the intake.
_GROUNDED_FIELDS = (
    "client_name",
    "client_email",
    "client_phone",
    "practice_area",
    "opposing_party",
    "jurisdiction",
    "key_date",
)

UNGROUNDED_PREFIX = "ungrounded"


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def find_ungrounded(x: IntakeExtraction, intake_text: str) -> List[Tuple[str, str]]:
    """Return (field_name, reason) for every field whose source_quote is not
    present in the intake. Empty list means everything claimed is traceable."""
    norm_text = _norm(intake_text)
    issues: List[Tuple[str, str]] = []
    for name in _GROUNDED_FIELDS:
        fv = x.field(name)
        if fv.value and fv.source_quote and _norm(fv.source_quote) not in norm_text:
            issues.append(
                (name, f"{UNGROUNDED_PREFIX}: source quote {fv.source_quote!r} "
                       f"not found in intake (possible hallucination)")
            )
    return issues
