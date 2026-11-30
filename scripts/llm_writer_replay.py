"""Replay real games through the LLM writer and list every line it rewords (v3).

    WEREWOLF_LLM_CACHE=logs/llm_cache_writer.json python scripts/llm_writer_replay.py ../werewolf-agent-v2/logs --games 20

Each log file in the folder is one game as one seat saw it, with the platform's own states. This feeds those states,
in order, to a fresh agent with the writer on. The opponents' messages are the real ones; our own lines differ from
the real game wherever the writer changed one. For every line the writer was asked about it writes the original
line, the writer's line, and whether it passed the checks, to a Markdown review file, so a person only reads the
rewrites. Needs OPENAI_API_KEY in .env and costs money (about $0.0003 a line with gpt-4o-mini).
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import random
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["WEREWOLF_LOG"] = "0"
os.environ["WEREWOLF_PAUSES"] = "0"
os.environ["WEREWOLF_LLM_WRITER"] = "1"

from altruagent import DecisionContext, GameState  # noqa: E402
from agent.werewolf import config  # noqa: E402
from agent.werewolf.llm_writer import LLMWriter  # noqa: E402
from agent.werewolf.player import WerewolfAgent  # noqa: E402
import re  # noqa: E402


def state_from(event: dict) -> GameState:
    raw = dict(event["state"]["raw"])
    if event["kind"] == "message":
        raw["new_messages"] = [
            {"seq": m["seq"], "sender": m["sender"], "recipients": m.get("to") or [], "content": m["text"], "type": "chat"}
            for m in event.get("new_messages") or []
        ]
    actions = []
    table = len(raw.get("players") or [])
    for label in event.get("legal") or []:
        seat = re.search(r"Player(\d+)", label)
        actions.append({"action_id": str(int(seat.group(1)) if seat else table), "label": label, "input": {}})
    legal = {"state_version": raw.get("state_version", 0), "actions": actions} if actions else None
    return GameState.from_mcp_state(raw, legal_actions=legal)


def replay(path: str) -> tuple[list[dict], str | None]:
    agent = WerewolfAgent(log=False, pauses=False, writer=LLMWriter(enabled=True))
    ctx, role = None, None
    for line in open(path, encoding="utf-8"):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("kind") not in ("message", "action") or "state" not in event:
            continue
        state = state_from(event)
        ctx = DecisionContext(session_id=os.path.basename(path), tournament_id=None, game_type="werewolf", agent_id="a", seat_position=state.raw.get("your_position"))
        try:
            if event["kind"] == "message":
                agent.choose_message(state, ctx)
            elif state.legal_actions:
                agent.choose_action(state, ctx)
        except Exception as exc:  # noqa: BLE001 - a replay problem, not a game
            print(f"  {os.path.basename(path)}: {exc!r}")
    role = agent.memory.role
    return agent.writer.history, role


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("logs", help="folder of game logs (*.jsonl)")
    parser.add_argument("--games", type=int, default=20, help="replay this many log files, chosen at random")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--out", default="logs/llm_writer_review.md")
    args = parser.parse_args()

    files = sorted(glob.glob(os.path.join(args.logs, "*.jsonl")))
    random.Random(args.seed).shuffle(files)
    files = files[: args.games]
    rows, outcome = [], Counter()
    for n, path in enumerate(files, 1):
        history, role = replay(path)
        for h in history:
            outcome["used" if h["used"] else "kept original"] += 1
            if not h["used"]:
                outcome["why: " + h["why"].split(":")[0]] += 1
            rows.append((os.path.basename(path)[:8], role, h))
        print(f"  {n}/{len(files)} games, {len(rows)} lines", end="\r")
    print()
    print(f"{len(files)} games, {len(rows)} lines the writer was asked about")
    for k, v in sorted(outcome.items()):
        print(f"  {k:<40} {v}")
    seconds = [h["seconds"] for _, _, h in rows if h["why"] != "cached"]
    if seconds:
        print(f"seconds per line: avg {sum(seconds) / len(seconds):.1f}, max {max(seconds):.1f} (limit {config.WRITER_TIMEOUT})")

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(f"# LLM writer review: {len(rows)} lines from {len(files)} replayed games\n\n")
        f.write("Mark each rewrite G (good), W (weaker than the original) or X (wrong or risky).\n\n")
        for n, (game, role, h) in enumerate(rows, 1):
            f.write(f"## {n}. game {game}, we were a {role}, kind {h['kind']}: {'USED' if h['used'] else 'kept original (' + h['why'] + ')'}\n\n")
            f.write(f"- original: {h['before']}\n- writer:   {h['after'] if h['used'] else '(rejected)'}\n- verdict: \n\n")
    print(f"review file: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
