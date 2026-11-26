"""Tests for werewolf_sim: the local copy of the platform's Werewolf rules."""

import random

from altruagent import SendMessage, TERMINATE_MESSAGING

from agent.werewolf import WerewolfAgent
from agent.werewolf.memory import GameMemory, target_seat
from werewolf_sim import bots
from werewolf_sim.engine import SEER, VILLAGER, WOLF, SimGame
from werewolf_sim.run import play


class Scripted:
    """Plays from a plan: {sub_phase: seat or callable(day) -> seat}; abstain = None."""

    def __init__(self, plan=None, say=None):
        self.plan = plan or {}
        self.say = say
        self.memory = GameMemory()
        self.states = []

    def choose_action(self, state, context):
        self.memory.update(state, context)
        self.states.append(state)
        want = self.plan.get(self.memory.sub_phase)
        if callable(want):
            want = want(self.memory.day)
        for action in state.legal_actions:
            if target_seat(action) == want:
                return action
        return state.legal_actions[0]

    def choose_message(self, state, context):
        self.memory.update(state, context)
        if self.say and not getattr(self, "_said", False):
            self._said = True
            return self.say
        return TERMINATE_MESSAGING


def game(roles, plans=None, says=None):
    plans, says = plans or {}, says or {}
    agents = [Scripted(plans.get(i), says.get(i)) for i in range(len(roles))]
    names = [f"N{i}" for i in range(len(roles))]
    return SimGame(agents, roles, names, seed=0), agents


ROLES_7 = [WOLF, WOLF, SEER, VILLAGER, VILLAGER, VILLAGER, VILLAGER]


def test_night_one_is_peaceful_and_split_wolves_kill_the_lower_seat():
    # Day votes all abstain, so only night kills happen; wolves 0 and 1 disagree.
    plans = {0: {"night_wolf": 5, "day_vote": None}, 1: {"night_wolf": 3, "day_vote": None}}
    plans.update({i: {"day_vote": None} for i in range(2, 7)})
    sim, _ = game(ROLES_7, plans)
    result = sim.play()
    first = result.deaths[0]
    assert first == {"day": 2, "player": "N3", "role": VILLAGER, "cause": "night_kill"}


def test_a_tied_vote_eliminates_nobody_and_three_such_days_hand_wolves_the_win():
    # Every day: Player5 gets 2 votes (0, 6), Player6 gets 2 votes (1, 5), the rest abstain.
    plans = {0: {"day_vote": 5, "night_wolf": 3}, 1: {"day_vote": 6, "night_wolf": 3}, 5: {"day_vote": 6}, 6: {"day_vote": 5}}
    plans.update({i: {"day_vote": None} for i in (2, 3, 4)})
    sim, _ = game(ROLES_7, plans)
    result = sim.play()
    assert [v["eliminated"] for v in result.vote_history] == [None, None, None]
    assert result.winner == WOLF and result.win_reason == "3 days without an elimination"


def test_most_votes_eliminates_and_parity_ends_the_game():
    # Day 1 Player4 is voted out, night 2 Player3 is killed, day 2 Player5 is voted
    # out: 2 wolves against 2 villagers is parity.
    victims = {1: 4, 2: 5}
    plans = {i: {"day_vote": lambda d: victims.get(d), "night_wolf": 3} for i in range(7)}
    sim, _ = game(ROLES_7, plans)
    result = sim.play()
    assert [v["eliminated"] for v in result.vote_history] == ["N4", "N5"]
    assert result.winner == WOLF and result.win_reason == "wolves reached parity"


def test_village_wins_when_every_wolf_is_dead():
    targets = {1: 0, 2: 1}
    plans = {i: {"day_vote": (lambda d: targets.get(d, 6)), "night_wolf": 3} for i in range(7)}
    plans[0] = {"day_vote": 1, "night_wolf": 3}
    sim, _ = game(ROLES_7, plans)
    result = sim.play()
    assert result.winner == VILLAGER and result.win_reason == "every wolf is dead"


def test_abstain_is_the_action_after_the_last_seat_and_labelled():
    roles = [WOLF] * 3 + [SEER] + [VILLAGER] * 8
    sim, agents = game(roles)
    sim.play()
    vote_state = next(s for s in agents[5].states if s.raw["game_state"]["phase"] == "day_vote")
    abstain = [a for a in vote_state.legal_actions if a.label == "Abstain"]
    assert len(abstain) == 1 and abstain[0].action_id == "12"
    assert "7" in {a.action_id for a in vote_state.legal_actions}  # Player7 is a real seat


def test_wolves_never_see_each_other_as_kill_targets_and_seer_learns_results():
    roles = [WOLF] * 3 + [SEER] + [VILLAGER] * 8
    sim, agents = game(roles, {3: {"night_seer": 0}})
    sim.play()
    for state in agents[0].states:
        if state.raw["game_state"]["phase"] == "night_wolf":
            assert {target_seat(a) for a in state.legal_actions}.isdisjoint({0, 1, 2})
    assert agents[3].memory.seer_results.get(0) == WOLF
    assert agents[0].memory.allies == {1, 2}


def test_chat_limits_and_private_messages():
    sim, agents = game(ROLES_7, says={0: SendMessage("kill Player4", [1]), 3: SendMessage("word " * 51)})
    result = sim.play()
    day1 = [m for m in result.transcript if m["day"] == 1]
    assert [m["sender"] for m in day1] == [0]  # seat 3's 51-word message was refused
    assert result.stats[3].refused_chats == ["TOO_MANY_WORDS"]
    assert any(c.content == "kill Player4" for c in agents[1].memory.messages)
    assert not any(c.content == "kill Player4" for c in agents[5].memory.messages)


def test_same_seed_same_games():
    a = play(lambda: WerewolfAgent(log=False), games=5, seed=3)
    b = play(lambda: WerewolfAgent(log=False), games=5, seed=3)
    assert [r.winner for r in a.results] == [r.winner for r in b.results]
    assert [(s.seat, s.role) for s in a.ours] == [(s.seat, s.role) for s in b.ours]


def test_our_agent_plays_whole_games_without_errors():
    report = play(lambda: WerewolfAgent(log=False), games=40, seed=11, our_seats=3)
    assert len(report.ours) == 120
    assert sum(len(r.errors) for r in report.ours) == 0
    assert {r.role for r in report.ours} == {VILLAGER, SEER, WOLF}


def test_every_bot_kind_plays_without_errors():
    for kind in bots.BOT_TYPES:
        report = play(lambda: bots.BOT_TYPES[kind](random.Random(0)), games=10, seed=5, our_seats=4)
        assert sum(len(r.errors) for r in report.ours) == 0, kind
