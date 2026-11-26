"""Tests for agent/werewolf/player.py (build step 1: skeleton and safety net)."""

import json

import pytest

from altruagent import DecisionContext, TERMINATE_MESSAGING, WithReasoning
from altruagent.runner import _validate_decision, _validate_message_decision

from agent.werewolf import create_agent, policies
from agent.werewolf.player import WerewolfAgent
from tests.test_werewolf_memory import GAME_STATE, WOLF_OBS, make_state

CTX = DecisionContext(session_id="s1", tournament_id=None, game_type="werewolf", agent_id="a4", seat_position=4)
VOTE_ACTIONS = [(0, "Vote to eliminate Player0"), (2, "Vote to eliminate Player2"), (3, "Vote to eliminate Player3"), (12, "Abstain")]


def test_create_agent_gives_a_fresh_agent_each_game():
    assert isinstance(create_agent(), WerewolfAgent)
    assert create_agent() is not create_agent()


def test_vote_is_legal_never_abstains_and_spares_fellow_wolves(tmp_path, monkeypatch):
    monkeypatch.setattr("agent.werewolf.config.LOG_DIR", str(tmp_path))
    agent = WerewolfAgent()
    state = make_state(WOLF_OBS, game_state=GAME_STATE, actions=[(2, "Vote to eliminate Player2"), (12, "Abstain"), (3, "Vote to eliminate Player3")])
    decision = agent.choose_action(state, CTX)
    assert isinstance(decision, WithReasoning)
    played = _validate_decision(decision, state.legal_actions)  # the runtime's own check
    assert played.action_id == "3"  # not the ally (2), not abstain (12)


def test_public_reasoning_never_reveals_private_information():
    agent = WerewolfAgent(log=False)
    for phase, label in (("night_wolf", "Kill"), ("night_seer", "Investigate"), ("day_vote", "Vote to eliminate")):
        gs = dict(GAME_STATE, phase=phase)
        state = make_state(WOLF_OBS, game_state=gs, actions=[(3, f"{label} Player3")])
        summary = agent.choose_action(state, CTX).reasoning_summary.lower()
        for secret in ("wolf", "seer", "player", "ally"):
            assert secret not in summary


def test_a_crash_in_a_policy_falls_back_instead_of_raising(monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("bug")

    monkeypatch.setattr(policies, "choose_vote", broken)
    agent = WerewolfAgent(log=False)
    state = make_state(WOLF_OBS, game_state=GAME_STATE, actions=VOTE_ACTIONS)
    played = _validate_decision(agent.choose_action(state, CTX), state.legal_actions)
    assert played.action_id == "0"
    assert agent.errors and "bug" in agent.errors[0]


def test_an_illegal_policy_answer_falls_back(monkeypatch):
    monkeypatch.setattr(policies, "choose_vote", lambda *a, **k: "not an action")
    agent = WerewolfAgent(log=False)
    state = make_state(WOLF_OBS, game_state=GAME_STATE, actions=VOTE_ACTIONS)
    _validate_decision(agent.choose_action(state, CTX), state.legal_actions)
    assert agent.errors


def test_a_broken_state_still_gets_a_legal_move():
    agent = WerewolfAgent(log=False)
    state = make_state("garbage", game_state={"alive": "not a list", "dead": [{"oops": 1}]}, actions=VOTE_ACTIONS)
    _validate_decision(agent.choose_action(state, CTX), state.legal_actions)


def test_refuses_other_games_loudly():
    agent = WerewolfAgent(log=False)
    state = make_state(WOLF_OBS, actions=VOTE_ACTIONS)
    pokemon = DecisionContext(session_id="p", tournament_id=None, game_type="pokemon_vgc_doubles_draft", agent_id="a")
    with pytest.raises(RuntimeError, match="Werewolf agent"):
        agent.choose_action(state, pokemon)


def test_discussion_returns_a_valid_decision_and_ends_after_its_budget():
    agent = WerewolfAgent(log=False)
    state = make_state(WOLF_OBS, game_state=GAME_STATE, phase="messaging")
    decisions = [_validate_message_decision(agent.choose_message(state, CTX)) for _ in range(6)]
    assert decisions[-1] is TERMINATE_MESSAGING
    public = [d for d in decisions if d is not TERMINATE_MESSAGING and not d.recipients]
    assert 1 <= len(public) <= 2


def test_a_crash_while_planning_a_message_ends_the_turn(monkeypatch):
    monkeypatch.setattr("agent.werewolf.player.plan_message", lambda *a: 1 / 0)
    agent = WerewolfAgent(log=False)
    state = make_state(WOLF_OBS, game_state=GAME_STATE, phase="messaging")
    assert agent.choose_message(state, CTX) is TERMINATE_MESSAGING
    assert agent.errors


def test_writes_one_log_file_per_game_and_seat(tmp_path, monkeypatch):
    monkeypatch.setattr("agent.werewolf.config.LOG_DIR", str(tmp_path))
    agent = WerewolfAgent(log=True)
    agent.choose_action(make_state(WOLF_OBS, game_state=GAME_STATE, actions=VOTE_ACTIONS), CTX)
    agent.choose_message(make_state(WOLF_OBS, game_state=GAME_STATE, phase="messaging"), CTX)
    lines = (tmp_path / "s1-seat4.jsonl").read_text().splitlines()
    kinds = [json.loads(line)["kind"] for line in lines]
    assert kinds == ["action", "message"]
