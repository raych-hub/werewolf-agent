"""VARY_LINES: our fixed lines have a few wordings, picked per game (practice, Nov 29: a Strong agent quoted our
word-for-word opening back at us)."""

import re

import pytest

from agent.werewolf import config
from agent.werewolf.memory import ChatRecord
from agent.werewolf.messages import _LINES, Speech, _line, leak_check, plan_message, record_sent
from agent.werewolf.scoring import assess

from tests.test_werewolf_strategy import memory

FIELDS = {"t": "Player3", "to": "Player5, ", "stance": "I'm voting Player3", "Stance": "I'm voting Player3", "c": "Player3"}


@pytest.fixture(autouse=True)
def _vary(monkeypatch):
    monkeypatch.setattr(config, "VARY_LINES", True)


@pytest.mark.parametrize("key", sorted(_LINES))
def test_every_wording_is_short_and_reveals_nothing(key):
    original, variants = _LINES[key]
    for text in [original, *variants]:
        filled = text.format(**FIELDS)
        assert len(filled.split()) <= config.OUR_MAX_WORDS
        assert "Seer, " not in filled and not re.search(r"\b(?:partner|ally|allies|team)\b", filled, re.I)


def _opening(salt, role="villager", **kw):
    m = memory(role=role, day=1, **kw)
    m.salt = salt
    return plan_message(m, assess(m), Speech())


def test_the_opening_changes_between_games_but_not_within_one():
    texts = {_opening(f"game-{i}").text for i in range(40)}
    assert len(texts) == len(_LINES["open_day1"][1])
    assert _opening("game-7").text == _opening("game-7").text
    assert all("first suspect" not in t and "Seer" not in t and len(t.split()) <= 15 for t in texts)


def test_a_wolf_and_a_villager_in_the_same_game_open_alike():
    wolf = _opening("game-3", role="wolf", allies={4})
    villager = _opening("game-3")
    assert wolf.text == villager.text
    m = memory(role="wolf", allies={4}, day=1)
    m.salt = "game-3"
    assert leak_check(m, assess(m), wolf) is None


def test_varied_defence_still_names_the_accuser_and_starts_with_a_capital():
    for i in range(20):
        m = memory(day=1)
        m.salt = f"g{i}"
        speech = Speech()
        record_sent(m, speech, plan_message(m, assess(m), speech))
        m.messages.append(ChatRecord(50, 1, 5, [], "I suspect Player0 because they have been quiet."))
        reply = plan_message(m, assess(m), speech)
        assert reply.kind == "defense" and reply.text.startswith("Player5, ") and len(reply.text.split()) <= config.OUR_MAX_WORDS


def test_switch_off_gives_the_original_wording(monkeypatch):
    monkeypatch.setattr(config, "VARY_LINES", False)
    m = memory(day=1)
    m.salt = "anything"
    assert _line(m, "open_day1") == _LINES["open_day1"][0]


@__import__("pytest").fixture(autouse=True)
def _tables_where_we_are_not_player0(monkeypatch):
    """These tests build a table with us as Player0 (the helper's default) and test the usual day-1 opening;
    Player0's own plan (day1.py, tests/test_werewolf_day1_plan.py) is switched off here."""
    from agent.werewolf import config

    monkeypatch.setattr(config, "DAY1_SEAT0_PLAN", False)


# These tests cover the day-1 talk without BLEND_IN_DAY1 (blend-in has its own tests in test_werewolf_blend_in.py).
pytestmark = pytest.mark.usefixtures("blend_off")
