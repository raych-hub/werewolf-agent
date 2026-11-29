"""A seat cleared by a credible/confirmed seer: accusers of it gain suspicion, and we speak up for it."""

from agent.werewolf import policies
from agent.werewolf.memory import ChatRecord, Death, GameMemory
from agent.werewolf.messages import Speech, plan_message, record_sent
from agent.werewolf.scoring import assess


def _table(me=6, dead_seer=True, accuse=(3, 5)):
    m = GameMemory(my_seat=me, table_size=7, role="villager", day=2, sub_phase="day_vote")
    m.alive = {2, 3, 4, 5, 6}
    if dead_seer:
        m.deaths[1] = Death(seat=1, role="seer", cause="night_kill", day=2)
    msgs = [ChatRecord(0, 1, 1, [], "I investigated Player4 and they are a villager.")]
    for i, who in enumerate(accuse):
        msgs.append(ChatRecord(i + 1, 2, who, [], "I suspect Player4 because they keep deflecting blame."))
    m.messages = msgs
    return m


def test_accusers_of_a_cleared_seat_are_more_suspect():
    m = _table()
    a = assess(m)
    assert a.trusted[4] == "villager"
    assert a.suspicion[3] > a.suspicion[2] and a.suspicion[5] > a.suspicion[2]


def test_vote_never_goes_to_the_cleared_seat_and_goes_to_an_accuser():
    m = _table()
    a = assess(m)
    assert policies.village_vote_target(m, a, [2, 3, 4, 5]) in (3, 5)


def test_a_mere_mention_does_not_count_as_accusing():
    m = _table(accuse=())
    m.messages.append(ChatRecord(9, 2, 3, [], "Player4 has spoken twice."))
    a = assess(m)
    assert a.suspicion[3] == a.suspicion[2]


def test_we_defend_a_cleared_seat_under_attack_with_our_second_message():
    m = _table()
    a = assess(m)
    speech = Speech()
    first = plan_message(m, a, speech)
    record_sent(m, speech, first)
    second = plan_message(m, a, speech)
    assert second is not None and "Player1" in second.text and "Player4" in second.text and "cleared" in second.text


def test_no_defense_when_nobody_accuses_the_cleared_seat():
    m = _table(accuse=())
    a = assess(m)
    speech = Speech()
    record_sent(m, speech, plan_message(m, a, speech))
    second = plan_message(m, a, speech)
    assert second is not None and second.kind == "listen" and "cleared" not in second.text  # no defence, just our stance
