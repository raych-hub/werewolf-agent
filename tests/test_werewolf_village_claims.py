"""Village-side seer-claim handling (VILLAGE_PUNISH_CLAIM_ATTACKS, ACK_LONE_CLAIM) and the simulator's --role."""

import pytest

from agent.werewolf import WerewolfAgent, config
from agent.werewolf.messages import Speech, _ack_lone_claim, plan_message
from agent.werewolf.scoring import assess, claim_attackers
from werewolf_sim.run import play

from tests.test_werewolf_strategy_fixes import memory, say

CLAIM = "Seer: I investigated Player0 and they are a villager."


def table(*extra, role="villager"):
    return memory(role=role, me=2, n=7, day=1, messages=[say(1, CLAIM, day=1), *extra])


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(config, "VILLAGE_PUNISH_CLAIM_ATTACKS", True)
    monkeypatch.setattr(config, "ACK_LONE_CLAIM", True)


def test_the_first_attacker_counts_fully_and_followers_less(on):
    m = table(
        say(5, "I think Player1 might be the seer; I suspect Player1 is lying, we should eliminate them.", day=1),
        say(3, "I agree with Player5: Player1's seer claim is a ruse, vote Player1.", day=1),
    )
    out = claim_attackers(m, assess(m).claim_status)
    assert out == {5: config.SUSPICION["attacked_lone_claimant"], 3: config.SUSPICION["followed_attack_on_lone_claimant"]}


def test_asking_for_the_result_defending_or_speaking_before_the_claim_is_no_attack(on):
    m = memory(role="villager", me=2, n=7, day=1, messages=[
        say(4, "Player1 is quiet and suspicious.", day=1),  # before the claim
        say(1, CLAIM, day=1),
        say(6, "Player1, could you share which night you checked?", day=1),
        say(3, "I believe Player1, they are not a wolf.", day=1),
    ])
    assert claim_attackers(m, assess(m).claim_status) == {}


def test_attackers_are_more_suspicious_and_the_flag_off_changes_nothing(on, monkeypatch):
    m = table(say(5, "Player1 is lying, I suspect them. Vote Player1.", day=1))
    on_scores = assess(m).suspicion
    assert on_scores[5] > on_scores[4]
    monkeypatch.setattr(config, "VILLAGE_PUNISH_CLAIM_ATTACKS", False)
    off_scores = assess(m).suspicion
    assert off_scores[5] == off_scores[4]


def test_wolves_and_the_seer_get_no_attacker_scoring(on):
    attack = say(5, "Player1 is lying, I suspect them. Vote Player1.", day=1)
    assert claim_attackers(table(attack, role="wolf"), {1: "credible"}) == {}
    assert claim_attackers(table(attack, role="seer"), {1: "credible"}) == {}


def test_two_claims_means_no_lone_claimant(on):
    m = table(say(4, "I am the seer: I investigated Player3 and Player3 is a villager.", day=1),
              say(5, "Player1 is lying, I suspect them.", day=1))
    assert claim_attackers(m, assess(m).claim_status) == {}


def test_a_villager_acknowledges_a_lone_claim_without_naming_anyone(on):
    m = table()
    draft = _ack_lone_claim(m, assess(m))
    assert draft is not None and draft.kind == "ack" and "Player" not in draft.text
    speech = Speech()
    first = plan_message(m, assess(m), speech)
    assert first.kind == "ack"


def test_no_acknowledgement_when_the_claim_names_a_wolf_is_old_or_the_flag_is_off(on, monkeypatch):
    wolf = memory(role="villager", me=2, n=7, day=1, messages=[say(1, "Seer: I investigated Player5 and they are a wolf.", day=1)])
    assert _ack_lone_claim(wolf, assess(wolf)) is None
    old = memory(role="villager", me=2, n=7, day=2, messages=[say(1, CLAIM, day=1)])
    assert _ack_lone_claim(old, assess(old)) is None
    monkeypatch.setattr(config, "ACK_LONE_CLAIM", False)
    first = plan_message(table(), assess(table()), Speech())
    assert first is None or first.kind != "ack"


def test_wolves_never_send_the_acknowledgement(on):
    m = table(role="wolf")
    first = plan_message(m, assess(m), Speech())
    assert first is None or first.kind != "ack"


def test_forced_role_puts_every_one_of_our_seats_in_that_role():
    for role in ("seer", "villager", "wolf"):
        report = play(WerewolfAgent, games=8, seed=2, players=12, our_seats=1, our_role=role)
        assert len(report.ours) == 8 and {r.role for r in report.ours} == {role}


def test_forced_role_refuses_when_there_are_not_enough_seats():
    with pytest.raises(ValueError):
        play(WerewolfAgent, games=1, seed=2, players=12, our_seats=2, our_role="seer", seers=1)


# These tests cover the day-1 talk without BLEND_IN_DAY1 (blend-in has its own tests in test_werewolf_blend_in.py).
pytestmark = pytest.mark.usefixtures("blend_off")
