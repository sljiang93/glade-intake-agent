# Glade intake-to-matter agent

A small, runnable demo of the thing Glade does: an **AI agent that turns a messy
client intake into a structured, validated matter in the firm's
practice-management system — with a human in the loop before anything is written,
and a full audit trail.**

I picked intake because it's the highest-volume, most error-prone workflow at a
law firm, and the data has to land *correctly* in the system of record or every
downstream deadline and filing inherits the error. It also sits right on top of
two things I've actually done: I built Ooma's **Clio** integration (Clio is legal
practice-management software), and I studied law before moving into engineering,
so I know what a "matter," a "conflict check," and a "practice area" are.

> This isn't a chatbot. It's an agent that **takes a real action** (creating a
> matter) but is structurally prevented from taking it without human sign-off —
> which is the only way legal automation gets adopted.

## The pipeline

```
raw intake ─▶ EXTRACT ─▶ VALIDATE + GROUND ─▶ CONFLICT CHECK ─▶ [human review] ─▶ CREATE MATTER ─▶ AUDIT
            (Claude,     (confidence +        (vs existing      (the gate)        (mock Clio API)  (append-only)
             per-field    required fields +    clients)
             conf+source) quote grounding)
```

- **EXTRACT** — Claude pulls structured fields from the unstructured intake and
  returns a **confidence and a source quote for every field**. (Offline, a
  deterministic stub stands in so the demo and tests run with no API key.) The
  Claude extractor is **robust by construction**: on a refusal, a malformed
  response, or a transport error it returns an empty extraction and the pipeline
  fails *closed* — toward a human, never toward a guessed matter.
- **VALIDATE** — a field is trusted only if it's present *and* clears a
  confidence threshold. Any shaky required field is flagged with a specific
  reason. **Escalate, don't guess.**
- **GROUND** — the anti-hallucination guard. Every field's `source_quote` must
  actually appear in the intake; a quote the model *invented* means it fabricated
  its own evidence, so the field is flagged and the auto-path is blocked. This
  runs no matter which extractor produced the field.
- **CONFLICT CHECK** — does the opposing party (or the client) already exist as a
  client of the firm? A hit is surfaced for a human, never auto-resolved.
- **HUMAN-IN-THE-LOOP** — the agent splits `propose()` (read-only) from
  `commit()` (the only writer). `commit()` refuses to write a flagged proposal
  unless a human explicitly clears it. The agent cannot talk itself into acting.
- **AUDIT** — every step appends one line (extraction, flags, conflicts,
  approver, the matter written) so you can show exactly what happened and who
  signed off.

## Run it

Requires **Python 3.10+** (uses PEP 604 `X | None` syntax).

```bash
pip install -r requirements.txt          # pydantic (anthropic is optional)
python smoke_test.py                      # end-to-end, offline, <5s
pip install pytest && python -m pytest    # full unit + integration suite (22 tests, offline)

# Propose only (read-only): see extraction, confidence, flags — nothing is written
python cli.py samples/intake_ambiguous.txt

# A clean intake, approved by a human → creates the matter
python cli.py samples/intake_clean.txt --approve "paralegal@firm"

# Machine-readable output (proposal + commit result as JSON)
python cli.py samples/intake_clean.txt --approve "paralegal@firm" --json
```

Set `ANTHROPIC_API_KEY` to use the real Claude extractor (`claude-haiku-4-5`, via
structured outputs); without it the stub extractor runs. Sample intakes in
`samples/` are synthetic — no real PII.

## What the three samples show
- `intake_clean.txt` → all required fields confident → **auto-actionable**, writes only after `--approve`.
- `intake_ambiguous.txt` → name + email caught, but the **practice area can't be determined → held for human review**, no write. (The stub reports this as low confidence; the live model reports it as a confident `unknown` — either way the field isn't trusted and the auto-path is blocked.)
- `intake_missing_field.txt` → missing email (required) → **flagged by name**, held for review.

## Design decisions
- **Propose/commit split** so a write is impossible without an explicit human approver — the central legal-trust property.
- **Per-field confidence + source quote** rather than a single blob, so review is fast and the audit trail is meaningful.
- **Grounding guard** turns the source quote into an enforced contract: a quote that isn't in the intake is treated as a hallucination and blocks the auto-path. Cheap, extractor-agnostic, and exactly the failure mode that sinks legal automation.
- **Fail closed.** The Claude extractor never raises — refusal, malformed JSON (one repair retry, then give up), or a network error all resolve to "held for human review," never to a guessed write.
- **Idempotent `create_matter`** (dedupe key on client+practice+description) so a retried commit never creates a duplicate matter.
- **Swappable extractor behind one interface** (stub vs Claude) so the pipeline is testable offline — same idea as the smoke test in my `eagle-translator` repo.

## Not built here (on purpose) — see `production_readiness.md`
Real Clio OAuth + webhooks, robust document/PDF and OCR intake, an extraction
**eval harness** (precision/recall per field on a labeled set), confidential-data
handling, a deadline calculator, and richer fuzzy conflict matching. The demo
stays minimal; that doc is where the real shipping work lives.

*Ports cleanly to TypeScript/Node (same shape) the way I did the dual Python/TS
implementations in `eagle-translator`, if that matches Glade's stack better.*
