"""Tests for agent/werewolf/memory.py (build step 2: state parser and GameMemory)."""

from types import SimpleNamespace

from altruagent import GameState

from agent.werewolf.memory import GameMemory, abstain_action, target_seat

NAMES = [f"Team{i} (Official)" for i in range(12)]


def make_state(observation, *, game_state=None, messages=(), actions=(), seat=4, phase="moving"):
    raw = {
        "session_id": "s1",
        "game_type": "werewolf",
        "phase": phase,
        "your_position": seat,
        "players": [{"position": i, "name": n, "agent_id": f"a{i}"} for i, n in enumerate(NAMES)],
        "observation": observation,
        "new_messages": list(messages),
    }
    if game_state is not None:
        raw["game_state"] = game_state
    legal = {"state_version": 1, "actions": [{"action_id": str(a), "label": label, "input": {}} for a, label in actions]}
    return GameState.from_mcp_state(raw, legal_actions=legal)


WOLF_OBS = """=== Werewolf ===
Your role: WOLF
Your fellow wolves: Player2, Player9
Day 2 | phase day_vote | alive 10/12"""

GAME_STATE = {
    "day": 2,
    "phase": "day_vote",
    "alive": [n for i, n in enumerate(NAMES) if i not in (1, 7)],
    "dead": [
        {"day": 1, "player": NAMES[1], "role": "villager", "cause": "vote"},
        {"day": 2, "player": NAMES[7], "role": "seer", "cause": "night_kill"},
    ],
    "vote_history": [
        {"day": 1, "votes": {NAMES[0]: NAMES[1], NAMES[3]: NAMES[1], NAMES[4]: "abstain", NAMES[5]: NAMES[6]}, "eliminated": NAMES[1]}
    ],
    "winner": None,
}


def test_reads_role_allies_and_public_record_by_seat():
    m = GameMemory()
    m.update(make_state(WOLF_OBS, game_state=GAME_STATE))
    assert m.my_seat == 4 and m.table_size == 12
    assert m.role == "wolf" and m.allies == {2, 9}
    assert m.day == 2 and m.sub_phase == "day_vote"
    assert m.alive == set(range(12)) - {1, 7}
    assert m.deaths[7].role == "seer" and m.deaths[7].cause == "night_kill"
    vote = m.votes[0]
    assert vote.votes == {0: 1, 3: 1, 4: None, 5: 6} and vote.eliminated == 1
    assert not m.parse_problems


def test_counts_wolves_and_margin_at_twelve_players():
    m = GameMemory()
    m.update(make_state(WOLF_OBS, game_state=GAME_STATE))
    assert m.wolves_total == 3 and m.wolves_left == 3
    assert m.villagers_left == 7  # 10 alive - 3 wolves
    assert m.margin == 4
    assert m.known_role(2) == "wolf" and m.known_role(1) == "villager" and m.known_role(5) is None


def test_reads_seer_results_and_empty_investigations():
    m = GameMemory()
    m.update(make_state("=== Werewolf ===\nYour role: SEER\nYou have not investigated anyone yet.\nDay 1 | phase night_seer | alive 12/12"))
    assert m.role == "seer" and m.seer_results == {}
    m.update(make_state("=== Werewolf ===\nYour role: SEER\nYour investigations: Player0 is wolf, Player5 is villager\nDay 2 | phase day_vote | alive 11/12"))
    assert m.seer_results == {0: "wolf", 5: "villager"}
    assert m.known_role(0) == "wolf"


def test_falls_back_to_observation_text_without_game_state():
    obs = WOLF_OBS + "\nLiving: Player0, Player2, Player3, Player4\nDead:\n  day 1: Player1 was villager (eliminated by vote)\n  day 2: Player7 was seer (killed at night)"
    m = GameMemory()
    m.update(make_state(obs))
    assert m.alive == {0, 2, 3, 4}
    assert m.deaths[1].cause == "vote" and m.deaths[7].cause == "night_kill"


def test_keeps_messages_after_the_window_closes():
    m = GameMemory()
    m.update(make_state(WOLF_OBS, game_state=GAME_STATE, phase="messaging", messages=[
        {"seq": 1, "sender": 3, "recipients": [], "content": "Player5 voted oddly.", "type": "chat"},
        {"seq": 2, "sender": 3, "recipients": [], "content": "", "type": "terminate"},
    ]))
    # Same message again (the runtime resends the whole window), then the vote with no messages.
    m.update(make_state(WOLF_OBS, game_state=GAME_STATE, phase="messaging", messages=[
        {"seq": 1, "sender": 3, "recipients": [], "content": "Player5 voted oddly.", "type": "chat"},
    ]))
    m.update(make_state(WOLF_OBS, game_state=GAME_STATE))
    assert [(c.seq, c.sender, c.day) for c in m.messages] == [(1, 3, 2)]
    assert len(m.messages_today()) == 1


def test_no_elimination_streak_resets_on_elimination_and_resign():
    gs = dict(GAME_STATE)
    gs["vote_history"] = [
        {"day": 1, "votes": {}, "eliminated": NAMES[1]},
        {"day": 2, "votes": {}, "eliminated": None},
        {"day": 3, "votes": {}, "eliminated": None},
    ]
    m = GameMemory()
    m.update(make_state(WOLF_OBS, game_state=gs))
    assert m.no_elimination_streak == 2
    gs["dead"] = GAME_STATE["dead"] + [{"day": 3, "player": NAMES[8], "role": "villager", "cause": "resigned"}]
    m = GameMemory()
    m.update(make_state(WOLF_OBS, game_state=gs))
    assert m.no_elimination_streak == 0


def test_unknown_names_are_reported_not_fatal():
    gs = dict(GAME_STATE)
    gs["dead"] = [{"day": 1, "player": "Somebody Else", "role": "villager", "cause": "vote"}]
    m = GameMemory()
    m.update(make_state(WOLF_OBS, game_state=gs))
    assert "unknown player name 'Somebody Else'" in m.parse_problems


def test_abstain_is_found_by_label_not_number():
    state = make_state(WOLF_OBS, game_state=GAME_STATE, actions=[(7, "Vote to eliminate Player7"), (12, "Abstain")])
    seven, abstain = state.legal_actions
    assert target_seat(seven) == 7  # at 12 players, 7 is a real seat
    assert target_seat(abstain) is None
    assert abstain_action(state.legal_actions) is abstain


def test_context_seat_is_used_when_state_has_none():
    m = GameMemory()
    state = make_state(WOLF_OBS, game_state=GAME_STATE)
    state.raw.pop("your_position")
    m.update(state, SimpleNamespace(seat_position=6))
    assert m.my_seat == 6
