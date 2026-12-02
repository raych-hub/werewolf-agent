"""Day 1: non-wolves vote and say so (ABSTAIN_ON_DAY1 off; abstaining got us voted out against Strong
reference agents); with the switch on, talk is not evidence and a villager abstains and says so. The seer's
claim text avoids "Night N"."""

import pytest

from agent.werewolf import policies
from agent.werewolf.messages import Speech, plan_message
from agent.werewolf.scoring import assess

from tests.test_werewolf_strategy import memory, say, seat_of, votes_for


@pytest.fixture
def day1_abstain_on(monkeypatch):
    monkeypatch.setattr("agent.werewolf.config.ABSTAIN_ON_DAY1", True)


@pytest.mark.parametrize("role", ["villager", "seer"])
def test_day_one_non_wolves_vote_and_never_talk_about_abstaining(role):
    m = memory(role=role, day=1, seer={6: "villager"} if role == "seer" else None)
    assert policies.choose_vote(m, votes_for([1, 3, 5])).label != "Abstain"
    draft = plan_message(m, assess(m), Speech())
    assert draft is not None and "abstain" not in draft.text.lower() and "Seer" not in draft.text
    assert "I'm voting today" in draft.text


def test_day_one_backs_the_seat_the_table_names():
    m = memory(messages=[say(4, "Player3 is suspicious, vote Player3."), say(5, "I agree, vote Player3.")])
    assert seat_of(policies.choose_vote(m, votes_for([1, 3, 5]))) == 3


def test_day_one_table_pile_on_is_not_evidence_when_day1_abstain_is_on(day1_abstain_on):
    m = memory(messages=[say(4, "Player3 is suspicious, vote Player3."), say(5, "I agree, vote Player3.")])
    assert policies.choose_vote(m, votes_for([1, 3, 5])).label == "Abstain"


def test_day_one_trusted_wolf_result_still_gets_a_vote():
    m = memory(messages=[say(4, "I am the seer. Player9 is a wolf.")])
    assert seat_of(policies.choose_vote(m, votes_for([1, 3, 9]))) == 9


def test_seer_never_asks_the_seer_to_reveal_on_day_one(day1_abstain_on):
    m = memory(role="seer", seer={6: "villager"})
    draft = plan_message(m, assess(m), Speech())
    assert draft is not None and "Seer" not in draft.text and "abstain" in draft.text


def test_wolf_keeps_the_ordinary_day_one_line_and_still_votes():
    m = memory(role="wolf", allies={4, 7})
    draft = plan_message(m, assess(m), Speech())
    assert draft is not None and "abstain" not in draft.text
    assert policies.choose_vote(m, votes_for([1, 3, 4, 7])).label != "Abstain"


def test_claim_text_does_not_say_night():
    m = memory(role="seer", day=2, seer={6: "villager", 10: "wolf"})
    draft = plan_message(m, assess(m), Speech())
    assert draft is not None and "Night" not in draft.text and "Player10 is a WOLF" in draft.text


def test_villager_asks_the_seer_to_share_from_day_two_when_nobody_has_claimed():
    m = memory(day=2, dead={11: ("villager", "night_kill", 2)})
    draft = plan_message(m, assess(m), Speech())
    assert draft is not None and "Seer, if you have a result, share it now." in draft.text
    assert len(draft.text.split()) <= 40


def test_no_ask_on_day_one_from_the_seer_from_wolves_or_once_someone_has_claimed():
    day1 = memory(day=1)
    assert "Seer," not in plan_message(day1, assess(day1), Speech()).text
    seer = memory(role="seer", day=2, seer={6: "villager"}, dead={11: ("villager", "night_kill", 2)})
    assert "share it now" not in plan_message(seer, assess(seer), Speech()).text
    wolf = memory(role="wolf", allies={4, 7}, day=2, dead={11: ("villager", "night_kill", 2)})
    assert "share it now" not in plan_message(wolf, assess(wolf), Speech()).text
    claimed = memory(day=2, dead={11: ("villager", "night_kill", 2)}, messages=[say(3, "I am the seer. Player9 is a wolf.")])
    assert "share it now" not in plan_message(claimed, assess(claimed), Speech()).text


@__import__("pytest").fixture(autouse=True)
def _tables_where_we_are_not_player0(monkeypatch):
    """These tests build a table with us as Player0 (the helper's default) and test the usual day-1 opening;
    Player0's own plan (day1.py, tests/test_werewolf_day1_plan.py) is switched off here."""
    from agent.werewolf import config

    monkeypatch.setattr(config, "DAY1_SEAT0_PLAN", False)


# These tests cover the day-1 talk without BLEND_IN_DAY1 (blend-in has its own tests in test_werewolf_blend_in.py).
pytestmark = pytest.mark.usefixtures("blend_off")
