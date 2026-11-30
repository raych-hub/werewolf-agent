"""Reading seer claims the way Medium reference agents word them, and villagers quoting only vote facts that set
someone apart (SEER_GUESS_IS_NOT_A_RESULT, VILLAGE_FACTS_DISTINGUISH; practice games Nov 28-29)."""

import pytest

from agent.werewolf import config, policies
from agent.werewolf.listening import _norm, parse_results, read_table
from agent.werewolf.messages import Speech, plan_message, record_sent
from agent.werewolf.scoring import CREDIBLE, FALSE, assess

from tests.test_werewolf_strategy import memory, say, seat_of, votes_for


@pytest.mark.parametrize(
    "text, results",
    [
        ("I investigated Player0 and they are a villager, so I suspect Player5 as the wolf.", {0: "villager"}),
        ("I am the Seer: Player6 is a confirmed villager, so I suspect Player5 as the wolf.", {6: "villager"}),
        ("Seer result: Player6 is a confirmed villager, so I suspect Player5 as the next target.", {6: "villager"}),
        ("I investigated Player5 and found they are a wolf.", {5: "wolf"}),
        ("Player3 is a wolf, I investigated them.", {3: "wolf"}),
        ("I am the Seer and I investigated Player5; they are a wolf.", {5: "wolf"}),
        ("I'm the seer. Check 1: Player2 villager. Check 2: Player3 WOLF. Vote Player3.", {2: "villager", 3: "wolf"}),
        ("I think Player2 is a wolf.", {}),
        ("I suspect Player0 is a wolf because my investigation revealed it.", {0: "wolf"}),
        ("I suspect Player2 is a wolf because they are quiet.", {}),
    ],
)
def test_checks_are_results_and_guesses_are_not(text, results):
    assert parse_results(_norm(text)) == results


def test_a_real_seers_guess_no_longer_makes_their_claim_false():
    """Game 7ce84b9b: the seer cleared Player0 and guessed Player1, who died at night as a villager. We called the
    claim false and voted for the real seer."""
    m = memory(n=7, me=4, day=2, dead={0: ("villager", "vote", 1), 1: ("villager", "night_kill", 2)},
               messages=[say(6, "I investigated Player0 and they are a villager, so I suspect Player1 as a wolf.", day=1)])
    a = assess(m)
    assert read_table(m).claims[6].results == {0: "villager"}
    assert a.claim_status[6] == CREDIBLE != FALSE


def test_we_no_longer_vote_the_seers_guess_as_if_it_were_a_check():
    """Game 395f94ed: the seer cleared us (Player6) and guessed Player5; we voted Player5, a villager."""
    m = memory(n=7, me=6, day=2, dead={0: ("villager", "vote", 1), 3: ("villager", "night_kill", 2)},
               votes=[(1, {0: 1, 1: 0, 2: 0, 3: 0, 4: 6, 5: 0, 6: 3}, 0)],
               messages=[say(4, "I am the Seer: Player6 is a confirmed villager, so I suspect Player5 as the wolf.")])
    a = assess(m)
    assert a.talk.claims[4].results == {6: "villager"} and a.claim_status[4] == CREDIBLE
    assert a.trusted.get(5) != "wolf"  # the guess is not a result we vote on


def test_villager_does_not_quote_a_vote_most_of_the_table_cast():
    """Day 1 in 395f94ed: five of seven voted Player0, a villager. "They voted for Player0" proves nothing."""
    m = memory(n=7, me=6, day=2, dead={0: ("villager", "vote", 1), 3: ("villager", "night_kill", 2)},
               votes=[(1, {0: 1, 1: 0, 2: 0, 3: 0, 4: 6, 5: 0, 6: 3}, 0)])
    draft = plan_message(m, assess(m), Speech())
    assert "voted for Player0" not in draft.text and draft.target is None


def test_villager_still_quotes_a_vote_few_players_cast():
    m = memory(day=2, dead={1: ("villager", "vote", 1)}, votes=[(1, {7: 1, 3: 1, 5: 2, 4: 2, 6: 2, 8: 9}, 1)])
    draft = plan_message(m, assess(m), Speech())
    assert "On day 1 they voted for Player1, who was a villager." in draft.text


def test_both_switches_off_restore_the_old_reading(monkeypatch):
    monkeypatch.setattr(config, "SEER_GUESS_IS_NOT_A_RESULT", False)
    monkeypatch.setattr(config, "VILLAGE_FACTS_DISTINGUISH", False)
    assert parse_results(_norm("I investigated Player0 and they are a villager, so I suspect Player5 as the wolf.")) == {0: "villager", 5: "wolf"}
    m = memory(n=7, me=6, day=2, dead={0: ("villager", "vote", 1), 3: ("villager", "night_kill", 2)},
               votes=[(1, {0: 1, 1: 0, 2: 0, 3: 0, 4: 6, 5: 0, 6: 3}, 0)])
    assert "voted for Player0" in plan_message(m, assess(m), Speech()).text


def test_wolf_disputes_a_seer_who_words_the_check_as_a_suspicion():
    """Game 5c6dd5a5 (Medium, day 1): the real seer opened with this line and we never disputed it."""
    m = memory(role="wolf", me=0, n=7, allies={2}, day=1,
               messages=[say(3, "I suspect Player0 is a wolf because my investigation revealed it.", day=1)])
    a = assess(m)
    assert a.talk.claims[3].results == {0: "wolf"}
    draft = plan_message(m, a, Speech())
    assert draft.kind == "counter" and draft.text.startswith("Player3's seer claim is unproven.")


def test_seer_with_two_wolves_names_and_votes_the_one_the_table_accuses():
    """Game f5d7efbb had both wolves found; the claim and the vote go to the wolf the table points at."""
    m = memory(role="seer", me=5, n=7, day=2, seer={6: "wolf", 1: "wolf"},
               dead={0: ("villager", "vote", 1), 2: ("villager", "night_kill", 2)},
               messages=[say(3, "I suspect Player1 because they received a vote from Player0."),
                         say(4, "I suspect Player1 is a wolf; I'm voting Player1.")])
    a = assess(m)
    draft = plan_message(m, a, Speech())
    assert draft.claim and draft.target == 1 and draft.text.endswith("I vote for Player1.")
    record = Speech()
    record_sent(m, record, draft)
    assert seat_of(policies.choose_vote(m, votes_for([1, 3, 4, 6]), a, said=record.public_target)) == 1



# Wordings from AltruAgent practice logs (Nov 28-30), read by hand against the parser.
@pytest.mark.parametrize(
    "text, results",
    [
        ("I suspect Player0 is a wolf based on my investigation.", {0: "wolf"}),
        ("I am the seer. I investigated Player0 last night; they are a villager.", {0: "villager"}),
        ("I am the seer; I checked Player5 and Player6, both villagers. I have no wolf yet. I vote Player1.", {5: "villager", 6: "villager"}),
        ("I suspect Player1 is the wolf; my investigation confirmed it.", {1: "wolf"}),
        ("I suspect Player1 because my investigation revealed they are a wolf.", {1: "wolf"}),
        ("I suspect Player1 because my investigation identified them as a wolf.", {1: "wolf"}),
        ("I suspect Player0 because my investigation showed they are a villager, so the wolf must be someone else.", {0: "villager"}),
        ("I suspect Player0 is a wolf, my investigation confirmed it.", {0: "wolf"}),
        ("I investigated Player6 and discovered they are a wolf, so I vote for Player6.", {6: "wolf"}),
        ("Player1 is a wolf (my investigation); I vote for Player1.", {1: "wolf"}),
        ("I suspect Player3 because my investigation showed Player0 is a villager.", {0: "villager"}),  # Player3 is a guess
    ],
)
def test_practice_wordings_of_a_check(text, results):
    assert parse_results(_norm(text)) == results


@pytest.mark.parametrize(
    "text",
    [
        "I suspect Player0 is a wolf based on my investigation.",
        "Player1 is a wolf (my investigation); I vote for Player1.",
        "Seer result: Player6 is a confirmed villager, so I suspect Player5 as the next target.",
        "I suspect Player1 because my investigation revealed they are a wolf.",
    ],
)
def test_these_are_seer_claims(text):
    m = memory(n=7, me=4, day=1, messages=[say(2, text, day=1)])
    assert 2 in read_table(m).claims


@pytest.mark.parametrize(
    "text",
    [
        "I suspect Player1 because they keep claiming to be the Seer and drawing votes.",
        "I suspect Player3 is a wolf because they keep claiming to be the Seer without any proof.",
        "I suspect Player5 is a wolf because they keep claiming seer results without any evidence.",
        "I trust Player3 as the seer and vote Player5.",
    ],
)
def test_talking_about_someone_elses_claim_is_not_a_claim(text):
    m = memory(n=7, me=4, day=1, messages=[say(2, text, day=1)])
    assert 2 not in read_table(m).claims



@pytest.mark.parametrize(
    "seer",
    [{6: "villager", 10: "wolf"}, {6: "wolf", 1: "wolf"}, {3: "villager"}, {s: "villager" for s in range(1, 9)} | {9: "wolf"}],
)
def test_our_natural_seer_claim_reads_back_exactly_and_fits(seer):
    """SEER_CLAIM_NATURAL: other agents (and our own parser) read every result back from our claim."""
    import re

    m = memory(role="seer", day=3, seer=seer)
    draft = plan_message(m, assess(m), Speech())
    assert draft.claim and draft.text.startswith("I am the Seer: I investigated ")
    assert len(draft.text.split()) <= config.OUR_MAX_WORDS
    read = parse_results(_norm(draft.text))
    assert all(seer[s] == r for s, r in read.items()) and draft.target in (None, *read)
    if draft.target is not None:
        assert re.search(rf"Player{draft.target}\s+is\s+a\s+WOLF", draft.text)  # the pattern rule-based bots match
        assert draft.text.endswith(f"I vote for Player{draft.target}.")
