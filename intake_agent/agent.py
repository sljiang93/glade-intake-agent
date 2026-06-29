"""The intake agent — orchestration.

Deliberate two-phase design (propose -> commit) so a human is ALWAYS in the loop
before anything is written to the system of record:

    proposal = agent.propose(intake_text)   # read-only: extract, validate, conflict-check
    ...human reviews proposal...
    result   = agent.commit(proposal, approved_by="paralegal@firm")  # the only writer

`commit` refuses to write if the proposal needs review or has open conflicts and
`force` isn't set — the agent cannot talk itself into acting on a shaky extraction.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from . import audit
from .clio_client import MockClioClient
from .conflict import Conflict, check_conflicts
from .extract import Extractor, get_extractor
from .schema import IntakeExtraction, Matter
from .validate import ReviewResult, validate


@dataclass
class Proposal:
    intake_text: str
    extraction: IntakeExtraction
    review: ReviewResult
    conflicts: List[Conflict] = field(default_factory=list)

    @property
    def auto_actionable(self) -> bool:
        """True only if nothing needs human attention."""
        return self.review.ok and not self.conflicts


@dataclass
class CommitResult:
    written: bool
    reason: str
    matter: Optional[dict] = None


class IntakeAgent:
    def __init__(self, extractor: Optional[Extractor] = None, clio: Optional[MockClioClient] = None):
        self.extractor = extractor or get_extractor()
        self.clio = clio or MockClioClient()

    # ---- phase 1: read-only -------------------------------------------------
    def propose(self, intake_text: str) -> Proposal:
        extraction = self.extractor.extract(intake_text)
        review = validate(extraction, intake_text)  # intake_text enables the grounding check
        conflicts = check_conflicts(extraction, self.clio.list_clients())
        audit.record(
            "proposed",
            review_status=review.status,
            flags=[f.__dict__ for f in review.flags],
            conflicts=[c.__dict__ for c in conflicts],
            client=extraction.client_name.value,
        )
        return Proposal(intake_text, extraction, review, conflicts)

    # ---- phase 2: the ONLY writer ------------------------------------------
    def commit(self, proposal: Proposal, approved_by: str, force: bool = False) -> CommitResult:
        if not approved_by:
            return CommitResult(False, "refused: no human approver supplied")
        if not proposal.auto_actionable and not force:
            return CommitResult(
                False,
                "refused: proposal needs human review (override with force=True after a human clears it)",
            )
        matter = Matter.from_extraction(proposal.extraction)
        record = self.clio.create_matter(matter)
        audit.record(
            "matter_created",
            approved_by=approved_by,
            forced=force,
            matter_id=record["id"],
            client=matter.client_name,
            practice_area=matter.practice_area,
        )
        return CommitResult(True, "matter created", record)
