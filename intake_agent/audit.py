"""Append-only audit log.

Every consequential step writes one line: what was extracted, what was flagged,
what conflicts were found, who approved, and what was written. In a regulated /
legal-trust setting this trail is the difference between "the agent did something"
and "we can show exactly what the agent did and who signed off."
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def _log_path() -> Path:
    # Resolved per call so INTAKE_DATA_DIR can change after import (tests, multi-tenant).
    return Path(os.environ.get("INTAKE_DATA_DIR", "data")) / "audit.jsonl"


def record(event: str, **fields) -> dict:
    entry = {"ts": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    log = _log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    return entry
