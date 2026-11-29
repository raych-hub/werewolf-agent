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


def test_wolves_keep_their_own_timing():
    m = memory(role="wolf", allies={4}, day=1)
    assert plan_message(m, assess(m), Speech()).pause == 0


def test_speak_second_off_restores_the_instant_opening(monkeypatch):
    monkeypatch.setattr(config, "SPEAK_SECOND", False)
    m = memory(day=1)
    assert plan_message(m, assess(m), Speech()).pause == 0


# -------------------------------------------------------------- keep listening


def test_with_nothing_to_answer_we_say_where_we_stand_once_then_end():
    m = memory(dead={1: ("villager", "vote", 1)}, votes=[(1, {7: 1, 3: 1, 5: 2}, 1)])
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
