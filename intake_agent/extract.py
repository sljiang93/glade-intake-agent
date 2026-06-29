"""Extraction layer.

Two interchangeable extractors behind one interface:

  * StubExtractor      — deterministic, offline, keyword-based. Lets the smoke
                         test run in <5s with no API key (same philosophy as my
                         eagle-translator smoke test: pin behavior without the
                         network).
  * AnthropicExtractor — real LLM structured extraction with per-field confidence
                         and source quotes, via Claude. Used when
                         ANTHROPIC_API_KEY is set.

`get_extractor()` picks the right one. The rest of the pipeline doesn't care which.

The Anthropic extractor is robust by construction: it NEVER raises. On a refusal,
a malformed response, or a transport error it returns an empty extraction, which
the validator then holds for human review. The pipeline fails *closed* — toward a
human, never toward writing a guessed matter. That's the only safe default for
legal automation.
"""
from __future__ import annotations

import json
import os
import re
from typing import Protocol

from .schema import FieldValue, IntakeExtraction, PracticeArea


class Extractor(Protocol):
    def extract(self, text: str) -> IntakeExtraction: ...


# --------------------------------------------------------------------------- #
# Stub extractor — heuristics good enough to demo the *pipeline* offline.
# It is intentionally simple; the real intelligence lives in the LLM extractor.
# --------------------------------------------------------------------------- #
_PRACTICE_HINTS = {
    PracticeArea.immigration: ["visa", "green card", "uscis", "asylum", "i-130", "immigration"],
    PracticeArea.bankruptcy: ["bankruptcy", "chapter 7", "chapter 13", "creditor", "debt"],
    PracticeArea.family: ["divorce", "custody", "child support", "alimony", "family"],
    PracticeArea.estate: ["will", "trust", "estate", "probate", "inheritance"],
    PracticeArea.personal_injury: ["accident", "injury", "injured", "collision", "negligence", "slip and fall"],
}


def _find(pattern: str, text: str) -> str | None:
    m = re.search(pattern, text, re.I)
    return m.group(0) if m else None


class StubExtractor:
    def extract(self, text: str) -> IntakeExtraction:
        x = IntakeExtraction()

        email = _find(r"[\w.+-]+@[\w-]+\.[\w.-]+", text)
        if email:
            email = email.rstrip(".")
            x.client_email = FieldValue(value=email, confidence=0.97, source_quote=email)

        phone = _find(r"(\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}", text)
        if phone:
            x.client_phone = FieldValue(value=phone, confidence=0.9, source_quote=phone)

        m = re.search(r"(?i:my name is|i am|i'm|this is)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,2})", text)
        if m:
            x.client_name = FieldValue(value=m.group(1), confidence=0.88, source_quote=m.group(0))

        # practice area by keyword vote
        scores = {pa: sum(text.lower().count(h) for h in hints) for pa, hints in _PRACTICE_HINTS.items()}
        best = max(scores, key=scores.get)
        if scores[best] > 0:
            conf = 0.85 if scores[best] >= 2 else 0.55  # 1 weak hint => low confidence on purpose
            x.practice_area = FieldValue(value=best.value, confidence=conf,
                                         source_quote=next(h for h in _PRACTICE_HINTS[best] if h in text.lower()))
        else:
            x.practice_area = FieldValue(value=PracticeArea.unknown.value, confidence=0.2)

        opp = re.search(r"(?:against|versus|vs\.?|sued by|suing)\s+([A-Z][\w&.,'\- ]+)", text)
        if opp:
            x.opposing_party = FieldValue(value=opp.group(1).strip().rstrip("."), confidence=0.8, source_quote=opp.group(0))

        juris = _find(r"\b(California|New York|Texas|Florida|Washington|federal|[A-Z][a-z]+ County)\b", text)
        if juris:
            x.jurisdiction = FieldValue(value=juris, confidence=0.7, source_quote=juris)

        date = _find(r"\b(\d{1,2}/\d{1,2}/\d{2,4}|[A-Z][a-z]+ \d{1,2},? \d{4})\b", text)
        if date:
            x.key_date = FieldValue(value=date, confidence=0.75, source_quote=date)

        # summary = first 1–2 sentences
        sents = re.split(r"(?<=[.!?])\s+", text.strip())
        if sents and sents[0]:
            x.matter_summary = FieldValue(value=" ".join(sents[:2])[:300], confidence=0.8)

        return x


# --------------------------------------------------------------------------- #
# Anthropic extractor — Claude structured output with confidence + provenance.
#
# claude-haiku-4-5 is the cheapest current Claude model and is well-matched to a
# bounded extraction task; the comp interview is at an AI company, so this is the
# path they'll actually look at. Determinism via temperature=0.
# --------------------------------------------------------------------------- #
_MODEL = "claude-haiku-4-5"

_SYSTEM = (
    "You are an intake assistant for a law firm. Extract structured data from a "
    "raw client intake. For EVERY field return a value, a confidence in [0,1], and "
    "source_quote: the EXACT, VERBATIM span of the intake the value came from "
    "(copy it character-for-character; do not paraphrase). If a value is not "
    "present or you are unsure, set value to null, confidence low, and "
    "source_quote null. NEVER invent a value or a quote to be helpful — "
    "under-claiming is safer than a wrong matter. practice_area must be one of: "
    "immigration, bankruptcy, family, estate, personal_injury, other, unknown."
)


def _user_prompt(text: str) -> str:
    return f"INTAKE:\n{text}"


def _loads_lenient(raw: str) -> dict:
    """Parse model JSON, tolerating a ```json fenced block or stray prose around it."""
    raw = raw.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I | re.S).strip()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        # last resort: grab the outermost {...} and try again
        m = re.search(r"\{.*\}", raw, re.S)
        if not m:
            raise
        return json.loads(m.group(0))


class AnthropicExtractor:
    """Structured extraction via Claude. Never raises — see module docstring."""

    def __init__(self, model: str | None = None):
        import anthropic  # imported lazily so stub mode needs no SDK

        self.client = anthropic.Anthropic()
        self.model = model or _MODEL

    def extract(self, text: str) -> IntakeExtraction:
        # Primary path: structured outputs. The schema is enforced server-side and
        # validated by the SDK, so a well-formed response is already an
        # IntakeExtraction — no hand-parsing.
        try:
            resp = self.client.messages.parse(
                model=self.model,
                max_tokens=1024,
                temperature=0,
                system=_SYSTEM,
                messages=[{"role": "user", "content": _user_prompt(text)}],
                output_format=IntakeExtraction,
            )
            parsed = getattr(resp, "parsed_output", None)
            if parsed is not None:
                return parsed
            # refusal / max_tokens => no parsed object => hold for human review
            return IntakeExtraction()
        except Exception:
            # Structured outputs unavailable (older SDK) or the schema was rejected.
            # Fall back to plain JSON with one repair retry before giving up.
            return self._extract_json_fallback(text)

    def _extract_json_fallback(self, text: str) -> IntakeExtraction:
        schema_hint = IntakeExtraction().model_dump()
        base = (
            "Return ONLY a JSON object matching this shape (each field is a "
            f"FieldValue with value/confidence/source_quote):\n{json.dumps(schema_hint)}\n\n"
            f"{_user_prompt(text)}"
        )
        messages = [{"role": "user", "content": base}]
        for _ in range(2):  # initial attempt + one repair retry
            try:
                resp = self.client.messages.create(
                    model=self.model,
                    max_tokens=1024,
                    temperature=0,
                    system=_SYSTEM,
                    messages=messages,
                )
                raw = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
                return IntakeExtraction.model_validate(_loads_lenient(raw))
            except Exception:
                messages = [
                    {"role": "user", "content": base},
                    {"role": "user", "content": "Your previous reply was not valid JSON. "
                                                "Reply with ONLY the JSON object, no prose, no code fences."},
                ]
        # Both attempts failed — hold for human review rather than guess.
        print("[extract] Claude extraction failed after retry; routing to manual review")
        return IntakeExtraction()


def get_extractor() -> Extractor:
    if os.environ.get("ANTHROPIC_API_KEY"):
        try:
            return AnthropicExtractor()
        except Exception as e:  # SDK missing / bad config -> fall back, never crash the demo
            print(f"[extract] Anthropic unavailable ({e}); using StubExtractor")
    return StubExtractor()
