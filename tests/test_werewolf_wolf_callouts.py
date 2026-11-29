"""Wolves from day 2: ally note first, then a real fact > word-versus-vote callout > copy the leading accusation."""

from agent.werewolf.callouts import stated_votes, vote_mismatches
from agent.werewolf.messages import Speech, leak_check, plan_message, record_sent
from agent.werewolf.scoring import assess

from tests.test_werewolf_messages import memory, say


def _wolf(votes, messages, allies=frozenset({9}), day=2, dead=None, me=0):
    return memory(role="wolf", me=me, allies=set(allies), day=day, votes=votes, messages=messages, dead=dead or {11: ("villager", "night_kill", 1)})


def _public(m):
    speech = Speech()
    a = assess(m)
    first = plan_message(m, a, speech)
    if first.to is not None:
        record_sent(m, speech, first)
        first = plan_message(m, a, speech)
    return first


def test_intent_parser_reads_promises_and_skips_hedges_and_accusations():
    m = memory(messages=[
        say(1, "I'll vote Player3 as a random choice.", day=1),
        say(2, "If nobody speaks I'll vote Player5.", day=1),
        say(3, "Player5 should be voted out.", day=1),
        say(4, "My vote goes to Player6.", day=1),
    ])
    assert stated_votes(m, 1) == {1: 3, 4: 6}


def test_mismatch_requires_a_different_actual_vote():
    msgs = [say(1, "I'll vote Player3.", day=1), say(2, "I'll vote Player3.", day=1)]
    m = _wolf([(1, {1: 0, 2: 3, 5: 0, 6: 0, 7: 0}, 0)], msgs)
    found = vote_mismatches(m)
    assert [(x.seat, x.said, x.voted) for x in found] == [(1, 3, 0)]
    assert abs(found[0].share - 0.2) < 1e-9


def test_wolf_calls_out_a_vote_mismatch_when_few_did_it():
    msgs = [say(1, "I'll vote Player3.", day=1)]
    m = _wolf([(1, {1: 0, 2: 3, 5: 3, 6: 3, 7: 3}, 3)], msgs)
    text = _public(m).text
    assert "Player1 said on day 1 they'd vote Player3 and voted Player0" in text and "manipulation" in text
    assert leak_check(m, assess(m), _public(m)) is None


def test_wolf_skips_the_callout_when_more_than_forty_percent_did_it():
    msgs = [say(s, "I'll vote Player3.", day=1) for s in (1, 2, 5)]
    m = _wolf([(1, {1: 0, 2: 0, 5: 0, 6: 3, 7: 3}, 0)], msgs)
    assert "manipulation" not in _public(m).text


def test_a_real_fact_beats_the_callout_and_a_vote_that_fits_the_whole_table_is_not_a_fact():
    # Player6 voted a revealed villager alone: a real, distinguishing fact.
    msgs = [say(1, "I'll vote Player3.", day=1)]
    m = _wolf([(1, {1: 0, 2: 3, 5: 3, 6: 8, 7: 3}, 3)], msgs, dead={8: ("villager", "night_kill", 1)})
    assert "voted for Player8" in _public(m).text
    # Everyone but us voted the seer: that is not a point against anyone.
    shared = _wolf([(1, {1: 0, 2: 0, 5: 0, 6: 0, 7: 0, 4: 5}, 0)], [], dead={0: ("seer", "vote", 1)}, me=4)
    assert "voted for Player0" not in _public(shared).text


def test_wolf_copies_the_leading_accusation_but_never_names_itself_or_an_ally():
    msgs = [say(3, "I suspect Player6 because they are quiet.", day=2), say(5, "I suspect Player9, vote Player9.", day=2), say(2, "I suspect Player4 too.", day=2)]
    m = _wolf([], msgs, allies={9}, me=4)
    text = _public(m).text
    assert "Player6" in text and "Player3" in text and "Player9" not in text and "Player4" not in text


def test_last_wolf_standing_speaks_at_once_without_an_ally_note():
    msgs = [say(3, "I suspect Player6 because they are quiet.", day=2)]
    m = _wolf([], msgs, allies=set())
    speech = Speech()
    first = plan_message(m, assess(m), speech)
    assert first.to is None and "Player6" in first.text


def test_day_one_wolf_still_speaks_first():
    m = memory(role="wolf", allies={9}, day=1)
    assert plan_message(m, assess(m), Speech()).to is None
