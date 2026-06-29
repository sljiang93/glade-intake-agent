"""Mock practice-management client.

In production this is the real Clio integration (OAuth 2.0, the Clio Manage API,
webhooks). I've built the actual Clio integration before, so this mock stands in
for that surface deliberately: same shape (list_clients, create_matter), local
JSON store instead of a network call, so the agent logic can be exercised and
tested without credentials.

create_matter is idempotent on (client_email, practice_area, description): the
same proposed matter won't create a duplicate if a retry happens.
"""
from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import List

from .schema import Matter


def _store_path() -> Path:
    # Resolved per call so INTAKE_DATA_DIR can change after import (tests, multi-tenant).
    return Path(os.environ.get("INTAKE_DATA_DIR", "data")) / "clio_store.json"


def _load() -> dict:
    store = _store_path()
    if store.exists():
        return json.loads(store.read_text())
    return {"clients": list(_SEED_CLIENTS), "matters": []}


def _save(state: dict) -> None:
    store = _store_path()
    store.parent.mkdir(parents=True, exist_ok=True)
    store.write_text(json.dumps(state, indent=2))


# A couple of existing clients so the conflict check has something to hit.
_SEED_CLIENTS = [
    {"name": "Acme Property Holdings", "email": "legal@acmeproperty.example"},
    {"name": "Jordan Reyes", "email": "jordan.reyes@example.com"},
]


class MockClioClient:
    def __init__(self):
        self.state = _load()

    def list_clients(self) -> List[dict]:
        return self.state["clients"]

    def _dedupe_key(self, m: Matter) -> str:
        return f"{m.client_email}|{m.practice_area}|{m.description[:60]}".lower()

    def create_matter(self, m: Matter) -> dict:
        key = self._dedupe_key(m)
        for existing in self.state["matters"]:
            if existing["_key"] == key:
                return existing  # idempotent: return the already-created matter
        record = {"id": f"matter_{uuid.uuid4().hex[:8]}", "_key": key, **m.model_dump()}
        # ensure the client exists (create-if-missing, like the real flow)
        if not any(c["email"].lower() == m.client_email.lower() for c in self.state["clients"]):
            self.state["clients"].append({"name": m.client_name, "email": m.client_email})
        self.state["matters"].append(record)
        _save(self.state)
        return record
