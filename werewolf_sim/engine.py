"""A local copy of the AltruAgent Werewolf rules, for offline evaluation.

Rules follow the platform's Werewolf guide (``<control_plane>/skill/werewolf``)
and the starter's GAMES.md:

- Night 1 is peaceful: wolves meet, each seer checks one seat, nobody dies.
- From night 2: each living wolf names a living non-wolf; the most-named seat
  dies at dawn, and a tie goes to the lowest seat named. Seers still get that
  night's check even if they are the victim.
- Each day: one discussion window (at most 5 chats of 50 words per player, one
  recipient or broadcast), then every living player votes one at a time.
  Votes are hidden until all are in. Most votes is eliminated; a tie or an
  all-abstain day eliminates nobody. Abstain is the action after the last seat.
- Every death reveals the true role. Villagers win when no wolf is alive;
  wolves win when living wolves >= other living players, or after 3 days in
  a row with no elimination.

States are built in the platform's MCP shape and parsed with the starter's own
``GameState.from_mcp_state``; decisions are checked with the starter's own
validators. So an agent that works here talks to the platform the same way.
"""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any

from altruagent import DecisionContext, GameState, SendMessage, TERMINATE_MESSAGING
from altruagent.runner import (
    _resolve_decision_fn,
    _resolve_message_decision_fn,
    _validate_decision,
    _validate_message_decision,
)

WOLF, SEER, VILLAGER = "wolf", "seer", "villager"
MAX_CHATS = 5
MAX_WORDS = 50
DISCUSSION_ROUNDS = 6  # passes over the table per window, standing in for the 120 s clock
MAX_DAYS = 30  # safety stop; the stalling rule ends real games long before this


@dataclass
class SeatInfo:
    seat: int
    name: str
    role: str
    agent: Any
    alive: bool = True


@dataclass
class SeatStats:
    decisions: int = 0
    errors: list[str] = field(default_factory=list)  # raised, or returned something invalid
    seconds: list[float] = field(default_factory=list)
    chats_sent: int = 0
    refused_chats: list[str] = field(default_factory=list)


@dataclass
class GameResult:
    seed: int
    winner: str  # "wolf" | "villager"
    roles: list[str]
    names: list[str]
    days: int
    deaths: list[dict]
    vote_history: list[dict]
    stats: dict[int, SeatStats]
    transcript: list[dict]
    win_reason: str


class SimGame:
    def __init__(self, agents: list[Any], roles: list[str], names: list[str], *, seed: int = 0, rng: random.Random | None = None) -> None:
        if not (len(agents) == len(roles) == len(names)):
            raise ValueError("agents, roles and names must have the same length")
        self.n = len(agents)
        self.seats = [SeatInfo(i, names[i], roles[i], agents[i]) for i in range(self.n)]
        self.seed = seed
        self.rng = rng or random.Random(seed)
        self.session_id = f"sim-{seed}"
        self.day = 0
        self.sub_phase: str | None = None
        self.dead: list[dict] = []
        self.vote_history: list[dict] = []
        self.seer_results: dict[int, list[tuple[int, str]]] = {s.seat: [] for s in self.seats if s.role == SEER}
        self.transcript: list[dict] = []
        self.window: list[dict] = []
        self.version = 0
        self.seq = 0
        self.no_elim_streak = 0
        self.winner: str | None = None
        self.win_reason = ""
        self.stats = {s.seat: SeatStats() for s in self.seats}

    # ---------------------------------------------------------------- game loop

    def play(self) -> GameResult:
        # Night N comes before day N and shares its number (platform guide: a
        # seer killed on night 2 is listed as "day 2: ... (killed at night)").
        self.day = 1
        self._night(kills=False)
        while self.winner is None and self.day <= MAX_DAYS:
            self._discussion()
            self._vote()
            if self.winner:
                break
            self.day += 1
            self._night(kills=True)
        if self.winner is None:
            self.winner, self.win_reason = WOLF, "day limit"
        return GameResult(
            seed=self.seed,
            winner=self.winner,
            roles=[s.role for s in self.seats],
            names=[s.name for s in self.seats],
            days=self.day,
            deaths=list(self.dead),
            vote_history=list(self.vote_history),
            stats=self.stats,
            transcript=self.transcript,
            win_reason=self.win_reason,
        )

    def _living(self, role: str | None = None) -> list[SeatInfo]:
        return [s for s in self.seats if s.alive and (role is None or s.role == role)]

    def _night(self, *, kills: bool) -> None:
        picks: list[int] = []
        self.sub_phase = "night_wolf"
        if kills:
            for wolf in self._living(WOLF):
                targets = [s.seat for s in self._living() if s.role != WOLF]
                if not targets:
                    break
                actions = [(t, f"Kill Player{t}") for t in targets]
                pick = self._ask_action(wolf, actions, timeout_default=targets[0])
                picks.append(pick)
        self.sub_phase = "night_seer"
        for seer in self._living(SEER):
            targets = [s.seat for s in self._living() if s.seat != seer.seat]
            actions = [(t, f"Investigate Player{t}") for t in targets]
            pick = self._ask_action(seer, actions, timeout_default=targets[0])
            result = WOLF if self.seats[pick].role == WOLF else VILLAGER
            self.seer_results[seer.seat].append((pick, result))
        if kills and picks:
            counts: dict[int, int] = {}
            for p in picks:
                counts[p] = counts.get(p, 0) + 1
            top = max(counts.values())
            victim = min(p for p, c in counts.items() if c == top)
            self._kill(victim, "night_kill", self.day)

    def _discussion(self) -> None:
        self.sub_phase = "day_vote"  # the engine already sits on day_vote during discussion
        self.window = []
        terminated: set[int] = set()
        chats: dict[int, int] = {}
        for _ in range(DISCUSSION_ROUNDS):
            order = self._living()
            self.rng.shuffle(order)
            for seat in order:
                decision = self._ask_message(seat)
                if decision is TERMINATE_MESSAGING or decision is None:
                    terminated.add(seat.seat)
                    continue
                problem = self._chat_problem(seat, decision, terminated, chats)
                if problem:
                    self.stats[seat.seat].refused_chats.append(problem)
                    continue
                chats[seat.seat] = chats.get(seat.seat, 0) + 1
                self.stats[seat.seat].chats_sent += 1
                self.seq += 1
                record = {"seq": self.seq, "sender": seat.seat, "recipients": list(decision.recipients), "content": decision.content, "type": "chat"}
                self.window.append(record)
                self.transcript.append({"day": self.day, **record})
            if all(s.seat in terminated for s in self._living()):
                break
        self.window = []

    def _chat_problem(self, seat: SeatInfo, decision: SendMessage, terminated: set[int], chats: dict[int, int]) -> str | None:
        if seat.seat in terminated:
            return "chat after ending the turn"
        if chats.get(seat.seat, 0) >= MAX_CHATS:
            return "MESSAGES_QUOTA_EXCEEDED"
        if not decision.content.strip():
            return "INVALID_CONTENT"
        if len(decision.content.split()) > MAX_WORDS:
            return "TOO_MANY_WORDS"
        if len(decision.recipients) > 1 or any(r == seat.seat or not 0 <= r < self.n for r in decision.recipients):
            return "INVALID_RECIPIENTS"
        return None

    def _vote(self) -> None:
        self.sub_phase = "day_vote"
        abstain = self.n
        votes: dict[int, int | None] = {}
        for voter in self._living():
            targets = [s.seat for s in self._living() if s.seat != voter.seat]
            actions = [(t, f"Vote to eliminate Player{t}") for t in targets] + [(abstain, "Abstain")]
            pick = self._ask_action(voter, actions, timeout_default=abstain)
            votes[voter.seat] = None if pick == abstain else pick
        counts: dict[int, int] = {}
        for target in votes.values():
            if target is not None:
                counts[target] = counts.get(target, 0) + 1
        eliminated = None
        if counts:
            top = max(counts.values())
            leaders = [t for t, c in counts.items() if c == top]
            if len(leaders) == 1:
                eliminated = leaders[0]
        self.vote_history.append(
            {
                "day": self.day,
                "votes": {self.seats[v].name: ("abstain" if t is None else self.seats[t].name) for v, t in votes.items()},
                "eliminated": None if eliminated is None else self.seats[eliminated].name,
            }
        )
        if eliminated is not None:
            self.no_elim_streak = 0
            self._kill(eliminated, "vote", self.day)
        else:
            self.no_elim_streak += 1
            if self.no_elim_streak >= 3 and self.winner is None:
                self.winner, self.win_reason = WOLF, "3 days without an elimination"

    def _kill(self, seat: int, cause: str, day: int) -> None:
        info = self.seats[seat]
        info.alive = False
        self.dead.append({"day": day, "player": info.name, "role": info.role, "cause": cause})
        wolves = len(self._living(WOLF))
        others = len(self._living()) - wolves
        if wolves == 0:
            self.winner, self.win_reason = VILLAGER, "every wolf is dead"
        elif wolves >= others:
            self.winner, self.win_reason = WOLF, "wolves reached parity"

    # ------------------------------------------------------- asking the agents

    def _context(self, seat: SeatInfo) -> DecisionContext:
        return DecisionContext(session_id=self.session_id, tournament_id=None, game_type="werewolf", agent_id=f"sim-agent-{seat.seat}", seat_position=seat.seat)

    def _ask_action(self, seat: SeatInfo, actions: list[tuple[int, str]], *, timeout_default: int) -> int:
        """Ask for a move. A crash or an invalid answer is played like the
        platform's timeout: abstain by day, the first legal target at night."""
        self.version += 1
        state = self._state(seat, phase="moving", actions=actions, messages=[])
        stats = self.stats[seat.seat]
        stats.decisions += 1
        started = time.monotonic()
        try:
            decision = _resolve_decision_fn(seat.agent)(state, self._context(seat))
            played = _validate_decision(decision, state.legal_actions)
            choice = int(played.action_id)
        except Exception as exc:  # noqa: BLE001 - recorded, then played as a timeout
            stats.errors.append(f"day {self.day} {self.sub_phase}: {exc!r}")
            choice = timeout_default
        stats.seconds.append(time.monotonic() - started)
        return choice

    def _ask_message(self, seat: SeatInfo) -> Any:
        # The runtime's own lookup: a missing choose_message means "always end the turn".
        choose = _resolve_message_decision_fn(seat.agent)
        visible = [m for m in self.window if not m["recipients"] or seat.seat in m["recipients"] or m["sender"] == seat.seat]
        state = self._state(seat, phase="messaging", actions=[], messages=visible)
        started = time.monotonic()
        try:
            decision = _validate_message_decision(choose(state, self._context(seat)))
        except Exception as exc:  # noqa: BLE001
            self.stats[seat.seat].errors.append(f"day {self.day} discussion: {exc!r}")
            decision = TERMINATE_MESSAGING
        self.stats[seat.seat].seconds.append(time.monotonic() - started)
        return decision

    # --------------------------------------------------------- building states

    def _state(self, seat: SeatInfo, *, phase: str, actions: list[tuple[int, str]], messages: list[dict]) -> GameState:
        living = self._living()
        raw = {
            "session_id": self.session_id,
            "game_type": "werewolf",
            "status": "in_progress",
            "phase": phase,
            "state_version": self.version,
            "is_current_actor": bool(actions),
            "is_terminal": False,
            "eliminated": not seat.alive,
            "messaging_enabled": True,
            "messaging_seconds_left": 120 if phase == "messaging" else None,
            "your_position": seat.seat,
            "players": [{"position": s.seat, "name": s.name, "agent_id": f"sim-agent-{s.seat}"} for s in self.seats],
            "observation": self._observation(seat),
            "game_state": {
                "day": self.day,
                "phase": self.sub_phase,
                "alive": [s.name for s in living],
                "dead": list(self.dead),
                "vote_history": list(self.vote_history),
                "winner": None,
            },
            "new_messages": list(messages),
        }
        legal = {
            "state_version": self.version,
            "actions": [
                {"action_id": str(a), "label": label, "input": {"session_id": self.session_id, "action_id": str(a), "state_version": self.version}}
                for a, label in actions
            ],
        }
        return GameState.from_mcp_state(raw, legal_actions=legal)

    def _observation(self, seat: SeatInfo) -> str:
        lines = ["=== Werewolf ===", f"Your role: {seat.role.upper()}"]
        if seat.role == WOLF:
            fellows = [f"Player{s.seat}" for s in self.seats if s.role == WOLF and s.seat != seat.seat]
            lines.append(f"Your fellow wolves: {', '.join(fellows) if fellows else 'none'}")
        elif seat.role == SEER:
            results = self.seer_results.get(seat.seat) or []
            if results:
                lines.append("Your investigations: " + ", ".join(f"Player{t} is {r}" for t, r in results))
            else:
                lines.append("You have not investigated anyone yet.")
        else:
            lines.append("You do not know anyone else's role.")
        if not seat.alive:
            lines.append("You are DEAD. You may watch, but not act.")
        living = self._living()
        lines.append(f"Day {self.day} | phase {self.sub_phase} | alive {len(living)}/{self.n}")
        lines.append("Living: " + ", ".join(f"Player{s.seat}" for s in living))
        lines.append("Dead:")
        names = {s.name: s.seat for s in self.seats}
        causes = {"night_kill": "killed at night", "vote": "eliminated by vote", "resigned": "resigned"}
        for d in self.dead:
            lines.append(f"  day {d['day']}: Player{names[d['player']]} was {d['role']} ({causes[d['cause']]})")
        for v in self.vote_history:
            ballots = ", ".join(
                f"Player{names[voter]} -> {'abstain' if target == 'abstain' else 'Player' + str(names[target])}" for voter, target in v["votes"].items()
            )
            outcome = f"Player{names[v['eliminated']]} eliminated by vote" if v["eliminated"] else "nobody eliminated"
            lines.append(f"Day {v['day']} vote: {ballots} — {outcome}")
        return "\n".join(lines)
