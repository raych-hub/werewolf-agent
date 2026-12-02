"""Shared test setup: no real-time waits (speak second, keep listening) in tests, and our fixed lines in their
original wording so tests can match exact text (tests/test_werewolf_varied_lines.py turns VARY_LINES on)."""

import os

import pytest

os.environ["WEREWOLF_PAUSES"] = "0"


@pytest.fixture(autouse=True)
def _original_wording(monkeypatch):
    monkeypatch.setattr("agent.werewolf.config.VARY_LINES", False)


@pytest.fixture
def blend_off(monkeypatch):
    """Turn off BLEND_IN_DAY1 (on by default) for tests of the day-1 talk underneath it."""
    from agent.werewolf import config

    monkeypatch.setattr(config, "BLEND_IN_DAY1", False)
