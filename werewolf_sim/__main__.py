"""Run the Werewolf simulator from the repo root:

    python -m werewolf_sim --games 200
    python -m werewolf_sim --games 200 --agent agent.werewolf --agent examples.messaging_agent

Several --agent values are each played on the same games (same --seed), so
their results can be compared directly.
"""

from __future__ import annotations

import argparse
import os
import sys

from altruagent.agent_loader import load_agent_factory

from . import bots
from .run import play


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m werewolf_sim", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--agent", action="append", help="MODULE[:FACTORY] of an agent to test (default: agent.werewolf)")
    parser.add_argument("--games", type=int, default=100)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--players", type=int, default=12)
    parser.add_argument("--wolves", type=int, default=None, help="default: by table size (3 at 12)")
    parser.add_argument("--seers", type=int, default=1)
    parser.add_argument("--ours", type=int, default=1, help="how many seats our agent plays in each game")
    parser.add_argument("--role", choices=["seer", "villager", "wolf"], default=None, help="give every seat of ours this role in every game (default: the random deal), so a role is tested on every seat, not one in twelve")
    parser.add_argument("--mix", default=",".join(bots.DEFAULT_MIX), help=f"a preset ({', '.join(bots.MIXES)}) or comma-separated bot kinds: {', '.join(bots.BOT_TYPES)}")
    parser.add_argument("--log", action="store_true", help="also write our agent's per-game logs to logs/")
    args = parser.parse_args(argv)

    if not args.log:
        os.environ["WEREWOLF_LOG"] = "0"
    mix = list(bots.MIXES[args.mix]) if args.mix in bots.MIXES else [k.strip() for k in args.mix.split(",") if k.strip()]
    unknown = [k for k in mix if k not in bots.BOT_TYPES]
    if unknown:
        parser.error(f"unknown bot kinds: {unknown}")
    if args.ours < 1 or args.ours >= args.players:
        parser.error("--ours must be between 1 and players - 1")

    for spec in args.agent or ["agent.werewolf"]:
        factory = load_agent_factory(spec)
        report = play(factory, games=args.games, seed=args.seed, players=args.players, our_seats=args.ours, wolves=args.wolves, seers=args.seers, mix=mix, our_role=args.role)
        print("\n".join(report.summary_lines(f"[{spec}] ")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
