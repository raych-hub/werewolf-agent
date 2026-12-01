"""Tests on real game states from AltruAgent (a 7-seat Testing match, 2026-11-26, and a practice
match against Reference Strong agents, 2026-11-28: the ``strong_*`` fixtures).

The fixtures in tests/fixtures/werewolf_platform/ are the platform's own state
payloads, anonymized (player names and ids replaced). They guard against any
change that breaks how the agent reads what the real platform sends.
"""

import json
import re
from pathlib import Path

import pytest

from altruagent import DecisionContext, GameState, SendMessage, TERMINATE_MESSAGING
from altruagent.runner import _validate_decision, _validate_message_decision

from agent.werewolf.memory import GameMemory, target_seat
from agent.werewolf.player import WerewolfAgent
from agent.werewolf.scoring import CREDIBLE, assess

FIXTURES = Path(__file__).parent / "fixtures" / "werewolf_platform"


def load(name):
    """A fixture as the GameState the runtime would hand the agent."""
    data = json.loads((FIXTURES / f"{name}.json").read_text())
    raw = data["raw"]
    table = len(raw["players"])
    actions = []
    for label in data["legal"]:
        seat = re.search(r"Player(\d+)", label)
        action_id = str(int(seat.group(1)) if seat else table)  # abstain is the id after the last seat
        actions.append({"action_id": action_id, "label": label, "input": {}})
    legal = {"state_version": raw.get("state_version", 0), "actions": actions}
    return GameState.from_mcp_state(raw, legal_actions=legal)


def context(state):
    return DecisionContext(session_id="fixture", tournament_id=None, game_type="werewolf", agent_id="a", seat_position=state.raw["your_position"])


ALL = sorted(p.stem for p in FIXTURES.glob("*.json"))


@pytest.mark.parametrize("name", ALL)
def test_every_real_state_parses_cleanly(name):
    state = load(name)
    m = GameMemory()
    m.update(state, context(state))
    header = re.search(r"alive (\d+)/(\d+)", state.observation)
    assert m.table_size == 7 == int(header.group(2))
    assert len(m.alive) == int(header.group(1))
    assert not m.parse_problems  # every display name maps to a seat
    assert m.role in ("wolf", "seer", "villager")
    assert m.my_seat == state.raw["your_position"]


@pytest.mark.parametrize("name", [n for n in ALL if not n.endswith("_discussion")])
def test_every_real_move_is_legal(name):
    state = load(name)
    decision = WerewolfAgent(log=False).choose_action(state, context(state))
    played = _validate_decision(decision, state.legal_actions)  # the runtime's own check
    assert played.action_id in {a.action_id for a in state.legal_actions}


def test_wolf_day2_reads_ally_and_deaths_and_never_votes_the_ally():
    state = load("wolf_day2_vote")
    agent = WerewolfAgent(log=False)
    decision = agent.choose_action(state, context(state))
    m = agent.memory
    assert m.role == "wolf" and m.my_seat == 6 and m.allies == {2}
    assert {s: (d.role, d.cause) for s, d in m.deaths.items()} == {0: ("villager", "vote"), 1: ("villager", "night_kill")}
    assert m.wolves_total == 2 and m.wolves_left == 2 and m.margin == 1
    assert m.votes[0].eliminated == 0 and m.votes[0].votes[6] == 0
    assert target_seat(decision.action) not in (2, None)  # not the ally, not abstain


def test_wolf_with_three_left_counts_the_endgame():
    state = load("wolf_day3_vote_three_left")
    agent = WerewolfAgent(log=False)
    decision = agent.choose_action(state, context(state))
    m = agent.memory
    assert m.alive == {3, 5, 6} and m.deaths[2].role == "wolf"
    assert m.wolves_left == 1 and m.margin == 1
    assert target_seat(decision.action) in (3, 5)


def test_wolf_night_kill_targets_a_living_non_wolf():
    state = load("wolf_day3_night_kill")
    decision = WerewolfAgent(log=False).choose_action(state, context(state))
    assert target_seat(decision.action) in {3, 4, 5}
    assert decision.reasoning_summary == "Night action."  # nothing private for spectators


def test_seer_day2_reads_both_results_and_votes():
    state = load("seer_day2_vote")
    agent = WerewolfAgent(log=False)
    decision = agent.choose_action(state, context(state))
    assert agent.memory.role == "seer" and agent.memory.seer_results == {0: "villager", 1: "villager"}
    assert target_seat(decision.action) is not None


def test_seer_checks_someone_new():
    state = load("seer_day3_check")
    agent = WerewolfAgent(log=False)
    decision = agent.choose_action(state, context(state))
    checked = target_seat(decision.action)
    assert checked not in agent.memory.seer_results and checked in agent.memory.alive


def test_real_discussion_is_read_and_answered_safely():
    state = load("villager_day2_discussion")
    agent = WerewolfAgent(log=False)
    decision = _validate_message_decision(agent.choose_message(state, context(state)))
    a = assess(agent.memory)
    assert a.talk.claims[4].results == {0: "villager", 1: "villager"}  # the real seer's claim
    assert a.claim_status[4] == CREDIBLE
    assert decision is TERMINATE_MESSAGING or isinstance(decision, SendMessage)
    if isinstance(decision, SendMessage):
        assert len(decision.content.split()) <= 40 and decision.recipients == []
        assert "Player4" not in decision.content or "seer" in decision.content.lower()


def test_strong_day1_villager_votes_instead_of_abstaining():
    """In this real game we abstained on day 1, a Reference Strong agent called it a wolf's stall, and we were
    voted out. A villager now votes on day 1."""
    state = load("strong_villager_day1_vote")
    decision = WerewolfAgent(log=False).choose_action(state, context(state))
    assert decision.action.label != "Abstain" and target_seat(decision.action) is not None


def test_strong_day1_opening_says_we_will_vote():
    state = load("strong_villager_day1_discussion")
    decision = _validate_message_decision(WerewolfAgent(log=False).choose_message(state, context(state)))
    assert isinstance(decision, SendMessage) and decision.recipients == []
    assert "abstain" not in decision.content.lower() and "I'm voting today" in decision.content


def test_blocked_chat_ends_turn_until_next_day(monkeypatch):
    state = load("strong_villager_day1_discussion")
    agent = WerewolfAgent(log=False, pauses=False)
    with monkeypatch.context() as patch:
        patch.setattr("agent.werewolf.player.leak_check", lambda *_: "blocked")
        assert agent.choose_message(state, context(state)) is TERMINATE_MESSAGING
    assert agent.choose_message(state, context(state)) is TERMINATE_MESSAGING
    assert not agent.errors
