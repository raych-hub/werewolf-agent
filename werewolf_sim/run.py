"""Play many simulated games and report how our agent did.

Each game number gets its own fixed random seed, which fixes the role deal,
the seats our agent sits in and every bot's choices. Running two versions of
the agent with the same ``--seed`` plays them on exactly the same games, so
the difference between them is the agent, not luck.
"""

from __future__ import annotations

import os
import random
import statistics
from dataclasses import dataclass, field
from typing import Any, Callable

from agent.werewolf import config

# Our agent's real-time waits (speak second, keep listening) mean nothing in a turn-based simulation.
os.environ.setdefault("WEREWOLF_PAUSES", "0")

from . import bots
from .engine import SEER, VILLAGER, WOLF, GameResult, SimGame

# Course scoring (Final Project Tournament Rules): villager and seer +1 / 0,
# werewolf +2 / -1.
POINTS = {VILLAGER: (1, 0), SEER: (1, 0), WOLF: (2, -1)}

TEAM_NAMES = [
    "Alpha", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel",
    "India", "Juliet", "Kilo", "Lima", "Mike", "November", "Oscar", "Papa",
]


def deal_roles(n_players: int, n_wolves: int, n_seers: int, rng: random.Random) -> list[str]:
    roles = [WOLF] * n_wolves + [SEER] * n_seers + [VILLAGER] * (n_players - n_wolves - n_seers)
    rng.shuffle(roles)
    return roles


@dataclass
class SeatRecord:
    game: int
    seat: int
    role: str
    won: bool
    points: int
    errors: list[str]
    seconds: list[float]
    refused_chats: list[str]


@dataclass
class Report:
    games: int
    village_wins: int
    ours: list[SeatRecord] = field(default_factory=list)
    results: list[GameResult] = field(default_factory=list)

    def by_role(self) -> dict[str, dict[str, float]]:
        table: dict[str, dict[str, float]] = {}
        for role in (VILLAGER, SEER, WOLF):
            rows = [r for r in self.ours if r.role == role]
            if rows:
                table[role] = {
                    "seats": len(rows),
                    "win_rate": sum(r.won for r in rows) / len(rows),
                    "avg_points": sum(r.points for r in rows) / len(rows),
                }
        return table

    def decision_quality(self) -> dict[str, str]:
        """Per-decision scores, which move long before win rates do:
        how often our village votes hit a wolf (vs the share of wolves among
        the seats we could vote for), and how often our wolves' night kills
        removed the seer."""
        hit = total = base_num = base_den = 0
        for rec in self.ours:
            if rec.role == WOLF:
                continue
            game = self.results[rec.game]
            names = {n: i for i, n in enumerate(game.names)}
            dead_before: set[int] = set()
            deaths = sorted(game.deaths, key=lambda d: (d["day"], d["cause"] != "night_kill"))
            for vote in game.vote_history:
                dead_before |= {names[d["player"]] for d in deaths if d["day"] < vote["day"] or (d["day"] == vote["day"] and d["cause"] == "night_kill")}
                target = vote["votes"].get(game.names[rec.seat])
                if target is None or target == "abstain":
                    continue
                total += 1
                hit += game.roles[names[target]] == WOLF
                options = [i for i in range(len(game.roles)) if i != rec.seat and i not in dead_before]
                base_num += sum(game.roles[i] == WOLF for i in options)
                base_den += len(options)
        out = {}
        if total:
            out["village votes on a wolf"] = f"{hit / total:.0%} (random {base_num / max(base_den, 1):.0%})"
        kills = seer_kills = 0
        for game_idx in {r.game for r in self.ours if r.role == WOLF}:
            game = self.results[game_idx]
            for d in game.deaths:
                if d["cause"] == "night_kill":
                    kills += 1
                    seer_kills += d["role"] == SEER
        # Our villagers and seers: how often the table voted us out, and the share of other players' ballots on us.
        village = [r for r in self.ours if r.role != WOLF]
        if village:
            voted_out = on_us = ballots = 0
            for rec in village:
                game = self.results[rec.game]
                me = game.names[rec.seat]
                voted_out += any(d["player"] == me and d["cause"] == "vote" for d in game.deaths)
                for v in game.vote_history:
                    if me not in v["votes"]:
                        continue
                    others = [t for voter, t in v["votes"].items() if voter != me]
                    ballots += len(others)
                    on_us += sum(1 for t in others if t == me)
            out["| our village seat voted out"] = f"{voted_out / len(village):.0%}"
            out["| ballots on us"] = f"{on_us / max(ballots, 1):.1%}"
        if kills:
            out["| night kills on the seer (games we were a wolf)"] = f"{seer_kills / kills:.0%}"
        # How often our wolf had voted by day for the player the wolves later killed: the tell vote-history bots catch.
        ours_kills = voted_victims = 0
        for rec in self.ours:
            if rec.role != WOLF:
                continue
            game = self.results[rec.game]
            me = game.names[rec.seat]
            for d in game.deaths:
                if d["cause"] != "night_kill":
                    continue
                ours_kills += 1
                voted_victims += any(v["day"] < d["day"] and v["votes"].get(me) == d["player"] for v in game.vote_history)
        if ours_kills:
            out["| our wolf had voted for the night victim"] = f"{voted_victims / ours_kills:.0%}"
        return out

    def summary_lines(self, label: str = "") -> list[str]:
        lines = [f"{label}{self.games} games, village won {self.village_wins / max(self.games, 1):.0%} (all seats)"]
        for role, row in self.by_role().items():
            lines.append(f"  as {role:<8} {int(row['seats']):>4} seats  win {row['win_rate']:.0%}  avg points {row['avg_points']:+.2f}")
        decisions = self.decision_quality()
        if decisions:
            lines.append("  decisions: " + "  ".join(f"{k} {v}" for k, v in decisions.items()))
        if self.ours:
            avg = sum(r.points for r in self.ours) / len(self.ours)
            seconds = sorted(s for r in self.ours for s in r.seconds) or [0.0]
            p95 = seconds[min(len(seconds) - 1, int(0.95 * len(seconds)))]
            errors = sum(len(r.errors) for r in self.ours)
            refused = sum(len(r.refused_chats) for r in self.ours)
            lines.append(f"  points per seat-game {avg:+.3f}  |  errors {errors}  refused chats {refused}  |  decision time p95 {p95 * 1000:.1f} ms, max {seconds[-1] * 1000:.1f} ms")
        return lines


def play(
    agent_factory: Callable[[], Any],
    *,
    games: int = 100,
    seed: int = 1,
    players: int = 12,
    our_seats: int = 1,
    wolves: int | None = None,
    seers: int = 1,
    mix: list[str] | None = None,
    our_role: str | None = None,
) -> Report:
    mix = list(mix or bots.DEFAULT_MIX)
    wolves = wolves if wolves is not None else config.default_wolf_count(players)
    report = Report(games=games, village_wins=0)
    for game in range(games):
        game_seed = seed * 1_000_003 + game
        rng = random.Random(game_seed)
        roles = deal_roles(players, wolves, seers, rng)
        ours = set(rng.sample(range(players), our_seats))
        if our_role:  # swap roles with other seats, so the deal elsewhere is unchanged apart from the swap
            for seat in sorted(ours):
                if roles[seat] == our_role:
                    continue
                donor = next((s for s in range(players) if s not in ours and roles[s] == our_role), None)
                if donor is None:
                    raise ValueError(f"no free {our_role} seat to give our seat {seat}; use fewer --ours or different --wolves/--seers")
                roles[seat], roles[donor] = roles[donor], roles[seat]
        bot_kinds = [mix[i % len(mix)] for i in range(players - our_seats)]
        rng.shuffle(bot_kinds)
        agents: list[Any] = []
        for seat in range(players):
            if seat in ours:
                agents.append(agent_factory())
            else:
                kind = bot_kinds.pop()
                agents.append(bots.BOT_TYPES[kind](random.Random(rng.random())))
        names = [f"{TEAM_NAMES[i % len(TEAM_NAMES)]} (Official)" for i in range(players)]
        result = SimGame(agents, roles, names, seed=game_seed, rng=random.Random(rng.random())).play()
        report.results.append(result)
        report.village_wins += result.winner == VILLAGER
        for seat in sorted(ours):
            role = roles[seat]
            won = (result.winner == WOLF) == (role == WOLF)
            win_pts, loss_pts = POINTS[role]
            stats = result.stats[seat]
            report.ours.append(SeatRecord(game, seat, role, won, win_pts if won else loss_pts, stats.errors, stats.seconds, stats.refused_chats))
    return report
