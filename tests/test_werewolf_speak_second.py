"""Speak second (SPEAK_SECOND) and keep listening (KEEP_LISTENING).

Practice games against AltruAgent's reference agents (Nov 28) showed two things: our rules always opened the day's
discussion, and after one message we ended our turn, so later accusations ("they have been silent") went
unanswered. The platform refuses a chat once we end our turn, so both fixes wait inside our own turn.
"""

import pytest

from agent.werewolf import config
from agent.werewolf.memory import ChatRecord
from agent.werewolf.messages import Speech, leak_check, plan_message, record_sent
from agent.werewolf.player import WerewolfAgent
from agent.werewolf.scoring import assess

from tests.test_werewolf_platform_states import context, load
from tests.test_werewolf_strategy import memory, say


def _send(m, speech):
    a = assess(m)
    draft = plan_message(m, a, speech)
    assert draft is not None and leak_check(m, a, draft) is None, draft
    assert len(draft.text.split()) <= config.OUR_MAX_WORDS
    record_sent(m, speech, draft)
    return draft


# ------------------------------------------------------------------ speak second


@pytest.mark.parametrize("role", ["villager", "seer"])
def test_villager_and_seer_wait_before_opening_an_empty_table(role):
    m = memory(role=role, day=1, seer={6: "villager"} if role == "seer" else None)
    assert plan_message(m, assess(m), Speech()).pause == config.SPEAK_SECOND_PAUSE


def test_no_wait_once_someone_else_has_spoken():
    m = memory(day=1, messages=[say(3, "I suspect Player5 because they are quiet.", day=1)])
    assert plan_message(m, assess(m), Speech()).pause == 0


def test_wolves_also_wait_on_day_one_and_never_ask_the_seer_to_reveal():
    m = memory(role="wolf", allies={4}, day=1)
    draft = plan_message(m, assess(m), Speech())
    assert draft.pause == config.SPEAK_SECOND_PAUSE and "Seer" not in draft.text
    villager = memory(day=1)
    assert draft.text == plan_message(villager, assess(villager), Speech()).text  # a wolf sounds like a villager


def test_speak_second_off_restores_the_instant_opening(monkeypatch):
    monkeypatch.setattr(config, "SPEAK_SECOND", False)
    m = memory(day=1)
    assert plan_message(m, assess(m), Speech()).pause == 0


# -------------------------------------------------------------- keep listening


def test_with_nothing_to_answer_we_say_where_we_stand_once_then_end():
    m = memory(dead={1: ("villager", "vote", 1)}, votes=[(1, {7: 1, 3: 1, 5: 2, 4: 2, 6: 2, 8: 9}, 1)])
    speech = Speech()
    first = _send(m, speech)
    second = _send(m, speech)
    assert second.kind == "listen" and second.pause == config.LISTEN_PAUSE
    assert second.text == f"Still voting Player{first.target} unless someone gives me a better reason."
    assert plan_message(m, assess(m), speech) is None


def test_day_one_listening_line_names_no_one():
    m = memory(day=1)
    speech = Speech()
    _send(m, speech)
    line = _send(m, speech)
    assert line.kind == "listen" and "Player" not in line.text


def test_we_answer_a_silence_accusation_that_arrives_after_our_listening_line():
    """Game 7ce84b9b (Medium, day 2): four players accused us of being silent and we never answered."""
    m = memory(n=7, me=4, day=2, dead={0: ("villager", "vote", 1), 1: ("villager", "night_kill", 2)},
               votes=[(1, {0: 1, 1: 0, 2: 0, 3: 0, 4: 1, 5: 0, 6: 4}, 0)])
    speech = Speech()
    _send(m, speech)
    assert _send(m, speech).kind == "listen"
    m.messages.append(ChatRecord(50, 2, 5, [], "I suspect Player4 because they have been silent and switched their vote focus."))
    reply = _send(m, speech)
    assert reply.kind != "listen" and "Player5" in reply.text  # we answer the accuser by name
    m.messages.append(ChatRecord(51, 2, 3, [], "I suspect Player4 because their accusations seem unfounded."))
    assert plan_message(m, assess(m), speech) is None  # one answer a day; three public messages at most


def test_plain_defence_when_the_record_offers_nothing():
    m = memory(day=1)
    speech = Speech()
    _send(m, speech)
    m.messages.append(ChatRecord(50, 1, 5, [], "I suspect Player0 because they have been quiet."))
    reply = _send(m, speech)
    assert reply.kind == "defense" and reply.text.startswith("Player5, I've said where I stand")


def test_keep_listening_off_ends_the_turn_after_one_message(monkeypatch):
    monkeypatch.setattr(config, "KEEP_LISTENING", False)
    m = memory(day=1)
    speech = Speech()
    _send(m, speech)
    assert plan_message(m, assess(m), speech) is None


# --------------------------------------------------------- the pause itself


def test_the_agent_pauses_before_its_opening_line_on_the_real_platform_state(monkeypatch):
    slept = []
    monkeypatch.setattr("agent.werewolf.player.time.sleep", slept.append)
    state = load("strong_villager_day1_discussion")
    state.raw["messaging_seconds_left"] = 118
    agent = WerewolfAgent(log=False, pauses=True)
    agent.choose_message(state, context(state))
    others = any(m.sender != agent.memory.my_seat for m in agent.memory.messages if m.content.strip())
    assert slept == ([] if others else [config.SPEAK_SECOND_PAUSE])


def test_no_pause_and_no_listening_line_near_the_end_of_the_window(monkeypatch):
    slept = []
    monkeypatch.setattr("agent.werewolf.player.time.sleep", slept.append)
    state = load("strong_villager_day1_discussion")
    state.raw["messaging_seconds_left"] = config.PAUSE_MARGIN_SECONDS + 1
    agent = WerewolfAgent(log=False, pauses=True)
    agent.choose_message(state, context(state))  # opening line: at most 1 s of waiting
    assert all(s <= 1 for s in slept)
    from altruagent import TERMINATE_MESSAGING

    assert agent.choose_message(state, context(state)) is TERMINATE_MESSAGING  # no time to wait and be heard


# ------------------------------------------------- a wolf named by a seer claim


def _named_by_seer(**kw):
    """Game 5c710d1f (Medium, day 1): the real seer, Player3, names us (Player5) right after our opening line."""
    return memory(role="wolf", me=5, n=7, allies={6}, day=1, messages=[
        say(5, "No votes or deaths yet, so I'll back the first suspect someone gives a real reason for.", day=1),
        say(3, "I investigated Player5 and found they are a wolf.", day=1),
    ], **kw)


def test_wolf_named_by_a_seer_claim_disputes_it_without_voting_the_claimant():
    m = _named_by_seer()
    speech = Speech()
    speech.new_day(1)
    speech.public_sent, speech.first_seq = 1, 1
    a = assess(m)
    draft = plan_message(m, a, speech)
    assert draft.kind == "counter" and draft.target is None and leak_check(m, a, draft) is None
    assert draft.text.startswith("Player3's seer claim is unproven.") and "voting" not in draft.text
    assert len(draft.text.split()) <= config.OUR_MAX_WORDS


def test_wolf_named_by_a_seer_claim_calls_it_unproven_and_votes_the_claimant(monkeypatch):
    from agent.werewolf import policies

    monkeypatch.setattr(config, "WOLF_COUNTER_VOTES_CLAIMANT", True)
    from tests.test_werewolf_strategy import seat_of, votes_for

    m = _named_by_seer()
    speech = Speech()
    speech.new_day(1)
    speech.public_sent, speech.first_seq = 1, 1
    a = assess(m)
    draft = plan_message(m, a, speech)
    assert draft.kind == "counter" and draft.target == 3 and leak_check(m, a, draft) is None
    assert draft.text.startswith("Player3's seer claim is unproven.") and len(draft.text.split()) <= config.OUR_MAX_WORDS
    record_sent(m, speech, draft)
    assert seat_of(policies.choose_vote(m, votes_for([0, 1, 2, 3, 4]), said=speech.public_target)) == 3  # word = vote
    m.messages.append(ChatRecord(60, 1, 3, [], "I am the Seer: I investigated Player5 and they are a wolf."))
    later = plan_message(m, assess(m), speech)
    assert later is None or later.to == 6 or later.kind == "listen"  # the ally note, never a second defence
    if later is not None and later.to == 6:
        assert later.text == "Kill Player3 tonight."  # and the claimant is the night's kill


def test_the_counter_comes_first_even_before_our_opening_line():
    m = _named_by_seer()
    m.messages = m.messages[1:]  # the seer spoke before we did
    draft = plan_message(m, assess(m), Speech())
    assert draft.kind == "counter" and draft.pause == 0


def test_a_claim_that_clears_us_or_names_someone_else_gets_no_counter():
    m = memory(role="wolf", me=5, n=7, allies={6}, day=1, messages=[say(3, "I investigated Player2 and found they are a wolf.", day=1)])
    assert plan_message(m, assess(m), Speech()).kind != "counter"


def test_counter_off_keeps_the_old_answer(monkeypatch):
    monkeypatch.setattr(config, "WOLF_COUNTER_SEER_CLAIM", False)
    m = _named_by_seer()
    speech = Speech()
    speech.new_day(1)
    speech.public_sent, speech.first_seq = 1, 1
    assert plan_message(m, assess(m), speech).kind != "counter"


def test_never_more_than_the_platform_allows_in_one_window():
    m = memory(role="wolf", allies={4, 9}, dead={1: ("villager", "vote", 1)}, votes=[(1, {7: 1}, 1)])
    speech = Speech()
    speech.new_day(m.day)
    speech.public_sent, speech.told_allies = 3, {4, 9}
    assert plan_message(m, assess(m), speech) is None


@__import__("pytest").fixture(autouse=True)
def _tables_where_we_are_not_player0(monkeypatch):
    """These tests build a table with us as Player0 (the helper's default) and test the usual day-1 opening;
    Player0's own plan (day1.py, tests/test_werewolf_day1_plan.py) is switched off here."""
    from agent.werewolf import config

    monkeypatch.setattr(config, "DAY1_SEAT0_PLAN", False)


# These tests cover the day-1 talk without BLEND_IN_DAY1 (blend-in has its own tests in test_werewolf_blend_in.py).
pytestmark = pytest.mark.usefixtures("blend_off")
