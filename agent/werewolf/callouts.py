"""Words versus votes: who said they would vote for one seat and then voted for another.

Votes are public once everyone has cast them, so "Player1 said Player3, voted Player0" is a checkable fact.
Only first-person statements count ("I'll vote Player3", "my vote goes to Player3"); an accusation such as
"Player3 should be voted out" is not a promise about our own vote."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .listening import _norm
from .memory import GameMemory

_HEDGED = re.compile(r"\b(?:if|whether|maybe|perhaps|suppose|unless|might)\b[^.!?;]{0,40}$", re.IGNORECASE)
_INTENT = re.compile(
    r"\b(?:i\s*(?:'ll|will|am|'m)?\s*(?:going\s+to\s+)?(?:vote|voting)|my\s+vote\s+(?:goes\s+)?(?:is\s+)?)"
    r"\s*(?:for\s+|to\s+|on\s+)?(?:eliminate\s+|out\s+)?Player(\d+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Mismatch:
    day: int
    seat: int  # who said one thing and did another
    said: int
    voted: int
    share: float  # share of that day's voters who did the same


def stated_votes(memory: GameMemory, day: int) -> dict[int, int]:
    """Sender -> the seat they last said they would vote for on ``day`` (public messages only)."""
    said: dict[int, int] = {}
    for msg in sorted(memory.messages, key=lambda m: m.seq):
        if msg.day != day or msg.recipients:
            continue
        text = _norm(msg.content)
        for m in _INTENT.finditer(text):
            if _HEDGED.search(text[max(0, m.start() - 50) : m.start()]):
                continue  # "if nobody speaks I'll vote Player3" is not a promise
            seat = int(m.group(1))
            if seat != msg.sender:
                said[msg.sender] = seat
    return said


def vote_mismatches(memory: GameMemory) -> list[Mismatch]:
    """Every (day, voter) whose public vote differs from the seat they said they would vote for."""
    out: list[Mismatch] = []
    for vote in memory.votes:
        cast = {v: t for v, t in vote.votes.items() if t is not None}
        if not cast:
            continue
        said = stated_votes(memory, vote.day)
        bad = [(v, said[v], t) for v, t in cast.items() if v in said and said[v] != t]
        share = len(bad) / len(cast)
        out.extend(Mismatch(vote.day, v, s, t, share) for v, s, t in bad)
    return out
