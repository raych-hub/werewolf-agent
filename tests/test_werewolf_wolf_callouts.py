"""Wolves from day 2: ally note first, then a real fact > word-versus-vote callout > copy the leading accusation."""

import pytest

from agent.werewolf.memory import ChatRecord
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


def test_a_mismatch_beats_a_real_fact_and_a_vote_that_fits_the_whole_table_is_not_a_fact():
    # Player1 broke their word AND Player6 voted a revealed villager alone: the mismatch goes first.
    msgs = [say(1, "I'll vote Player3.", day=1)]
    both = _wolf([(1, {1: 0, 2: 3, 5: 3, 6: 8, 7: 3}, 3)], msgs, dead={8: ("villager", "night_kill", 1)})
    assert "Player1 said on day 1" in _public(both).text
    # Only the fact: it is used.
    fact_only = _wolf([(1, {1: 3, 2: 3, 5: 3, 6: 8, 7: 3}, 3)], [], dead={8: ("villager", "night_kill", 1)})
    assert "voted for Player8" in _public(fact_only).text
    # Everyone but us voted the seer: that is not a point against anyone.
    shared = _wolf([(1, {1: 0, 2: 0, 5: 0, 6: 0, 7: 0, 4: 5}, 0)], [], dead={0: ("seer", "vote", 1)}, me=4)
    assert "voted for Player0" not in _public(shared).text


def test_a_wolf_never_accuses_or_votes_a_seer_claimant():
    from agent.werewolf import policies
    msgs = [say(6, "I am the seer: Player3 is a wolf.", day=2), say(2, "Player6 is lying, vote Player6.", day=2), say(5, "I agree, vote Player6.", day=2)]
    m = _wolf([], msgs, me=4, allies={9})
    a = assess(m)
    ranked = policies.wolf_ranked_targets(m, a, [s for s in m.alive if s not in (4, 9)])
    assert 6 not in ranked
    vote = policies.choose_vote(m, [__import__("altruagent").LegalAction(str(s), f"Vote to eliminate Player{s}", {}) for s in (2, 5, 6)])
    assert int(vote.action_id) != 6
    assert _public(m).target != 6  # no public accusation of the claimant


def test_when_the_accused_defends_we_send_the_other_piece_of_evidence_as_a_second_message():
    msgs = [say(1, "I'll vote Player3.", day=1)]
    m = _wolf([(1, {1: 0, 2: 3, 5: 3, 6: 8, 7: 3}, 3)], msgs, dead={8: ("villager", "night_kill", 1)}, me=4, allies=set())
    # First, the mismatch on Player1 (mismatch outranks the fact).
    m.messages = [x for x in m.messages]
    speech = Speech()
    a = assess(m)
    first = plan_message(m, a, speech)
    # (Player6 is the fact-holder; make Player1 hold both so the follow-up has something to say.)
    assert first.kind == "callout" and first.target == 1
    record_sent(m, speech, first)
    from agent.werewolf.memory import ChatRecord
    m.votes[0].votes[1] = 8  # Player1 also voted the villager alone... now both facts apply to Player1
    m.messages.append(ChatRecord(50, 2, 1, [], "I am not a wolf, Player4 is deflecting."))
    second = plan_message(m, assess(m), speech)
    assert second is not None and second.target == 1 and second.kind == "fact" and "voted for Player8" in second.text


def test_no_follow_up_until_the_accused_answers():
    msgs = [say(1, "I'll vote Player3.", day=1)]
    m = _wolf([(1, {1: 8, 2: 3, 5: 3, 6: 3, 7: 3}, 3)], msgs, dead={8: ("villager", "night_kill", 1)}, me=4, allies=set())
    speech = Speech()
    first = plan_message(m, assess(m), speech)
    record_sent(m, speech, first)
    second = plan_message(m, assess(m), speech)
    assert second is not None and second.kind == "listen"  # not the follow-up: the accused has not answered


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


def test_defense_ladder_counter_evidence_then_retaliation_then_clean_votes():
    from agent.werewolf.messages import _defense
    msgs = [say(1, "I'll vote Player3.", day=1), say(1, "Player0 is suspicious.", day=2)]
    m = _wolf([(1, {1: 5, 2: 3, 5: 0, 6: 0, 7: 0}, 0)], msgs)
    d = _defense(m, assess(m), Speech(first_seq=0))
    assert d is not None and "wolf tactic" in d.text


def test_defense_stays_silent_when_our_votes_hit_a_revealed_villager():
    from agent.werewolf.messages import _defense
    m = _wolf([(1, {0: 11, 1: 11}, 11)], [], dead={11: ("villager", "vote", 1)})
    assert _defense(m, assess(m), Speech()) is None


def test_bus_ally_when_most_villagers_accuse_a_wolf():
    from agent.werewolf.policies import bus_target
    msgs = [say(s, "Player9 is a wolf, I vote Player9.", day=2) for s in (1, 2, 3, 4, 5, 6, 7, 8)]
    m = _wolf([], msgs)
    assert bus_target(m, list(m.alive)) == 9


def test_wolf_announces_a_changed_vote_when_target_claims_seer():
    from agent.werewolf.messages import record_sent
    msgs = [say(5, "I am the seer.", day=2)]
    m = _wolf([], msgs)
    speech = Speech()
    speech.new_day(m.day)
    record_sent(m, speech, plan_message.__globals__["Draft"]("Player5 is suspicious.", target=5))
    d = plan_message(m, assess(m), speech)
    assert d is not None and d.kind == "switch" and d.target != 5
    record_sent(m, speech, d)
    assert plan_message(m, assess(m), speech) is None or plan_message(m, assess(m), speech).kind != "switch"


def test_abstaining_villager_rebuts_someone_who_pushes_back_on_day_one():
    from agent.werewolf.messages import Draft, record_sent
    m = memory(day=1)
    speech = Speech()
    speech.new_day(m.day)
    record_sent(m, speech, Draft("I'll abstain today.", kind="abstain"))
    m.messages.append(ChatRecord(50, 1, 2, [], "Staying silent just helps the wolves; let's vote Player0."))
    d = plan_message(m, assess(m), speech)
    assert d is not None and d.text.startswith("Player2, if we vote wrong on a villager")
    record_sent(m, speech, d)
    again = plan_message(m, assess(m), speech)
    assert again is None or "if we vote wrong" not in again.text


def test_rebuttal_skips_a_player_we_checked_as_villager():
    from agent.werewolf.messages import Draft, record_sent
    m = memory(day=1)
    m.seer_results[4] = "villager"
    speech = Speech()
    speech.new_day(m.day)
    record_sent(m, speech, Draft("I'll abstain today.", kind="abstain"))
    m.messages.extend([ChatRecord(50, 1, 4, [], "We should still vote and eliminate someone."), ChatRecord(51, 1, 2, [], "Abstaining just helps the wolves.")])
    d = plan_message(m, assess(m), speech)
    assert d is not None and d.text.startswith("Player2,")


def test_random_guess_naming_does_not_make_a_cleared_villager_accuser_suspect():
    from tests.test_werewolf_strategy import memory as mem

    m = mem(role="seer", me=2, n=7, day=1, seer={1: "villager"}, messages=[
        say(6, "I have no evidence; I'll vote for Player1 as a random guess.", day=1),
    ])
    a = assess(m)
    assert a.suspicion[6] <= a.suspicion[3] + 0.05


def test_a_plain_accusation_of_a_cleared_villager_still_counts():
    from tests.test_werewolf_strategy import memory as mem

    m = mem(role="seer", me=2, n=7, day=1, seer={1: "villager"}, messages=[say(6, "Player1 is a wolf, I'll vote Player1.", day=1)])
    a = assess(m)
    assert a.suspicion[6] > a.suspicion[3] + 0.3


def test_a_wolf_never_cites_a_vote_that_more_than_three_players_cast():
    # Four players (Player1, 2, 3, 6) voted the villager Player8: at least one was a villager, so it is no fact.
    m = _wolf([(1, {1: 8, 2: 8, 3: 8, 6: 8, 4: 5, 5: 1, 7: 1}, 8)], [], dead={8: ("villager", "vote", 1)}, me=4)
    d = _public(m)
    assert d is None or "voted for Player8" not in d.text


def test_a_wolf_may_cite_a_vote_that_three_or_fewer_players_cast():
    m = _wolf([(1, {1: 8, 2: 8, 3: 8, 6: 5, 4: 5, 5: 1, 7: 1}, 8)], [], dead={8: ("villager", "vote", 1)}, me=4)
    assert "voted for Player8" in _public(m).text


def _dead_seer_table(role="villager", me=0):
    from tests.test_werewolf_strategy import memory as mem

    return mem(role=role, me=me, n=7, day=2, dead={6: ("seer", "night_kill", 1)},
               messages=[say(2, "I am the seer. My result shows Player4 is a wolf. Vote Player4.", day=2)])


def test_claiming_the_seer_after_the_seer_died_is_a_false_claim_and_a_certain_wolf():
    from agent.werewolf.scoring import FALSE

    m = _dead_seer_table()
    a = assess(m)
    assert a.claim_status[2] == FALSE and a.trusted[2] == "wolf" and a.suspicion[2] == 10.0


def test_a_villager_announces_and_votes_the_exposed_claimant():
    from agent.werewolf.policies import choose_vote
    from agent.werewolf.messages import record_sent

    m = _dead_seer_table()
    speech = Speech()
    d = plan_message(m, assess(m), speech)
    assert d is not None and d.kind == "expose" and d.target == 2 and "Player6 was the seer and is dead" in d.text
    assert leak_check(m, assess(m), d) is None
    record_sent(m, speech, d)
    nxt = plan_message(m, assess(m), speech)
    assert nxt is None or nxt.kind != "expose"


def test_a_wolf_does_not_expose_anyone_and_a_living_seer_claim_is_untouched():
    from tests.test_werewolf_strategy import memory as mem
    from agent.werewolf.scoring import FALSE

    w = _dead_seer_table(role="wolf", me=1)
    d = plan_message(w, assess(w), Speech())
    assert d is None or d.kind != "expose"
    alive = mem(role="villager", me=0, n=7, day=2, messages=[say(2, "I am the seer. Player4 is a wolf.", day=2)])
    assert assess(alive).claim_status[2] != FALSE


# These tests cover the day-1 talk without BLEND_IN_DAY1 (blend-in has its own tests in test_werewolf_blend_in.py).
pytestmark = pytest.mark.usefixtures("blend_off")
