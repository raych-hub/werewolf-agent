"""GameMemory: everything the agent knows about one Werewolf game.

Build step 2 of the protocol. ``update(state, context)`` is called on every
decision and reads three sources, in order of trust:

1. ``state.raw["game_state"]``: the public record (deaths with true roles,
   vote history), keyed by display name. Translated to seats with
   ``state.raw["players"]``, never by reading a seat out of a name.
2. ``state.observation``: our own role, fellow wolves and seer results, plus a
   text copy of the public record (used only when ``game_state`` is missing).
3. ``state.new_messages``: the current discussion window. It is emptied at each
   phase change, so messages are stored here as they arrive.

Nothing in this module makes decisions; policies read it.
"""

from __future__ import annotations

import random
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .model import VoteModel

from . import config

WOLF = "wolf"
SEER = "seer"
VILLAGER = "villager"

_SEAT = re.compile(r"Player(\d+)")
_ROLE = re.compile(r"Your role:\s*([A-Za-z]+)")
_FELLOW = re.compile(r"Your fellow wolves?:\s*(.*)")
_INVESTIGATIONS = re.compile(r"Your investigations:\s*(.*)")
_RESULT = re.compile(r"Player(\d+) is (wolf|villager)", re.IGNORECASE)
_HEADER = re.compile(r"Day (\d+) \| phase (\w+) \| alive (\d+)/(\d+)")
_LIVING = re.compile(r"^Living:\s*(.*)$", re.MULTILINE)
_DEAD_LINE = re.compile(r"day (\d+): Player(\d+) was (\w+) \(([^)]*)\)")
_CAUSES = {"killed at night": "night_kill", "eliminated by vote": "vote", "resigned": "resigned"}


@dataclass
class Death:
    seat: int
    role: str
    cause: str  # night_kill | vote | resigned
    day: int | None


@dataclass
class DayVote:
    day: int
    votes: dict[int, int | None]  # voter seat -> target seat, None = abstain
    eliminated: int | None


@dataclass
class ChatRecord:
    seq: int
    day: int | None
    sender: int
    recipients: list[int]
    content: str


@dataclass
class GameMemory:
    my_seat: int | None = None
    table_size: int = 0
    role: str | None = None
    allies: set[int] = field(default_factory=set)
    seer_results: dict[int, str] = field(default_factory=dict)
    name_to_seat: dict[str, int] = field(default_factory=dict)
    seat_to_name: dict[int, str] = field(default_factory=dict)
    alive: set[int] = field(default_factory=set)
    deaths: dict[int, Death] = field(default_factory=dict)
    votes: list[DayVote] = field(default_factory=list)
    day: int | None = None
    sub_phase: str | None = None  # night_wolf | night_seer | day_vote | None
    phase: str | None = None  # platform phase: messaging | moving
    messages: list[ChatRecord] = field(default_factory=list)
    eliminated: bool = False
    winner: str | None = None
    parse_problems: set[str] = field(default_factory=set)
    salt: str = ""  # the game's session id: seeds the tie-breaks
    _seen_seqs: set[int] = field(default_factory=set)

    vote_model: VoteModel | None = field(default=None, repr=False, compare=False)

    # ------------------------------------------------------------------ update

    def update(self, state: Any, context: Any = None) -> None:
        raw = getattr(state, "raw", None) or {}
        session = getattr(context, "session_id", None)
        if session and not self.salt:
            self.salt = str(session)
        self.phase = getattr(state, "phase", None)
        self.eliminated = bool(raw.get("eliminated", False))
        self._read_players(raw, context)
        self._read_private(getattr(state, "observation", "") or "")
        game_state = raw.get("game_state")
        if isinstance(game_state, dict):
            self._read_game_state(game_state)
        else:
            self._read_public_text(getattr(state, "observation", "") or "")
        self._read_messages(getattr(state, "new_messages", None) or [])

    def _read_players(self, raw: dict, context: Any) -> None:
        players = raw.get("players")
        if isinstance(players, list) and players:
            for entry in players:
                if isinstance(entry, dict) and isinstance(entry.get("position"), int):
                    seat = entry["position"]
                    name = str(entry.get("name", ""))
                    self.seat_to_name[seat] = name
                    if name:
                        self.name_to_seat[name] = seat
            self.table_size = max(self.table_size, len(self.seat_to_name))
        position = raw.get("your_position")
        if isinstance(position, int):
            self.my_seat = position
        elif self.my_seat is None and context is not None:
            seat = getattr(context, "seat_position", None)
            if isinstance(seat, int):
                self.my_seat = seat

    def _read_private(self, observation: str) -> None:
        match = _ROLE.search(observation)
        if match:
            self.role = match.group(1).lower()
        match = _FELLOW.search(observation)
        if match:
            self.allies = {int(s) for s in _SEAT.findall(match.group(1))} - {self.my_seat}
        match = _INVESTIGATIONS.search(observation)
        if match:
            for seat, result in _RESULT.findall(match.group(1)):
                self.seer_results[int(seat)] = result.lower()
        header = _HEADER.search(observation)
        if header:
            self.table_size = max(self.table_size, int(header.group(4)))
            # game_state, read next, overrides these when it is present.
            self.day = int(header.group(1))
            self.sub_phase = header.group(2)

    def _seat_of(self, name: Any) -> int | None:
        if name is None:
            return None
        seat = self.name_to_seat.get(str(name))
        if seat is None:
            self.parse_problems.add(f"unknown player name {name!r}")
        return seat

    def _read_game_state(self, game_state: dict) -> None:
        self.day = game_state.get("day", self.day)
        self.sub_phase = game_state.get("phase")
        self.winner = game_state.get("winner")
        alive = game_state.get("alive")
        if isinstance(alive, list):
            seats = {self._seat_of(name) for name in alive}
            self.alive = {s for s in seats if s is not None}
        for entry in game_state.get("dead") or []:
            seat = self._seat_of(entry.get("player"))
            if seat is not None:
                self.deaths[seat] = Death(seat, str(entry.get("role", "")).lower(), str(entry.get("cause", "")), entry.get("day"))
        votes = []
        for entry in game_state.get("vote_history") or []:
            ballots: dict[int, int | None] = {}
            for voter, target in (entry.get("votes") or {}).items():
                voter_seat = self._seat_of(voter)
                if voter_seat is None:
                    continue
                ballots[voter_seat] = None if target in (None, "abstain") else self._seat_of(target)
            votes.append(DayVote(int(entry.get("day", 0)), ballots, self._seat_of(entry.get("eliminated"))))
        self.votes = votes
        if not self.alive and self.table_size:
            self.alive = set(range(self.table_size)) - set(self.deaths)

    def _read_public_text(self, observation: str) -> None:
        """Fallback when ``game_state`` is missing: deaths and living seats from text."""
        living = _LIVING.search(observation)
        if living:
            self.alive = {int(s) for s in _SEAT.findall(living.group(1))}
        for day, seat, role, cause in _DEAD_LINE.findall(observation):
            self.deaths[int(seat)] = Death(int(seat), role.lower(), _CAUSES.get(cause, cause), int(day))

    def _read_messages(self, messages: list) -> None:
        for message in messages:
            seq = getattr(message, "index", None)
            if seq in self._seen_seqs or getattr(message, "type", "chat") != "chat":
                continue
            self._seen_seqs.add(seq)
            self.messages.append(
                ChatRecord(seq, self.day, int(message.sender), list(message.recipients), str(message.content))
            )

    # ----------------------------------------------------------------- derived

    @property
    def wolves_total(self) -> int:
        total = config.default_wolf_count(self.table_size)
        if self.role == WOLF:
            total = max(total, 1 + len(self.allies))
        return total

    @property
    def wolves_dead(self) -> int:
        return sum(1 for d in self.deaths.values() if d.role == WOLF)

    @property
    def wolves_left(self) -> int:
        return max(0, self.wolves_total - self.wolves_dead)

    @property
    def villagers_left(self) -> int:
        """Living non-wolves (the seer counts as a villager)."""
        return max(0, len(self.alive) - self.wolves_left)

    @property
    def margin(self) -> int:
        """Living villagers minus living wolves (see the Build Protocol, section 1)."""
        return self.villagers_left - self.wolves_left

    @property
    def no_elimination_streak(self) -> int:
        """Days in a row, up to the last finished vote, that ended with nobody out.

        A day on which someone resigned resets the count (platform rule).
        """
        resign_days = {d.day for d in self.deaths.values() if d.cause == "resigned"}
        streak = 0
        for vote in sorted(self.votes, key=lambda v: v.day):
            streak = 0 if (vote.eliminated is not None or vote.day in resign_days) else streak + 1
        return streak

    def known_role(self, seat: int) -> str | None:
        """A role we know for certain: deaths, ourselves, our fellow wolves, seer checks."""
        if seat in self.deaths:
            return self.deaths[seat].role
        if seat == self.my_seat:
            return self.role
        if self.role == WOLF and seat in self.allies:
            return WOLF
        return self.seer_results.get(seat)

    def tiebreak(self, seat: int, shared: bool = False) -> float:
        """Sort key (higher wins) that settles ties between equal scores. A stable pseudo-random number
        for each seat, so the same game always breaks the same tie the same way. ``shared=True`` gives
        every wolf at the table the same numbers (used for kills, so wolves agree without talking)."""
        if not config.RANDOM_TIEBREAKS:
            return -float(seat)
        who = "wolves" if shared else f"seat{self.my_seat}"
        return random.Random(f"{self.salt}|{who}|{seat}").random()

    def messages_today(self) -> list[ChatRecord]:
        return [m for m in self.messages if m.day == self.day]

    def label(self, seat: int) -> str:
        return f"Player{seat}"


def target_seat(action: Any) -> int | None:
    """The seat a legal action points at, or None for abstain."""
    if (getattr(action, "label", None) or "").strip().lower() == "abstain":
        return None
    try:
        return int(action.action_id)
    except (TypeError, ValueError):
        return None


def abstain_action(legal_actions: list) -> Any | None:
    for action in legal_actions:
        if target_seat(action) is None and (action.label or "").strip().lower() == "abstain":
            return action
    return None
