# Production readiness — what this demo skips

The demo shows the happy path of an intake agent. Shipping this for real law
firms, where a wrong matter or a missed conflict has legal consequences, needs
more. These are the things I'd insist on before turning it on for a customer.

## 1. The real Clio integration (not a mock)
`clio_client.py` is a local stand-in. Production is Clio's **OAuth 2.0** flow,
the **Clio Manage API** for clients/matters, and **webhooks** for changes made on
the Clio side. I've built the actual Clio integration before, so the work here is
known: token storage + refresh, idempotent writes (the dedupe key already models
this), rate-limit handling with backoff, and reconciling records that change in
Clio after we created them. The same shape generalizes to MyCase, Filevine, etc.

## 2. Document intake, not just text
Real intakes arrive as PDFs, scanned forms, and email threads. Production needs a
document layer: PDF/text extraction, OCR for scans, and field extraction that
cites the page/region it came from (extends the `source_quote` idea). For
form-heavy practice areas (immigration, bankruptcy) the target is structured form
fields, not prose.

## 3. An extraction eval harness (the most important missing piece)
"It looked right on three samples" is not good enough for legal. The demo has a
unit/integration suite that pins *pipeline* behavior (the gate, grounding,
conflicts, idempotency), but that's not the same as measuring *extraction
quality*. I'd build a labeled set of intakes with gold fields and measure
**precision/recall per field** and the **escalation rate** (how often we
correctly hold for review vs. wrongly auto-act). That number is what tunes
`CONFIDENCE_THRESHOLD` honestly, instead of guessing it. The grounding guard
(below) cuts hallucinations but doesn't tell you your recall — only an eval does.
Same instinct as the contract test in my `eagle-translator` repo: pin observable
behavior so a model/prompt change becomes a measured regression.

## 4. Confidential-data handling
Client intakes are privileged. Production needs: encryption at rest and in
transit, **no raw PII in logs** (the audit log should reference a record id, not
echo the client's details the way the demo does for readability), access control
and per-firm tenancy isolation, a data-retention policy, and a deliberate choice
of LLM provider/terms (zero-retention endpoints, or self-hosted for the most
sensitive firms).

## 5. Human-in-the-loop UX and review queue
The demo gates on a CLI `--approve`. Production is a **review queue**: flagged
intakes routed to a paralegal, the proposed matter shown alongside the source
intake with each field's confidence + source highlighted, one-click approve /
edit / reject, and SLA tracking so nothing sits unreviewed past a deadline.

## 6. Stronger conflict checking
The demo does exact-name matching against current clients. Production needs fuzzy
matching (aliases, entities vs. individuals), adverse-party graphs, and matching
across the full historical matter set — and it should err toward surfacing a
*possible* conflict for a human rather than silently clearing one.

## 7. Deadline awareness (natural next agent)
Once a matter exists, the highest-value next step is computing the first
deadlines from the triggering event + jurisdiction (e.g., a response due N days
after service, rolled for weekends/holidays) and writing them to the firm's
calendar — with the **rule cited**, never a guessed date. This is its own
careful, rules-driven component; I scoped it out of the demo deliberately.

## 8. Observability
Per intake, log (referencing ids, not PII): extraction latency, per-field
confidence distribution, escalation rate, approve/edit/reject outcomes, and
conflict-hit rate. Alert on a drop in average confidence (prompt/model
regression) or a spike in human edits to a given field (extraction is degrading
for a practice area).

## 9. Failure modes

| Failure | Demo behavior | What production needs |
|---|---|---|
| LLM returns malformed JSON | **handled**: structured outputs, then a plain-JSON repair retry, else route to manual review (never throws) | per-field repair + alerting on repair rate (a spike means the prompt/model is degrading) |
| LLM hallucinates a field | **handled**: confidence gate + grounding (the `source_quote` must actually appear in the intake, else the field is blocked) | extend grounding to page/region citations for document intake; fuzzy-match quotes to survive minor normalization differences |
| Clio API down on commit | n/a | queue the write, retry with backoff; the matter is idempotent so replay is safe |
| Duplicate intake (same client emails twice) | dedupe key catches identical text | match on client + open matter, surface "possible duplicate" to a human |
| Ambiguous practice area | held for review (shown in demo) | review queue + let the human pick from the enum |
| Sensitive data in logs | demo echoes fields for readability | reference ids only; never log raw PII |
