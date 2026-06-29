#!/usr/bin/env python3
"""End-to-end smoke test — runs offline with the stub extractor, <5s, no network.

Same philosophy as my eagle-translator smoke test: pin the *observable behavior*
of the pipeline so a regression becomes a test failure, not a production incident.

Asserts the things that matter for legal-grade automation:
  1. A clean intake is auto-actionable and writes a matter (only after approval).
  2. An ambiguous / missing-field intake is held for human review and does NOT write.
  3. The agent never writes without an approver, even on a clean intake.
  4. A hallucinated field (a source_quote not in the intake) is held for review.
"""
from __future__ import annotations

import os
import sys
import tempfile

# force deterministic offline mode + an isolated data dir
os.environ.pop("ANTHROPIC_API_KEY", None)
os.environ.pop("OPENAI_API_KEY", None)
os.environ["INTAKE_DATA_DIR"] = tempfile.mkdtemp(prefix="intake_smoke_")

from intake_agent import IntakeAgent  # noqa: E402
from intake_agent.schema import FieldValue  # noqa: E402
from intake_agent.validate import validate  # noqa: E402

HERE = os.path.dirname(__file__)


def load(name):
    return open(os.path.join(HERE, "samples", name), encoding="utf-8").read()


def main() -> int:
    agent = IntakeAgent()
    failures = []

    def check(cond, msg):
        print(("PASS" if cond else "FAIL"), msg)
        if not cond:
            failures.append(msg)

    # 1. clean intake -> actionable; writes only with approval
    clean = agent.propose(load("intake_clean.txt"))
    check(clean.review.ok, "clean intake passes review")
    check(clean.auto_actionable, "clean intake is auto-actionable")
    no_appr = agent.commit(clean, approved_by="")
    check(not no_appr.written, "no write without an approver (clean intake)")
    appr = agent.commit(clean, approved_by="paralegal@firm")
    check(appr.written and appr.matter, "matter created after human approval")

    # idempotency: committing the same proposal again returns the same matter, no dup
    appr2 = agent.commit(clean, approved_by="paralegal@firm")
    check(appr2.matter and appr2.matter["id"] == appr.matter["id"], "commit is idempotent (no duplicate matter)")

    # 2. ambiguous intake -> held for review, no write
    amb = agent.propose(load("intake_ambiguous.txt"))
    check(amb.review.status == "needs_review", "ambiguous intake is held for review")
    blocked = agent.commit(amb, approved_by="paralegal@firm")
    check(not blocked.written, "flagged intake is NOT written without force")

    # 3. missing-required intake -> flags the specific missing field
    miss = agent.propose(load("intake_missing_field.txt"))
    flagged = {f.field for f in miss.review.flags}
    check("client_email" in flagged, "missing email is flagged by field name")
    check(miss.review.status == "needs_review", "missing-field intake is held for review")

    # 4. hallucinated field -> grounding guard holds it for review
    intake = load("intake_clean.txt")
    hallucinated = agent.extractor.extract(intake)
    hallucinated.opposing_party = FieldValue(
        value="Globex Corp", confidence=0.95, source_quote="the well-known firm Globex Corp")
    review = validate(hallucinated, intake)
    check(review.status == "needs_review", "hallucinated source quote is held for review")

    print(f"\n{'ALL PASS' if not failures else str(len(failures)) + ' FAILURE(S)'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
