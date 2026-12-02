"""The day-1 plan (agent/werewolf/day1.py): follow the table's placeholder vote, and as Player0 speak first."""

import pytest

from agent.werewolf import config, day1, policies
from agent.werewolf.messages import Speech, leak_check, plan_message
from agent.werewolf.scoring import assess

from tests.test_werewolf_strategy import memory, say, seat_of, votes_for

PLACEHOLDER = "I have no info yet; I will vote for Player0 as a placeholder."


def day1_table(me=3, role="villager", n=7, allies=(), extra=(), **kw):
    msgs = [say(4, PLACEHOLDER, day=1), say(5, "I'd vote for Player0, no reads on anyone.", day=1), *extra]
    return memory(role=role, me=me, n=n, day=1, allies=allies, messages=msgs, **kw)


# ------------------------------------------------------------------ what the table says


def test_placeholder_votes_count_in_full_one_per_player_and_only_other_players_today():
    m = memory(me=3, n=7, day=1, messages=[
        say(4, "Maybe Player2, not sure.", day=1),
        say(4, PLACEHOLDER, day=1),                         # 4's latest statement counts
        say(5, "I'll vote Player0 as a random guess.", day=1),
        say(3, "I'm voting Player6.", day=1),               # ours: not the table's
        say(6, "Vote Player1.", day=1, to=(3,)),            # private
        say(2, "Player1 should be eliminated.", day=0),     # another day
    ])
    assert dict(day1.stated_votes(m)) == {0: 2}


@pytest.mark.parametrize(
    "extra, seats, expected",
    [
        ((), [0, 1, 2, 4, 5, 6], 0),                                          # two say Player0
        ((say(6, "I'll vote Player1.", day=1),), [0, 1, 2, 4, 5, 6], 0),     # one vote elsewhere doesn't change it
        ((say(6, "I'll vote Player1.", day=1), say(2, "Voting Player1.", day=1)), [0, 1, 2, 4, 5, 6], None),  # 2 v 2: split
        ((), [1, 2, 4, 5, 6], None),                                          # Player0 is not a candidate
    ],
)
def test_crowd_target(extra, seats, expected):
    assert day1.crowd_target(day1_table(extra=extra), seats) == expected


def test_one_voice_is_not_a_crowd_and_later_days_have_none():
    one = memory(me=3, n=7, day=1, messages=[say(4, PLACEHOLDER, day=1)])
    assert day1.crowd_target(one, [0, 1, 2, 4]) is None
    later = memory(me=3, n=7, day=2, dead={0: ("villager", "vote", 1)}, messages=[say(4, "Vote Player1.", day=2), say(5, "Voting Player1.", day=2)])
    assert day1.crowd_target(later, [1, 2, 4]) is None


# ------------------------------------------------------------------ our vote


@pytest.mark.parametrize("role", ["villager", "seer"])
def test_with_no_evidence_we_vote_the_seat_the_table_said(role):
    m = day1_table(role=role)
    assert seat_of(policies.choose_vote(m, votes_for([0, 1, 2, 4, 5, 6]))) == 0


def test_a_trusted_wolf_result_still_comes_first():
    m = day1_table(role="seer", seer={5: "wolf"})
    assert seat_of(policies.choose_vote(m, votes_for([0, 1, 2, 4, 5, 6]))) == 5


def test_what_we_said_still_wins_over_the_crowd():
    m = day1_table()
    assert seat_of(policies.choose_vote(m, votes_for([0, 1, 2, 4, 5, 6]), said=2)) == 2


def test_switched_off_there_is_no_crowd(monkeypatch):
    monkeypatch.setattr(config, "DAY1_FOLLOW_CROWD", False)
    assert day1.crowd_target(day1_table(), [0, 1, 2, 4, 5, 6]) is None


def test_a_wolf_joins_a_crowd_but_never_on_an_ally():
    legal = votes_for([0, 1, 2, 4, 5, 6])
    assert seat_of(policies.choose_vote(day1_table(role="wolf", allies={6}), legal)) == 0
    m = day1_table(role="wolf", allies={0})  # the crowd is about to vote our ally
    assert seat_of(policies.choose_vote(m, [a for a in legal])) != 0


# ------------------------------------------------------------------ Player0


@pytest.mark.parametrize("role, allies", [("villager", ()), ("seer", ()), ("wolf", (5,))])
def test_as_player0_we_speak_first_and_offer_another_seat(role, allies):
    m = memory(role=role, me=0, n=7, day=1, allies=allies, messages=[])
    a = assess(m)
    draft = plan_message(m, a, Speech())
    assert draft.kind == "seat0" and draft.pause == 0.0  # no waiting: the placeholder votes must not pile up first
    assert draft.target not in (0, *allies) and f"Player{draft.target}" in draft.text
    assert "placeholder" in draft.text or "lowest seat" in draft.text or "first seat" in draft.text
    assert len(draft.text.split()) <= config.OUR_MAX_WORDS
    assert leak_check(m, a, draft) is None


def test_other_seats_open_as_before():
    m = memory(me=3, n=7, day=1, messages=[])
    draft = plan_message(m, assess(m), Speech())
    assert draft.kind != "seat0" and draft.pause == config.SPEAK_SECOND_PAUSE


def test_the_player0_plan_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(config, "DAY1_SEAT0_PLAN", False)
    m = memory(me=0, n=7, day=1, messages=[])
    assert plan_message(m, assess(m), Speech()).kind != "seat0"


def test_player0_names_the_same_seat_all_day_and_votes_it():
    m = memory(me=0, n=7, day=1, messages=[])
    speech = Speech()
    first = plan_message(m, assess(m), speech)
    from agent.werewolf.messages import record_sent

    record_sent(m, speech, first)
    assert speech.public_target == first.target
    assert seat_of(policies.choose_vote(m, votes_for([1, 2, 3, 4, 5, 6]), said=speech.public_target)) == first.target


def test_a_seer_as_player0_never_names_a_seat_her_own_check_cleared():
    """The seer looks once before day 1 (strategy guide, section 1), so she may know villagers on day 1."""
    cleared = {s: "villager" for s in range(1, 6)}  # only Player6 is left that she has not cleared
    m = memory(role="seer", me=0, n=7, day=1, seer=cleared, messages=[])
    assert day1.alternative_target(m) == 6
    for salt in "abcdefgh":
        m.salt = salt
        assert day1.alternative_target(m) == 6


# These tests cover the day-1 talk without BLEND_IN_DAY1 (blend-in has its own tests in test_werewolf_blend_in.py).
pytestmark = pytest.mark.usefixtures("blend_off")
