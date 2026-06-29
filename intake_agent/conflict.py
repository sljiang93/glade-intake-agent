"""Lightweight conflict-of-interest check.

A real firm runs this against its full client/matter history with fuzzy matching
and adverse-party graphs. Here we do the core idea: does the new matter's
opposing party (or client) match anyone the firm already represents? A hit is a
*potential* conflict for a human to clear — never an automated block on the
client, but always surfaced.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from .schema import IntakeExtraction


@dataclass
class Conflict:
    kind: str          # "opposing_party_is_existing_client" | "duplicate_client"
    detail: str


def _norm(s: str) -> str:
    return " ".join(s.lower().split())


def check_conflicts(x: IntakeExtraction, existing_clients: List[dict]) -> List[Conflict]:
    hits: List[Conflict] = []
    names = {_norm(c["name"]) for c in existing_clients}

    opp = x.opposing_party.value
    if opp and _norm(opp) in names:
        hits.append(Conflict(
            "opposing_party_is_existing_client",
            f"Opposing party '{opp}' is already a client of the firm — adverse representation risk.",
        ))

    client = x.client_name.value
    if client and _norm(client) in names:
        hits.append(Conflict(
            "duplicate_client",
            f"'{client}' already exists as a client — confirm this is the same person/matter.",
        ))
    return hits
