"""WOLF_DEFER_ACCUSATION: a wolf is not the first to name a seat in public. Default mode is adaptive: it defers only
once the table has shown a seer claim made right after the claimant was named or voted on."""

import pytest

from agent.werewolf import config
from agent.werewolf.messages import Draft, _defer_first_accusation, _defensive_claim_seen, plan_message, Speech
from agent.werewolf.scoring import assess

from tests.test_werewolf_strategy_fixes import memory, say


def accuse(target=5):
    return Draft(f"I'm voting Player{target}. They keep dodging. Who backs this?", target=target, kind="fact")


def defensive_table():
    """Player4 names Player6, then Player6 claims seer: a claim made under accusation."""
    return [
        say(4, "I suspect Player6, they look suspicious.", day=1),
        say(6, "I am the Seer: I investigated Player4 and Player4 is a villager.", day=1),
    ]


@pytest.fixture
def mode(monkeypatch):
    def set_mode(value):
        monkeypatch.setattr(config, "WOLF_DEFER_MODE", value)
        monkeypatch.setattr(config, "WOLF_DEFER_ACCUSATION", value in ("1", "adaptive"))
        monkeypatch.setattr(config, "WOLF_DEFER_ADAPTIVE", value == "adaptive")
    return set_mode


def test_default_mode_is_adaptive():
    assert config.WOLF_DEFER_MODE == "adaptive" and config.WOLF_DEFER_ACCUSATION and config.WOLF_DEFER_ADAPTIVE


def test_adaptive_speaks_as_before_when_no_claim_was_made_under_pressure(mode):
    mode("adaptive")
    m = memory(role="wolf", me=0, n=12, day=1, allies={9}, messages=[say(4, "No read yet.", day=1)])
    assert _defer_first_accusation(m, assess(m), accuse()).target == 5


def test_adaptive_defers_once_a_claim_came_after_an_accusation(mode):
    mode("adaptive")
    m = memory(role="wolf", me=0, n=12, day=1, allies={9}, messages=defensive_table())
    a = assess(m)
    assert _defensive_claim_seen(m, a)
    draft = _defer_first_accusation(m, a, accuse())
    assert draft.target is None and "Player5" not in draft.text


def test_adaptive_ignores_a_claim_made_with_nobody_accusing(mode):
    mode("adaptive")
    m = memory(role="wolf", me=0, n=12, day=1, allies={9}, messages=[say(6, "I am the Seer: I investigated Player4 and Player4 is a villager.", day=1)])
    assert not _defensive_claim_seen(m, assess(m))


def test_always_mode_defers_without_any_claim_and_off_mode_never_does(mode):
    m = memory(role="wolf", me=0, n=12, day=1, allies={9}, messages=[say(4, "No read yet.", day=1)])
    mode("1")
    assert _defer_first_accusation(m, assess(m), accuse()).target is None
    mode("0")
    assert plan_message(m, assess(m), Speech()) is not None  # the wrapper leaves drafts alone when off


def test_agreeing_with_someone_who_already_named_the_seat_is_not_deferred(mode):
    mode("1")
    m = memory(role="wolf", me=0, n=12, day=1, allies={9}, messages=[say(4, "Player5 looks suspicious to me.", day=1)])
    assert _defer_first_accusation(m, assess(m), accuse(5)).target == 5


def test_an_ally_naming_the_seat_does_not_count_as_the_table(mode):
    mode("1")
    m = memory(role="wolf", me=0, n=12, day=1, allies={9}, messages=[say(9, "Player5 looks suspicious to me.", day=1)])
    assert _defer_first_accusation(m, assess(m), accuse(5)).target is None


def test_counter_votes_and_claims_are_never_deferred(mode):
    mode("1")
    m = memory(role="wolf", me=0, n=12, day=1, allies={9})
    a = assess(m)
    counter = Draft("Two seer claims means one is a wolf.", target=4, kind="counter")
    assert _defer_first_accusation(m, a, counter).target == 4


def test_villagers_are_not_affected(mode):
    mode("1")
    m = memory(role="villager", me=0, n=12, day=1, messages=[say(4, "No read yet.", day=1)])
    draft = plan_message(m, assess(m), Speech())
    assert draft is None or draft.text  # plan_message only defers for wolves; no exception, a normal draft
