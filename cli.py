#!/usr/bin/env python3
"""CLI demo: run a client intake through the agent.

    python cli.py samples/intake_clean.txt            # propose only (read-only)
    python cli.py samples/intake_clean.txt --approve "paralegal@firm"
    python cli.py samples/intake_ambiguous.txt        # will show review flags, no write

With ANTHROPIC_API_KEY set it uses the Claude extractor; without it, a deterministic stub.
"""
from __future__ import annotations

import argparse
import json
import sys

from intake_agent import IntakeAgent

_FIELDS = ("client_name", "client_email", "client_phone", "practice_area",
           "opposing_party", "jurisdiction", "key_date", "matter_summary")


def show_field(name, fv):
    if fv.value:
        print(f"    {name:<16} {fv.value!r}  (conf {fv.confidence:.2f})")
    else:
        print(f"    {name:<16} —")


def proposal_to_dict(proposal) -> dict:
    x = proposal.extraction
    return {
        "extraction": {n: x.field(n).model_dump() for n in _FIELDS},
        "review": {
            "status": proposal.review.status,
            "flags": [{"field": f.field, "reason": f.reason} for f in proposal.review.flags],
        },
        "conflicts": [c.__dict__ for c in proposal.conflicts],
        "auto_actionable": proposal.auto_actionable,
    }


def main() -> int:
    # The output uses a few Unicode glyphs (⚠ ⛔ —); a default Windows console is
    # cp1252 and raises UnicodeEncodeError on them. Prefer UTF-8, degrade safely.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    ap = argparse.ArgumentParser()
    ap.add_argument("intake_file")
    ap.add_argument("--approve", metavar="APPROVER",
                    help="human approver id; commits the matter if it's actionable")
    ap.add_argument("--force", action="store_true",
                    help="commit even if flagged (simulates a human who reviewed and cleared it)")
    ap.add_argument("--json", action="store_true",
                    help="emit the proposal (and commit result) as JSON instead of text")
    args = ap.parse_args()

    try:
        with open(args.intake_file, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        print(f"error: could not read intake file {args.intake_file!r}: {e}", file=sys.stderr)
        return 2

    agent = IntakeAgent()
    proposal = agent.propose(text)

    if args.json:
        out = proposal_to_dict(proposal)
        if args.approve:
            res = agent.commit(proposal, approved_by=args.approve, force=args.force)
            out["commit"] = {"written": res.written, "reason": res.reason, "matter": res.matter}
        print(json.dumps(out, indent=2))
        return 0

    x = proposal.extraction

    print("\n=== EXTRACTED ===")
    for name in _FIELDS:
        show_field(name, x.field(name))

    print(f"\n=== REVIEW: {proposal.review.status.upper()} ===")
    for f in proposal.review.flags:
        print(f"    ⚠ {f.field}: {f.reason}")
    if not proposal.review.flags:
        print("    (no flags)")

    if proposal.conflicts:
        print("\n=== POTENTIAL CONFLICTS ===")
        for c in proposal.conflicts:
            print(f"    ⛔ {c.detail}")

    print(f"\nAuto-actionable without a human: {proposal.auto_actionable}")

    if args.approve:
        res = agent.commit(proposal, approved_by=args.approve, force=args.force)
        print(f"\n=== COMMIT ===\n    written={res.written}  ({res.reason})")
        if res.matter:
            print(f"    matter_id={res.matter['id']}")
    else:
        print("\n(no --approve given; nothing was written. This is the human-in-the-loop gate.)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
