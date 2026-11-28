from agent.werewolf.memory import ChatRecord, Death, GameMemory
from agent.werewolf.messages import _defense
from agent.werewolf.scoring import assess


def _memory(dead_seer: bool):
    m = GameMemory(my_seat=4, table_size=7, role="villager", day=2, sub_phase="day_vote")
    m.alive = {2, 3, 4, 5, 6}
    m.messages = [ChatRecord(0, 1, 1, [], "I investigated Player4 and they are a villager, so I suspect Player2.")]
    if dead_seer:
        m.deaths[1] = Death(seat=1, role="seer", cause="night_kill", day=2)
    return m


def test_defense_cites_a_dead_seer_who_cleared_us():
    m = _memory(dead_seer=True)
    text = _defense(m, assess(m)).text
    assert "Player1" in text and "seer" in text and "cleared me" in text


def test_defense_cites_a_live_claimant_who_cleared_us():
    m = _memory(dead_seer=False)
    text = _defense(m, assess(m)).text
    assert "Player1" in text and "checked me" in text
