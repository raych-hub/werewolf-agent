"""Tests for the strategy fixes found in the first 12-seat platform game: seer claim timing, abstaining
without evidence, random tie-breaks, the bandwagon discount, the killed-accuser sign, and protecting a
lone seer claimant."""

from altruagent import LegalAction

from agent.werewolf import config, policies
from agent.werewolf.memory import ChatRecord, DayVote, Death, GameMemory
from agent.werewolf.messages import Speech, plan_message, record_sent
from agent.werewolf.scoring import assess


def memory(role="villager", me=0, n=12, day=2, allies=(), seer=None, dead=None, votes=None, messages=(), salt="g1"):
    m = GameMemory(my_seat=me, table_size=n, role=role, day=day, sub_phase="day_vote", salt=salt)
    m.allies = set(allies)
    m.seer_results = dict(seer or {})
    m.deaths = {s: Death(s, r, c, d) for s, (r, c, d) in (dead or {}).items()}
    m.alive = set(range(n)) - set(m.deaths)
    m.votes = [DayVote(d, v, e) for d, v, e in (votes or [])]
    m.messages = [ChatRecord(i, mday, sender, list(to), text) for i, (mday, sender, to, text) in enumerate(messages)]
    return m


def say(sender, text, day=2, to=()):
    return (day, sender, to, text)


def votes_for(seats, abstain=12):
    return [LegalAction(str(s), f"Vote to eliminate Player{s}", {}) for s in seats] + [LegalAction(str(abstain), "Abstain", {})]


def kills_for(seats):
    return [LegalAction(str(s), f"Kill Player{s}", {}) for s in seats]


def seat_of(action):
    return int(action.action_id)


# -------------------------------------------------------------- seer claim timing


def test_seer_with_only_villager_results_waits_until_day_three():
    assert not policies.seer_should_claim(memory(role="seer", day=1, seer={4: "villager"}))
    assert not policies.seer_should_claim(memory(role="seer", day=2, seer={4: "villager", 5: "villager"}))
    assert policies.seer_should_claim(memory(role="seer", day=3, seer={4: "villager", 5: "villager"}))


def test_seer_claims_early_when_a_wolf_is_found_or_a_cleared_seat_is_accused():
    assert policies.seer_should_claim(memory(role="seer", day=2, seer={4: "wolf"}))
    accused = memory(role="seer", day=2, seer={4: "villager"}, messages=[say(6, "Player4 is suspicious, vote Player4.")])
    assert policies.seer_should_claim(accused)
    elsewhere = memory(role="seer", day=2, seer={4: "villager"}, messages=[say(6, "Player7 is suspicious, vote Player7.")])
    assert not policies.seer_should_claim(elsewhere)


def test_accusing_a_cleared_seat_that_is_already_dead_does_not_make_the_seer_claim():
    m = memory(role="seer", day=2, seer={4: "villager"}, dead={4: ("villager", "night_kill", 2)},
               messages=[say(6, "Player4 was suspicious, vote Player4.")])
    assert not policies.seer_should_claim(m)


def test_emergency_triggers_still_work_before_day_three():
    rival = memory(role="seer", day=2, seer={4: "villager"}, messages=[say(6, "I am the seer.")])
    assert policies.seer_should_claim(rival)
    about_to_go = memory(role="seer", day=2, seer={4: "villager"}, messages=[say(6, "Player0 is suspicious, vote Player0.")])
    assert policies.seer_should_claim(about_to_go)


def test_seer_can_claim_in_her_second_message_when_an_accusation_arrives():
    m = memory(role="seer", day=2, seer={4: "villager"}, dead={3: ("villager", "night_kill", 2)})
    speech = Speech()
    first = plan_message(m, assess(m), speech)
    assert first is not None and not first.claim
    record_sent(m, speech, first)
    m.messages.append(ChatRecord(0, 2, 6, [], "Player4 is suspicious, vote Player4."))
    second = plan_message(m, assess(m), speech)
    assert second is not None and second.claim and "seer" in second.text.lower() and "Player4 is a villager" in second.text
    record_sent(m, speech, second)
    third = plan_message(m, assess(m), speech)
    assert third is not None and third.kind == "listen"  # the claim is out; only our stance, unless accused
    record_sent(m, speech, third)
    assert plan_message(m, assess(m), speech) is None  # three public messages: done for the day


# -------------------------------------------------------------------- abstaining


def test_villager_abstains_with_no_evidence_but_not_when_the_village_cannot_afford_it():
    quiet = memory(dead={11: ("villager", "night_kill", 2)})  # after a death (first-day abstaining is off)
    assert policies.choose_vote(quiet, votes_for([1, 3, 5])).label == "Abstain"
    thin = memory(dead={s: ("villager", "night_kill", 1) for s in (1, 2, 3, 4, 5)})  # margin 1: must find a wolf
    assert thin.margin == 1 and policies.choose_vote(thin, votes_for([6, 7, 8])).label != "Abstain"
    stalled = memory(votes=[(1, {}, None), (2, {}, None)])  # two no-elimination days already: a third loses
    assert stalled.no_elimination_streak == 2 and policies.choose_vote(stalled, votes_for([1, 3, 5])).label != "Abstain"


def test_nobody_abstains_when_there_is_something_to_go_on():
    named = memory(messages=[say(4, "Player3 is suspicious, vote Player3.")], dead={11: ("villager", "night_kill", 2)}, day=2)
    assert seat_of(policies.choose_vote(named, votes_for([1, 3, 5]))) == 3
    claimed = memory(messages=[say(4, "I am the seer. Player9 is a wolf.")])
    assert seat_of(policies.choose_vote(claimed, votes_for([1, 3, 9]))) == 9


def test_wolves_never_abstain_and_never_vote_an_ally():
    wolf = memory(role="wolf", allies={4, 7})
    pick = policies.choose_vote(wolf, votes_for([1, 3, 4, 7]))
    assert pick.label != "Abstain" and seat_of(pick) not in (4, 7)


def test_no_evidence_message_says_so_instead_of_naming_a_suspect():
    m = memory(dead={3: ("villager", "night_kill", 2)}, day=2)
    draft = plan_message(m, assess(m), Speech())
    assert draft is not None and "no real evidence" in draft.text and "Player" not in draft.text
    assert draft.target is None


# ---------------------------------------------------------------------- tie-breaks


def test_equal_scores_no_longer_always_go_to_the_lowest_seat():
    seats = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
    checks = {seat_of(policies.choose_check(memory(role="seer", salt=f"game{i}"), [LegalAction(str(s), f"Investigate Player{s}", {}) for s in seats])) for i in range(40)}
    assert len(checks) >= 5 and checks != {1}
    again = [seat_of(policies.choose_check(memory(role="seer", salt="game7"), [LegalAction(str(s), f"Investigate Player{s}", {}) for s in seats])) for _ in range(3)]
    assert len(set(again)) == 1  # but a given game always breaks the tie the same way


def test_first_night_kill_is_random_but_every_wolf_picks_the_same_seat():
    seats = [0, 1, 2, 3, 5, 6, 8, 9, 10]
    picks = set()
    for i in range(40):
        votes = []
        for me, allies in ((4, {7, 11}), (7, {4, 11}), (11, {4, 7})):
            m = memory(role="wolf", me=me, allies=allies, salt=f"game{i}", day=1)
            votes.append(seat_of(policies.choose_kill(m, kills_for(seats))))
        assert len(set(votes)) == 1  # the wolves agree without saying a word
        picks.add(votes[0])
    assert len(picks) >= 4 and picks != {0}


# --------------------------------------------------------------------- bandwagon


def test_voting_with_a_bandwagon_raises_suspicion_less_than_a_lone_vote():
    band = memory(day=2, dead={1: ("villager", "vote", 1)}, votes=[(1, {2: 1, 3: 1, 4: 1, 5: 1, 6: 1, 7: 1, 8: 1, 9: 1, 10: 1}, 1)])
    lone = memory(day=2, dead={1: ("villager", "vote", 1)}, votes=[(1, {2: 1, 3: 5, 4: 5, 5: 5, 6: 6, 7: 6, 8: 6, 9: 4, 10: 4}, 1)])
    assert assess(band).suspicion[2] < assess(lone).suspicion[2]
    off = config.BANDWAGON_DISCOUNT
    try:
        config.BANDWAGON_DISCOUNT = 1.0
        assert assess(band).suspicion[2] == assess(lone).suspicion[2]  # the discount is the only difference
    finally:
        config.BANDWAGON_DISCOUNT = off


# ------------------------------------------------------------------ killed accuser


def test_a_night_victim_who_accused_a_seat_makes_that_seat_more_suspicious():
    m = memory(day=3, dead={6: ("villager", "night_kill", 2)}, messages=[say(6, "Player3 is lying, vote Player3.", day=2)])
    s = assess(m).suspicion
    assert s[3] > s[4]


# ------------------------------------------------------- lone seer claimant is safe


def test_villagers_never_vote_a_lone_uncontested_seer_claimant():
    for i in range(30):
        m = memory(day=2, salt=f"game{i}", dead={2: ("villager", "vote", 1)}, votes=[(1, {3: 2, 4: 2, 5: 2, 6: 6}, 2)],
                   messages=[say(3, "I am the seer. Player7 is a villager.")])
        assert seat_of(policies.choose_vote(m, votes_for([1, 3, 4, 5, 6, 7, 8]), said=None)) != 3


def test_two_competing_claimants_both_stay_eligible():
    seen = set()
    for i in range(60):
        m = memory(day=2, salt=f"game{i}", messages=[say(3, "I am the seer. Player7 is a villager."), say(4, "I am the seer. Player8 is a villager.")])
        seen.add(seat_of(policies.choose_vote(m, votes_for([1, 3, 4, 5, 6]), said=None)))
    assert {3, 4} & seen  # one of them is lying, so a vote on a claimant is fine
