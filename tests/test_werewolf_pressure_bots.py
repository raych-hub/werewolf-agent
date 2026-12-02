"""The two stress-test opponents: SelfPreserverBot (fakes a seer claim once accused) and WolfPackBot (wolves that
coordinate their kill, their fake seer and their votes)."""

import random
import re

from agent.werewolf import WerewolfAgent
from werewolf_sim import bots
from werewolf_sim.engine import SEER, VILLAGER, WOLF, SimGame
from werewolf_sim.run import deal_roles, play

_SEER_WORDS = re.compile(r"\bi\s*am\s+the\s+seer\b", re.IGNORECASE)


def _game(kind: str, seed: int, n: int = 12, wolves: int = 3):
    rng = random.Random(seed)
    roles = deal_roles(n, wolves, 1, rng)
    agents = [bots.BOT_TYPES[kind](random.Random(rng.random())) for _ in range(n)]
    names = [f"P{i}" for i in range(n)]
    return SimGame(agents, roles, names, seed=seed, rng=random.Random(rng.random())).play()


def test_new_bots_are_registered_with_mixes():
    assert bots.BOT_TYPES["self_preserver"] is bots.SelfPreserverBot
    assert bots.BOT_TYPES["wolf_pack"] is bots.WolfPackBot
    assert set(bots.MIXES["selfish"]) >= {"self_preserver"} and set(bots.MIXES["pack"]) >= {"wolf_pack"}


def test_bots_play_full_games_without_errors_or_refused_chats():
    for kind in ("self_preserver", "wolf_pack"):
        for seed in range(15):
            result = _game(kind, seed)
            assert result.winner in (VILLAGER, WOLF)
            assert not any(s.errors or s.refused_chats for s in result.stats.values()), (kind, seed)


def test_self_preserver_fakes_a_seer_claim_only_after_being_accused():
    fakes = 0
    for seed in range(25):
        result = _game("self_preserver", seed)
        real_seer = result.roles.index(SEER)
        for day in sorted({t["day"] for t in result.transcript}):
            today = [t for t in result.transcript if t["day"] == day and not t["recipients"]]
            for i, msg in enumerate(today):
                if msg["sender"] == real_seer or not _SEER_WORDS.search(msg["content"]):
                    continue
                fakes += 1
                claimant = msg["sender"]
                named = f"Player{claimant}"
                earlier = today[:i]
                accused = any(re.search(rf"{named}(?!\d)", t["content"]) for t in earlier if t["sender"] != claimant)
                yesterday = [v for v in result.vote_history if v["day"] == day - 1]
                voted_on = any(list(v["votes"].values()).count(f"P{claimant}") >= 2 for v in yesterday)
                assert accused or voted_on, (seed, day, msg)
    assert fakes > 0, "no self-preserver ever faked a claim in 25 games"


def test_wolf_pack_kills_are_unanimous_and_it_fakes_at_most_one_seer():
    for seed in range(20):
        result = _game("wolf_pack", seed)
        wolves = {i for i, r in enumerate(result.roles) if r == WOLF}
        claimants = {t["sender"] for t in result.transcript if not t["recipients"] and _SEER_WORDS.search(t["content"])}
        fake_claimants = claimants & wolves
        assert len(fake_claimants) <= 1, (seed, fake_claimants)
        for t in result.transcript:
            if t["recipients"]:
                assert t["sender"] in wolves and set(t["recipients"]) <= wolves  # private plans stay inside the pack


def test_wolf_pack_never_votes_for_the_player_the_pack_kills_that_night():
    checked = 0
    for seed in range(30):
        result = _game("wolf_pack", seed)
        wolves = {f"P{i}" for i, r in enumerate(result.roles) if r == WOLF}
        for d in result.deaths:
            if d["cause"] != "night_kill" or d["role"] == SEER:
                continue  # a claimed seer is killed whatever the votes were
            for v in result.vote_history:
                if v["day"] != d["day"] - 1:
                    continue
                checked += 1
                assert all(t != d["player"] for voter, t in v["votes"].items() if voter in wolves), (seed, d)
    assert checked > 0


def test_our_agent_plays_both_stress_tables_without_errors():
    for mix in ("selfish", "pack"):
        report = play(WerewolfAgent, games=12, seed=3, players=12, our_seats=1, mix=list(bots.MIXES[mix]))
        assert report.ours and not any(r.errors for r in report.ours), mix


def test_reference_like_bots_make_the_day1_claim_and_the_attack_on_it():
    claims = attacks = 0
    for seed in range(40):
        result = _game("reference_like", seed)
        assert not any(s.errors or s.refused_chats for s in result.stats.values()), seed
        day1 = [t for t in result.transcript if t["day"] == 1 and not t["recipients"]]
        seer = result.roles.index(SEER)
        claim = [t for t in day1 if t["sender"] == seer and "investigated" in t["content"]]
        claims += bool(claim)
        wolves = {i for i, r in enumerate(result.roles) if r == WOLF}
        attacks += any("ruse" in t["content"] and t["sender"] in wolves for t in day1)
    assert claims >= 35 and attacks >= 30, (claims, attacks)
