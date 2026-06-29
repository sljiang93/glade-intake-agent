"""Test fixtures: force offline mode and isolate each test's data dir."""
import os

import pytest


@pytest.fixture(autouse=True)
def isolated_env(tmp_path, monkeypatch):
    # Never hit a real LLM in tests; never touch the real data dir.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("INTAKE_DATA_DIR", str(tmp_path))
    yield
