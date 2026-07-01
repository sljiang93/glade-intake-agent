"""Unit + integration tests for the intake agent.

These pin the behaviors that matter for legal-grade automation: the review gate,
the grounding (anti-hallucination) guard, conflict detection, the human-in-the-
loop commit gate, idempotency, and the LLM extractor's lenient JSON parsing. All
run offline with the stub extractor or hand-built extractions — no network.
"""
from __future__ import annotations

import os

import pytest

from intake_agent import IntakeAgent
from intake_agent.clio_client import MockClioClient
from intake_agent.conflict import check_conflicts
from intake_agent.extract import StubExtractor, _loads_lenient, get_extractor
from intake_agent.ground import find_ungrounded
from intake_agent.schema import FieldValue, IntakeExtraction, Matter
from intake_agent.validate import validate

HERE = os.path.dirname(os.path.dirname(__file__))


def load(name: str) -> str:
    with open(os.path.join(HERE, "samples", name), encoding="utf-8") as f:
        return f.read()


def confident(value: str, quote: str | None = None) -> FieldValue:
    return FieldValue(value=value, confidence=0.95, source_quote=quote)


def good_extraction(text: str = "Jane Smith jane@x.com personal_injury car accident") -> IntakeExtraction:
    """A fully-trusted, grounded extraction (all quotes appear in `text`)."""
    x = IntakeExtraction()
    x.client_name = confident("Jane Smith", "Jane Smith")
    x.client_email = confident("jane@x.com", "jane@x.com")
    x.practice_area = confident("personal_injury", "personal_injury")
    x.matter_summary = FieldValue(value="car accident", confidence=0.9)  # summaries aren't grounded
    return x


# --------------------------------------------------------------------------- #
# Extractor selection
# --------------------------------------------------------------------------- #
def test_get_extractor_defaults_to_stub_offline():
    assert isinstance(get_extractor(), StubExtractor)


# --------------------------------------------------------------------------- #
# Validation gate
# --------------------------------------------------------------------------- #
def test_clean_extraction_passes_review():
    text = "Jane Smith jane@x.com personal_injury car accident"
    assert validate(good_extraction(), text).ok


def test_missing_required_field_is_flagged_by_name():
    x = good_extraction()
    x.client_email = FieldValue()  # drop a required field
    result = validate(x, "Jane Smith personal_injury car accident")
    assert not result.ok
    assert "client_email" in {f.field for f in result.flags}


def test_low_confidence_required_field_blocks():
    x = good_extraction()
    x.practice_area = FieldValue(value="family", confidence=0.40, source_quote="family")
    result = validate(x, "Jane Smith jane@x.com family dispute")
    assert not result.ok
    assert any(f.field == "practice_area" and "low confidence" in f.reason for f in result.flags)


def test_unknown_practice_area_blocks():
    x = good_extraction()
    x.practice_area = FieldValue(value="unknown", confidence=0.2)
    assert not validate(x, "Jane Smith jane@x.com").ok


# --------------------------------------------------------------------------- #
# Grounding guard (anti-hallucination)
# --------------------------------------------------------------------------- #
def test_grounded_quote_is_accepted():
    x = good_extraction()
    assert find_ungrounded(x, "Jane Smith jane@x.com personal_injury car accident") == []


def test_fabricated_quote_is_caught():
    x = good_extraction()
    x.opposing_party = confident("Globex Corp", "the defendant Globex Corp")  # quote NOT in intake
    text = "Jane Smith jane@x.com personal_injury car accident"
    issues = find_ungrounded(x, text)
    assert any(field == "opposing_party" for field, _ in issues)


def test_hallucinated_field_holds_for_review_through_validate():
    # A fabricated quote must flip an otherwise-clean extraction to needs_review.
    x = good_extraction()
    x.client_name = confident("Jane Smith", "definitely a real person named Jane Smith")
    text = "Jane Smith jane@x.com personal_injury car accident"
    assert validate(x, text).status == "needs_review"


def test_grounding_skipped_when_no_intake_text():
    # Backward-compatible: without the intake, grounding can't run and is skipped.
    x = good_extraction()
    x.jurisdiction = confident("Mars", "the planet Mars")  # not in any intake
    assert validate(x).ok  # no intake_text => no grounding => still clean


# --------------------------------------------------------------------------- #
# Conflict check
# --------------------------------------------------------------------------- #
def test_opposing_party_is_existing_client_conflict():
    clients = [{"name": "Acme Property Holdings", "email": "legal@acme.example"}]
    x = good_extraction()
    x.opposing_party = confident("Acme Property Holdings", "Acme Property Holdings")
    hits = check_conflicts(x, clients)
    assert any(h.kind == "opposing_party_is_existing_client" for h in hits)


def test_duplicate_client_conflict():
    clients = [{"name": "Jane Smith", "email": "jane@x.com"}]
    hits = check_conflicts(good_extraction(), clients)
    assert any(h.kind == "duplicate_client" for h in hits)


def test_no_conflict_when_parties_are_new():
    assert check_conflicts(good_extraction(), [{"name": "Someone Else", "email": "e@x.com"}]) == []


# --------------------------------------------------------------------------- #
# Commit gate (human-in-the-loop) + idempotency
# --------------------------------------------------------------------------- #
def _clean_proposal():
    agent = IntakeAgent(extractor=StubExtractor())
    return agent, agent.propose(load("intake_clean.txt"))


def test_commit_refused_without_approver():
    agent, proposal = _clean_proposal()
    assert proposal.auto_actionable
    res = agent.commit(proposal, approved_by="")
    assert not res.written and "approver" in res.reason


def test_commit_writes_with_approver():
    agent, proposal = _clean_proposal()
    res = agent.commit(proposal, approved_by="paralegal@firm")
    assert res.written and res.matter and res.matter["id"]


def test_commit_is_idempotent():
    agent, proposal = _clean_proposal()
    first = agent.commit(proposal, approved_by="paralegal@firm")
    second = agent.commit(proposal, approved_by="paralegal@firm")
    assert first.matter["id"] == second.matter["id"]


def test_flagged_proposal_refused_without_force():
    agent = IntakeAgent(extractor=StubExtractor())
    proposal = agent.propose(load("intake_ambiguous.txt"))
    assert not proposal.auto_actionable
    res = agent.commit(proposal, approved_by="paralegal@firm")
    assert not res.written


def test_flagged_proposal_writes_with_force():
    agent = IntakeAgent(extractor=StubExtractor())
    proposal = agent.propose(load("intake_ambiguous.txt"))
    res = agent.commit(proposal, approved_by="paralegal@firm", force=True)
    assert res.written


# --------------------------------------------------------------------------- #
# Clio mock idempotency at the store level
# --------------------------------------------------------------------------- #
def test_create_matter_dedupes_on_key():
    clio = MockClioClient()
    m = Matter(client_name="A B", client_email="ab@x.com", practice_area="estate", description="will")
    r1 = clio.create_matter(m)
    r2 = MockClioClient().create_matter(m)  # fresh client, same persisted store
    assert r1["id"] == r2["id"]


# --------------------------------------------------------------------------- #
# LLM extractor's lenient JSON parsing (the repair path)
# --------------------------------------------------------------------------- #
def test_loads_lenient_plain_json():
    assert _loads_lenient('{"a": 1}') == {"a": 1}


def test_loads_lenient_strips_code_fence():
    assert _loads_lenient('```json\n{"a": 1}\n```') == {"a": 1}


def test_loads_lenient_extracts_object_from_prose():
    assert _loads_lenient('Here is the JSON: {"a": 1} hope that helps') == {"a": 1}


def test_loads_lenient_raises_on_garbage():
    with pytest.raises(Exception):
        _loads_lenient("not json at all")
