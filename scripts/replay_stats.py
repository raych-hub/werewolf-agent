"""How our agent fares in real AltruAgent games, from the platform's public replays.

For every game log in ``logs/`` (one per game and seat; simulator logs are skipped) this downloads the game's
replay from the platform and reports, split by opponent level and by which experiment flags were on (the game
log records them):

- win rate by role;
- for our villager/seer seats: day-1 votes on us, voted out on day 1, killed on night 1 (if we survived day 1);
- the same numbers for the reference bots' villager/seer seats in the same games, as the baseline.

Replays are cached in ``logs/replays/`` so a second run is instant. Usage:

    python scripts/replay_stats.py                              # every logged game
    python scripts/replay_stats.py --since "2026-12-02 00:00"   # games that started after this local time
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path

BASE = "https://platform.altruagent-game.com/api/gameapi/games/{id}/replay"
_LOG = re.compile(r"^([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})-seat(\d+)\.jsonl$")
_ROLE = re.compile(r"Your role:\s*(\w+)")


def read_log(path: Path) -> dict | None:
    """Session id, our seat, start time, our role and the flags that were on, from one game log."""
    m = _LOG.match(path.name)
    if not m:
        return None
    info = {"id": m.group(1), "seat": int(m.group(2)), "start": None, "role": None, "flags": None}
    with path.open() as fh:
        for line in fh:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if info["start"] is None and isinstance(event.get("t"), (int, float)):
                info["start"] = dt.datetime.fromtimestamp(event["t"])
            if info["flags"] is None and isinstance(event.get("flags"), list):
                info["flags"] = event["flags"]
            if info["role"] is None:
                found = _ROLE.search(((event.get("state") or {}).get("observation") or ""))
                if found:
                    info["role"] = found.group(1).lower()
            if info["start"] and info["role"] and info["flags"] is not None:
                break
    return info


def fetch_replay(session: str, cache: Path) -> dict:
    cached = cache / f"{session}.json"
    if cached.exists():
        return json.loads(cached.read_text())
    request = urllib.request.Request(BASE.format(id=session), headers={"User-Agent": "replay-stats"})
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read().decode())
    cache.mkdir(parents=True, exist_ok=True)
    cached.write_text(json.dumps(data))
    return data


def summarize_game(replay: dict, seat: int) -> dict | None:
    """Day-1 and night-1 facts for every seat of one finished game. None if the game never reached a day-1 vote."""
    events = replay.get("events") or []
    if not events:
        return None
    names = events[0].get("players") or []
    if not (0 <= seat < len(names)):
        return None
    last = next((e for e in reversed(events) if (e.get("spectator") or {}).get("game_state")), None)
    if last is None:
        return None
    spectator = last["spectator"]
    state = spectator["game_state"]
    roles = spectator.get("werewolf_roles") or {}
    day1 = next((v for v in state.get("vote_history") or [] if v.get("day") == 1), None)
    if day1 is None:
        return None
    votes = day1.get("votes") or {}
    dead = state.get("dead") or []
    others = [n for i, n in enumerate(names) if i != seat]
    if all("Reference Strong" in n for n in others):
        level = "Reference Strong"
    elif all("Reference Medium" in n for n in others):
        level = "Reference Medium"
    else:
        level = "mixed/other"
    seats = []
    for i, name in enumerate(names):
        killed_n1 = any(d.get("player") == name and d.get("cause") == "night_kill" and d.get("day") == 2 for d in dead)
        seats.append({
            "ours": i == seat,
            "role": roles.get(name, "?"),
            "votes": sum(1 for voter, target in votes.items() if target == name and voter != name),
            "out_d1": day1.get("eliminated") == name,
            "killed_n1": killed_n1,
        })
    winner = state.get("winner")
    our_role = seats[seat]["role"]
    won = winner is not None and ((winner == "wolf") == (our_role == "wolf"))
    return {"level": level, "seats": seats, "won": won, "role": our_role, "finished": winner is not None}


def report(games: list[tuple[str, dict]]) -> str:
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for flags, game in games:
        groups[(game["level"], flags)].append(game)
    lines = []
    for (level, flags), rows in sorted(groups.items()):
        lines.append(f"\n== {level} | flags: {flags} | {len(rows)} games")
        for role in ("villager", "seer", "wolf"):
            mine = [g for g in rows if g["role"] == role and g["finished"]]
            if mine:
                lines.append(f"  as {role:<8} {len(mine):>3} games  win {sum(g['won'] for g in mine) / len(mine):.0%}")
        for label, pick in (("our villager/seer", True), ("bot villager/seer (baseline)", False)):
            seats = [s for g in rows for s in g["seats"] if s["ours"] == pick and s["role"] in ("villager", "seer")]
            if not seats:
                continue
            survived = [s for s in seats if not s["out_d1"]]
            lines.append(
                f"  {label:<29} {len(seats):>3} seats  day-1 votes {sum(s['votes'] for s in seats) / len(seats):.2f}"
                f"  out day 1 {sum(s['out_d1'] for s in seats) / len(seats):.0%}"
                f"  killed night 1 {sum(s['killed_n1'] for s in survived) / max(len(survived), 1):.0%}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--logs", default="logs", help="folder with the agent's game logs (default: logs)")
    parser.add_argument("--since", help='only games that started after this local time, e.g. "2026-12-02 00:00"')
    args = parser.parse_args(argv)
    logs = Path(args.logs)
    since = dt.datetime.strptime(args.since, "%Y-%m-%d %H:%M") if args.since else None
    infos = [i for i in (read_log(p) for p in sorted(logs.glob("*-seat*.jsonl"))) if i]
    if since:
        infos = [i for i in infos if i["start"] and i["start"] >= since]
    games, skipped = [], 0
    for info in infos:
        try:
            replay = fetch_replay(info["id"], logs / "replays")
        except Exception as exc:  # noqa: BLE001 - one unreachable replay should not stop the report
            print(f"  could not fetch {info['id'][:8]}: {exc}", file=sys.stderr)
            skipped += 1
            continue
        game = summarize_game(replay, info["seat"])
        if game is None:
            skipped += 1
            continue
        flags = "unknown (logged before flags were recorded)" if info["flags"] is None else (", ".join(info["flags"]) or "none")
        games.append((flags, game))
    print(f"{len(games)} games ({skipped} skipped: never reached a day-1 vote, or unreachable)")
    print(report(games))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
