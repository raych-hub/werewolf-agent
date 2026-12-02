"""BLEND_IN_DAY1 (on by default), experiment flags in the game log, and scripts/replay_stats.py."""

import json
import sys
from pathlib import Path

from agent.werewolf import config
from agent.werewolf.memory import ChatRecord
from agent.werewolf.messages import Speech, leak_check, plan_message, record_sent
from agent.werewolf.scoring import assess
from tests.test_werewolf_strategy import memory, say

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import replay_stats  # noqa: E402


def run(m, speech=None, calls=6):
    speech, sent = speech or Speech(), []
    for _ in range(calls):
        a = assess(m)
        draft = plan_message(m, a, speech)
        if draft is None:
            break
        assert leak_check(m, a, draft) is None, draft.text
        record_sent(m, speech, draft)
        sent.append(draft)
    return sent, speech


def public(sent):
    return [d for d in sent if d.to is None]


def test_on_by_default_and_can_be_turned_off(monkeypatch):
    assert config.BLEND_IN_DAY1
    assert any(d.kind == "blend" for d in run(memory(day=1))[0])
    monkeypatch.setattr(config, "BLEND_IN_DAY1", False)
    assert not any(d.kind == "blend" for d in run(memory(day=1))[0])


def test_day_one_villager_asks_the_seer_and_names_no_seat(monkeypatch):
    monkeypatch.setattr(config, "BLEND_IN_DAY1", True)
    sent, speech = run(memory(day=1))
    lines = public(sent)
    assert lines and all("Player" not in d.text for d in lines)
    assert "seer" in lines[0].text.lower() and lines[0].kind == "blend"
    assert speech.public_target is None


def test_seat_zero_no_longer_gives_the_placeholder_speech(monkeypatch):
    monkeypatch.setattr(config, "BLEND_IN_DAY1", True)
    sent, _ = run(memory(day=1, me=0))
    assert not any("placeholder" in d.text.lower() or "lowest seat" in d.text.lower() for d in sent)


def test_kept_a_trusted_wolf_result_and_a_seer_claim(monkeypatch):
    monkeypatch.setattr(config, "BLEND_IN_DAY1", True)
    m = memory(day=1, messages=[say(3, "I am the seer. Night 1: Player9 WOLF. Vote Player9.", day=1)])
    _, speech = run(m)
    assert speech.public_target == 9
    seer = memory(role="seer", day=1, seer={10: "wolf"})
    assert any(d.claim for d in run(seer)[0])


def test_an_accusation_still_gets_an_answer(monkeypatch):
    monkeypatch.setattr(config, "BLEND_IN_DAY1", True)
    m = memory(day=1)
    sent, speech = run(m, calls=1)
    m.messages.append(ChatRecord(90, 1, 6, [], "Player0 is lying, vote Player0."))
    more, _ = run(m, speech)
    assert any(d.kind in ("reply", "defense") for d in more)


def test_later_days_and_wolves_are_unchanged(monkeypatch):
    monkeypatch.setattr(config, "BLEND_IN_DAY1", True)
    later = memory(dead={1: ("villager", "vote", 1)}, votes=[(1, {7: 1, 3: 2, 5: 2, 4: 2, 6: 2}, 1)])
    assert not any(d.kind == "blend" for d in run(later)[0])
    assert not any(d.kind == "blend" for d in run(memory(role="wolf", allies={4}, day=1))[0])


def test_active_flags_lists_what_is_on(monkeypatch):
    for name in config.EXPERIMENT_FLAGS:
        monkeypatch.setattr(config, name, False)
    assert config.active_flags() == []
    monkeypatch.setattr(config, "BLEND_IN_DAY1", True)
    assert config.active_flags() == ["BLEND_IN_DAY1"]


# ------------------------------------------------------------- replay stats


NAMES = ["Reference Strong (Player0, AWS)", "rachelln (Self-hosted)"] + [f"Reference Strong (Player{i}, AWS)" for i in range(2, 7)]


def replay(roles, d1_votes, eliminated, dead, winner):
    state = {"vote_history": [{"day": 1, "votes": d1_votes, "eliminated": eliminated}], "dead": dead, "winner": winner}
    return {"events": [
        {"event": "game_created", "players": NAMES},
        {"event": "game_completed", "spectator": {"game_state": state, "werewolf_roles": roles}},
    ]}


def test_summarize_game_reads_votes_kills_and_result():
    roles = {n: "villager" for n in NAMES} | {NAMES[2]: "wolf", NAMES[3]: "wolf", NAMES[4]: "seer"}
    votes = {NAMES[0]: NAMES[1], NAMES[2]: NAMES[1], NAMES[3]: NAMES[5], NAMES[1]: NAMES[2]}
    dead = [{"player": NAMES[5], "cause": "vote", "day": 1}, {"player": NAMES[1], "cause": "night_kill", "day": 2}]
    game = replay_stats.summarize_game(replay(roles, votes, NAMES[5], dead, "wolf"), seat=1)
    assert game["level"] == "Reference Strong" and game["role"] == "villager" and game["won"] is False
    us = game["seats"][1]
    assert us["votes"] == 2 and not us["out_d1"] and us["killed_n1"]
    assert game["seats"][5]["out_d1"]
    text = replay_stats.report([("BLEND_IN_DAY1", game)])
    assert "flags: BLEND_IN_DAY1" in text and "our villager/seer" in text and "killed night 1 100%" in text


def test_read_log_gets_seat_role_flags_and_start(tmp_path):
    log = tmp_path / "28a038d0-783e-4db5-aecc-f2687f104fe9-seat2.jsonl"
    log.write_text("\n".join(json.dumps(e) for e in [
        {"t": 1796197555.0, "kind": "message", "flags": ["BLEND_IN_DAY1"], "state": {"observation": "Your role: VILLAGER"}},
    ]))
    info = replay_stats.read_log(log)
    assert info["id"].startswith("28a038d0") and info["seat"] == 2
    assert info["role"] == "villager" and info["flags"] == ["BLEND_IN_DAY1"] and info["start"] is not None
    assert replay_stats.read_log(tmp_path / "sim-2000006-seat3.jsonl") is None
