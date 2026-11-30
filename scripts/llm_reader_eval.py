"""What does the LLM reader add on real messages? (v3, build step C1)

    WEREWOLF_LLM_CACHE=logs/llm_cache.json python scripts/llm_reader_eval.py ../werewolf-agent-v2/logs --limit 300

Reads every distinct public message other players sent in our game logs, reads it with the patterns and with the
LLM reader, and writes every message where the LLM adds a fact to a review file (Markdown), so a person only checks
the differences. Uses OPENAI_API_KEY from .env and costs money (about $0.15 per 1,000 messages with gpt-4o-mini);
replies are saved in WEREWOLF_LLM_CACHE, so a rerun of the same messages is free.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.werewolf import config  # noqa: E402
from agent.werewolf.listening import read_table  # noqa: E402
from agent.werewolf.llm_reader import LLMReader  # noqa: E402
from agent.werewolf.memory import ChatRecord, GameMemory  # noqa: E402


def logged_messages(folder: str) -> list[tuple[int, str, int]]:
    """(sender, text, table size) for each distinct public message from another player."""
    seen, out = set(), []
    for path in sorted(glob.glob(os.path.join(folder, "*.jsonl"))):
        me = re.search(r"seat(\d+)", path)
        me = int(me.group(1)) if me else None
        size = 12
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                players = ((event.get("state") or {}).get("raw") or {}).get("players")
                if isinstance(players, list) and players:
                    size = len(players)
                for m in event.get("new_messages") or []:
                    sender, text = m.get("sender"), (m.get("text") or "").strip()
                    if m.get("to") or sender is None or sender == me or not text:
                        continue
                    if (sender, text) not in seen:
                        seen.add((sender, text))
                        out.append((int(sender), text, size))
    return out


def facts(talk, sender: int) -> dict:
    claim = talk.claims.get(sender)
    return {
        "claim": claim is not None,
        "results": dict(claim.results) if claim else {},
        "accuses": {s: round(w, 2) for s, w in talk.accusations.get(sender, {}).items()},
        "manipulator": sender in talk.manipulators,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("logs", help="folder of game logs (*.jsonl)")
    parser.add_argument("--limit", type=int, default=0, help="read at most this many messages (0: all)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", default="logs/llm_reader_review.md")
    args = parser.parse_args()

    msgs = logged_messages(args.logs)
    if args.limit and len(msgs) > args.limit:
        msgs = random.Random(args.seed).sample(msgs, args.limit)
    print(f"{len(msgs)} messages")

    reader = LLMReader(enabled=True)
    config.LLM_MAX_CALLS_PER_GAME = 10**6  # an eval, not a game
    started = time.monotonic()
    rows, counts = [], {"claim": 0, "results": 0, "accuses": 0, "manipulator": 0}
    for i in range(0, len(msgs), config.LLM_MAX_BATCH):
        chunk = msgs[i : i + config.LLM_MAX_BATCH]
        memories = []
        for sender, text, size in chunk:
            m = GameMemory(my_seat=None, table_size=size, day=1)
            m.alive = set(range(size))
            m.messages = [ChatRecord(0, 1, sender, [], text)]
            memories.append(m)
        # One request for the chunk: put every message in one memory, then share the facts.
        batch = GameMemory(my_seat=None, table_size=12, day=1)
        batch.messages = [ChatRecord(j, 1, s, [], t) for j, (s, t, _) in enumerate(chunk)]
        stats = reader.update(batch, before_move=True)
        if stats and stats.get("error"):
            print("error:", stats)
            if reader.off_reason:
                reader.failures, reader.off_reason = 0, None  # keep going in an eval; the error is reported
        for m, (sender, text, _) in zip(memories, chunk):
            plain = facts(read_table(m), sender)
            m.llm_facts = batch.llm_facts
            merged = facts(read_table(m), sender)
            added = {k: merged[k] for k in counts if merged[k] != plain[k]}
            for k in added:
                counts[k] += 1
            if added:
                rows.append((sender, text, plain, merged))
        print(f"  {min(i + config.LLM_MAX_BATCH, len(msgs))}/{len(msgs)}  requests {reader.calls}", end="\r")
    seconds = time.monotonic() - started
    print()
    print(f"requests: {reader.calls}, {seconds:.0f} s ({seconds / max(reader.calls, 1):.1f} s per request)")
    print(f"messages where the LLM added something: {len(rows)} of {len(msgs)}")
    for k, v in counts.items():
        print(f"  {k:<12} {v}")

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(f"# LLM reader review: {len(rows)} of {len(msgs)} messages changed\n\n")
        f.write("For each message, mark whether what the LLM added is right (Y/N).\n\n")
        for n, (sender, text, plain, merged) in enumerate(rows, 1):
            f.write(f"## {n}. Player{sender}\n\n> {text}\n\n")
            f.write(f"- patterns: {json.dumps(plain)}\n- with LLM: {json.dumps(merged)}\n- correct? \n\n")
    print(f"review file: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
