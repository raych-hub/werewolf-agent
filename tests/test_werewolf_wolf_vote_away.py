"""The wolf keeps its day vote and night kill apart (practice games, Nov 30: villagers caught our wolf with "On day 1
they voted for Player6, who was a seer"), the vote-history simulator bot that makes that case, and a fair role deal."""

import random
from collections import Counter

from agent.werewolf import config, policies
from agent.werewolf.scoring import assess
from werewolf_sim import bots
from werewolf_sim.engine import WOLF
from werewolf_sim.run import deal_roles

from tests.test_werewolf_strategy_fixes import kills_for, memory, say, seat_of, votes_for


def test_planned_kills_reads_only_private_wolf_messages_from_today():
    m = memory(role="wolf", me=0, allies={9}, day=2, messages=[
        say(9, "Kill Player5 tonight.", to=(0,)),
        say(0, "Kill Player5 tonight.", to=(9,)),
        say(3, "Kill Player4 tonight.", to=(0,)),  # not a wolf: a fishing attempt
        say(9, "Kill Player6 tonight."),  # public: not a plan
        say(9, "Kill Player7 tonight.", day=1, to=(0,)),  # yesterday's plan
    ])
    assert policies.planned_kills(m) == {5}
    assert policies.planned_kills(memory(role="villager", messages=[say(9, "Kill Player5 tonight.", to=(0,))])) == set()


def test_wolf_never_votes_for_tonights_planned_victim():
    for target in range(1, 9):
        m = memory(role="wolf", me=0, allies={9}, day=2, messages=[say(9, f"Kill Player{target} tonight.", to=(0,))])
        vote = seat_of(policies.choose_vote(m, votes_for(sorted(m.alive - {0}))))
        assert vote != target and vote != 9


def test_wolf_without_a_plan_kills_someone_no_wolf_voted_for():
    votes = [(1, {0: 5, 9: 6, 1: 2, 2: 3, 3: 2, 4: 2}, 2)]
    m = memory(role="wolf", me=0, allies={9}, day=2, votes=votes, dead={2: ("villager", "vote", 1)})
    m.sub_phase = "night_wolf"
    seats = sorted(m.alive - {0, 9})
    assert policies.wolf_kill_target(m, assess(m), seats) not in {5, 6}
    assert seat_of(policies.choose_kill(m, kills_for(seats))) not in {5, 6}


def test_an_agreed_plan_still_wins_over_avoiding_our_vote():
    votes = [(1, {0: 5, 9: 6}, None)]
    m = memory(role="wolf", me=0, allies={9}, day=2, votes=votes)
    seats = sorted(m.alive - {0, 9})
    assert policies.wolf_kill_target(m, assess(m), seats, plan=5) == 5


def test_switch_off_restores_the_old_behaviour(monkeypatch):
    monkeypatch.setattr(config, "WOLF_VOTE_AWAY_FROM_KILL", False)
    m = memory(role="wolf", me=0, allies={9}, day=2, messages=[say(9, "Kill Player5 tonight.", to=(0,))])
    seats = sorted(m.alive - {0})
    assert 5 in policies.wolf_ranked_targets(m, assess(m), seats)


def test_vote_history_bot_votes_for_whoever_voted_the_night_killed_seer():
    m = memory(role="villager", me=0, n=7, day=2, votes=[(1, {1: 2, 3: 5, 4: 2, 5: 2, 6: 2}, 2)],
               dead={2: ("villager", "vote", 1), 5: ("seer", "night_kill", 2)})
    bot = bots.VoteHistoryBot(random.Random(0))
    bot.memory = m
    assert seat_of(bot.vote(votes_for(sorted(m.alive - {0}), abstain=7))) == 3
    assert "On day 1 they voted for Player5, who was a seer" in bot.message(0).content
    assert bot.message(1) is None


def test_vote_history_bot_as_a_wolf_plays_like_the_starter():
    m = memory(role="wolf", me=0, n=7, allies={3}, day=2, votes=[(1, {3: 5, 1: 2}, None)], dead={5: ("seer", "night_kill", 2)})
    bot = bots.VoteHistoryBot(random.Random(0))
    bot.memory = m
    assert bot._case() is None
    assert seat_of(bot.vote(votes_for(sorted(m.alive - {0}), abstain=7))) != 3


def test_classmates_preset_fills_a_seven_seat_table_mostly_with_vote_history_bots():
    assert Counter(bots.CLASSMATE_MIX[:6]) == Counter({"vote_history": 4, "starter": 1, "liar": 1})
    assert all(kind in bots.BOT_TYPES for kind in bots.CLASSMATE_MIX)


def test_role_deal_puts_wolves_evenly_on_every_seat():
    for players, wolves in ((7, 2), (12, 3)):
        counts = Counter()
        games = 6000
        for game in range(games):
            roles = deal_roles(players, wolves, 1, random.Random(game))
            counts.update(i for i, r in enumerate(roles) if r == WOLF)
        expected = games * wolves / players
        assert all(abs(counts[i] - expected) < 0.08 * expected for i in range(players))
