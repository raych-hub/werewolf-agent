"""Train vote selection with terminal team rewards in self-play and mixed tables."""

import argparse
import json
import os
from pathlib import Path
import random
from tempfile import NamedTemporaryFile

from agent.werewolf import WerewolfAgent
from agent.werewolf.model import DEFAULT_MODEL, VoteModel
from .run import play


def train(games, seed):
    rng = random.Random(seed)
    values = {}
    tables = [(12, None), (3, None), (3, ["starter"]), (3, ["liar", "injector", "accuser"])]
    for game in range(games):
        agents = []

        def factory():
            model = VoteModel(values, random.Random(rng.getrandbits(64)))
            agent = WerewolfAgent(log=False, pauses=False, vote_model=model)
            agents.append(agent)
            return agent

        seats, mix = tables[game % len(tables)]
        report = play(factory, games=1, seed=rng.randrange(2**48), our_seats=seats, mix=mix)
        for agent, row in zip(agents, report.ours, strict=True):
            if agent.errors or row.errors or row.refused_chats:
                raise RuntimeError(f"Training game {game} failed for seat {row.seat}: "
                                   f"{agent.errors or row.errors or row.refused_chats}")
            model = agent.memory.vote_model
            if row.role == "wolf" or model.choice is None:
                continue
            context, arm = model.choice
            counts = values.setdefault(context, {}).setdefault(arm, [0, 0])
            counts[0] += 1
            counts[1] += int(row.won)
    return {"version": 1, "games": games, "seed": seed, "values": values}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games", type=int, default=400)
    parser.add_argument("--seed", type=int, default=17)
    parser.add_argument("--output", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()
    if args.games < 1:
        parser.error("--games must be positive")
    data = train(args.games, args.seed)
    with NamedTemporaryFile(mode="w", dir=args.output.parent, delete=False) as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write("\n")
    os.replace(stream.name, args.output)
    print(f"Trained on {args.games} games. Saved {args.output}")


if __name__ == "__main__":
    main()
