"""Review a Werewolf seat's decisions from a local match transcript."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace

from altruagent import GameState, LegalAction

from .listening import read_table
from .memory import SEER, VILLAGER, WOLF, ChatRecord, GameMemory, target_seat

PHASE_LABELS = {"day_vote": "Vote", "night_seer": "Investigation", "night_wolf": "Night target"}


@dataclass
class Move:
    phase: str
    day: int | None
    target: int | None
    confirmed_role: str | None
    confirmed_wolves: list[int]
    label: str


@dataclass
class Review:
    memory: GameMemory = field(default_factory=GameMemory)
    moves: list[Move] = field(default_factory=list)
    chats: list[ChatRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    summary: str | None = None
    agent: str = "unknown"
    public_chats: int = 0
    private_chats: int = 0


def read_review(path: Path) -> Review:
    review = Review()
    memory = review.memory
    actions: list[LegalAction] = []
    seat = None
    pending = None
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                review.errors.append("Unreadable log line")
                continue
            event = record.get("event")
            tool = record.get("tool")
            if event == "worker_started":
                if record.get("game_type") not in (None, "werewolf"):
                    raise ValueError("This log is for a different game.")
                review.agent = record.get("agent") or "unknown"
                pending = None
            elif event == "seat_granted":
                seat = record.get("seat_position")
            elif event == "match_finished":
                review.summary = record.get("summary")
            elif event == "tool_request":
                pending = (tool, record.get("arguments") or {})
            elif event in ("tool_error", "worker_error", "grant_error"):
                error = record.get("error_code") or record.get("error_type")
                review.errors.append(f"{tool or event}: {error}")
                pending = None
            elif event == "tool_response":
                result = record.get("result") or {}
                if pending and pending[0] == tool:
                    _record_submission(review, tool, pending[1], result, actions)
                pending = None
                state = result if tool in ("get_game_state", "wait_for_update") else result.get("state")
                if isinstance(state, dict):
                    parsed = GameState.from_mcp_state(state)
                    memory.update(parsed, SimpleNamespace(seat_position=seat))
                    actions = parsed.legal_actions
                elif tool == "get_legal_actions":
                    actions = [LegalAction.from_dict(action) for action in result.get("actions") or []]
    return review


def _record_submission(review: Review, tool: str, args: dict, result: dict, actions: list[LegalAction]) -> None:
    if result.get("accepted") is False:
        review.errors.append(f"{tool}: server reported accepted=false")
        return
    memory = review.memory
    if tool == "play_action" and memory.sub_phase:
        action_id = args.get("action_id")
        action = next((a for a in actions if a.action_id == action_id), None)
        # A Werewolf action ID points to a seat or the abstain slot after the last seat.
        try:
            number = int(action_id)
        except (TypeError, ValueError):
            number = None
        named_seat = number if number in memory.seat_to_name else None
        target = target_seat(action) if action else named_seat
        label = action.label if action else None
        if not label:
            if target is not None:
                label = _player(target)
            elif memory.table_size and number == memory.table_size:
                label = "Abstain"
            else:
                label = "Unknown action"
        review.moves.append(Move(
            memory.sub_phase, memory.day, target,
            memory.known_role(target) if target is not None else None,
            sorted(s for s in memory.alive if s != memory.my_seat and memory.known_role(s) == WOLF),
            label,
        ))
    if tool == "send_message" and args.get("message_type") == "chat":
        if args.get("recipients"):
            review.private_chats += 1
        else:
            review.public_chats += 1
            if memory.my_seat is not None:
                review.chats.append(ChatRecord(
                    len(review.chats), memory.day, memory.my_seat, [], args.get("content") or ""
                ))


def render(review: Review) -> str:
    memory = review.memory
    commitments = read_table(GameMemory(my_seat=memory.my_seat, messages=review.chats)).commitments
    day_votes = {vote.day: vote for vote in memory.votes}
    lines = [
        f"Agent: {review.agent}",
        f"Role: {memory.role or 'unknown'} | {review.summary or 'No final result in this log'}",
        f"Chats submitted: {review.public_chats} public, {review.private_chats} private",
    ]
    if review.agent in ("agent.agent", "agent.agent:create_agent"):
        lines.append("The starter picks the first legal move and ends discussion without sending a chat.")
    if not review.moves:
        lines.append("No completed move submissions found.")
    for move in review.moves:
        phase = PHASE_LABELS.get(move.phase, move.phase)
        lines.append(f"{phase}, day {move.day if move.day is not None else '?'}: {move.label}")
        details: list[str] = []
        if move.phase == "day_vote":
            vote = day_votes.get(move.day)
            if vote and memory.my_seat in vote.votes:
                ballot = vote.votes[memory.my_seat]
                if ballot != move.target:
                    details.append(f"The public tally shows {_player(ballot)} as the recorded vote.")
                if vote.eliminated is None:
                    details.append("The table eliminated nobody.")
                else:
                    role = memory.known_role(vote.eliminated)
                    details.append(f"The table eliminated Player{vote.eliminated}" + (f" ({role})." if role else "."))
            if move.target is not None:
                role = memory.known_role(move.target)
                if move.confirmed_role:
                    details.append(f"The agent already knew the target's role or alignment ({move.confirmed_role}).")
                elif role:
                    details.append(f"Later evidence identified the target as {role}.")
                else:
                    details.append("The target's role is unconfirmed in this log.")
            if memory.role in (SEER, VILLAGER) and move.confirmed_wolves:
                if move.target in move.confirmed_wolves:
                    details.append("The vote followed confirmed evidence of a living wolf.")
                else:
                    names = ", ".join(f"Player{s}" for s in move.confirmed_wolves)
                    details.append(f"Review this vote: the agent had confirmed living wolf evidence on {names}.")
            announced = commitments.get((move.day, memory.my_seat), [])
            if announced:
                if announced[-1] == move.target:
                    details.append("The vote matched the last explicit public commitment.")
                else:
                    details.append(f"Review the change from the last explicit public commitment, Player{announced[-1]}.")
        elif move.phase == "night_seer" and move.target is not None:
            if move.confirmed_role:
                details.append(f"Review the repeat check: the target was already known as {move.confirmed_role}.")
            finding = memory.seer_results.get(move.target)
            if finding:
                details.append(f"The investigation record shows {finding}.")
        elif move.phase == "night_wolf" and move.target is not None:
            victim = next((d for d in memory.deaths.values() if d.cause == "night_kill" and d.day == move.day), None)
            if victim:
                details.append(f"The pack eliminated Player{victim.seat} ({victim.role}) that night.")
        lines.extend(f"  - {detail}" for detail in details)
    if review.errors:
        lines.append("Logged errors: " + ", ".join(review.errors))
    return "\n".join(lines)


def _player(seat: int | None) -> str:
    return "abstain" if seat is None else f"Player{seat}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, nargs="?", help="match transcript (defaults to the newest local Werewolf log)")
    args = parser.parse_args()
    paths = [args.log] if args.log else sorted(
        Path("logs/matches").glob("*.jsonl"), key=lambda path: path.stat().st_mtime, reverse=True
    )
    for path in paths:
        try:
            review = read_review(path)
        except ValueError as exc:
            if args.log:
                parser.error(str(exc))
            continue
        except OSError as exc:
            parser.error(str(exc))
        print(f"Match log: {path}\n{render(review)}")
        return
    parser.error("No local Werewolf match log found. Play a Testing match first.")


if __name__ == "__main__":
    main()
