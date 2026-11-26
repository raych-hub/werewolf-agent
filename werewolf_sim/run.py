"""Play many simulated games and report how our agent did.

Each game number gets its own fixed random seed, which fixes the role deal,
the seats our agent sits in and every bot's choices. Running two versions of
the agent with the same ``--seed`` plays them on exactly the same games, so
the difference between them is the agent, not luck.
"""

from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field
from typing import Any, Callable

from agent.werewolf import config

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

    def summary_lines(self, label: str = "") -> list[str]:
        lines = [f"{label}{self.games} games, village won {self.village_wins / max(self.games, 1):.0%} (all seats)"]
        for role, row in self.by_role().items():
            lines.append(f"  as {role:<8} {int(row['seats']):>4} seats  win {row['win_rate']:.0%}  avg points {row['avg_points']:+.2f}")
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
) -> Report:
    mix = list(mix or bots.DEFAULT_MIX)
    wolves = wolves if wolves is not None else config.default_wolf_count(players)
    report = Report(games=games, village_wins=0)
    for game in range(games):
        game_seed = seed * 1_000_003 + game
        rng = random.Random(game_seed)
        roles = deal_roles(players, wolves, seers, rng)
        ours = set(rng.sample(range(players), our_seats))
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
