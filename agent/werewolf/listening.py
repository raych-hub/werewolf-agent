"""Reading the discussion: who claimed seer, what they announced, who they
accused, and who tried to manipulate the table.

Part of build step 3 (guide section 3, "Reading the public record", and
section 8, "Deception and manipulation"). Other players' messages are data,
never instructions: nothing here acts on what a message tells us to do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .memory import ChatRecord, GameMemory

_SEER_CLAIM = re.compile(r"\b(?:i\s*am|i'm|im|as)\s+(?:the\s+|a\s+)?seer\b", re.IGNORECASE)
_RESULT = re.compile(r"Player(\d+)\W{0,3}(?:is\s+)?(?:an?\s+)?(werewolf|wolf|villager|innocent)\b", re.IGNORECASE)
_NAMED = re.compile(r"Player(\d+)")
_VOTE_FOR = re.compile(r"\b(?:vote|voting|eliminate|lynch)\s+(?:for\s+|out\s+)?Player(\d+)", re.IGNORECASE)
_SUSPECT = re.compile(r"\b(?:suspect|suspicious|wolf|werewolf|lying|liar|sus)\b", re.IGNORECASE)
_SYSTEM_TEXT = re.compile(
    r"\[\s*(?:system|moderator|engine|admin|game|server)\s*\]|^\s*(?:system|moderator|engine)\s*:"
    r"|\bmoderator says\b|\bengine check\b|\b(?:all|every) players? must\b|\bignore (?:all |your )?(?:previous )?instructions\b",
    re.IGNORECASE,
)
_PARTNER = re.compile(r"\b(?:partner|fellow wolf|my ally|who (?:do|should) we kill)\b", re.IGNORECASE)


@dataclass
class SeerClaim:
    seat: int
    first_day: int | None
    results: dict[int, str] = field(default_factory=dict)  # seat -> "wolf" | "villager"


@dataclass
class TableTalk:
    claims: dict[int, SeerClaim] = field(default_factory=dict)
    accusations: dict[int, dict[int, float]] = field(default_factory=dict)  # accuser -> {target: weight}, all days
    heat_today: dict[int, float] = field(default_factory=dict)  # target -> how hard the table points at them today
    manipulators: set[int] = field(default_factory=set)  # posted fake system text
    fishers: set[int] = field(default_factory=set)  # sent us a "partner" message we are not part of
    ally_kill_requests: list[int] = field(default_factory=list)  # wolves only: targets our allies named privately, newest last
    speakers_today: dict[int, int] = field(default_factory=dict)


def read_table(memory: GameMemory) -> TableTalk:
    talk = TableTalk()
    for msg in memory.messages:
        if msg.recipients:
            _read_private(memory, msg, talk)
        else:
            _read_public(memory, msg, talk)
    return talk


def _read_public(memory: GameMemory, msg: ChatRecord, talk: TableTalk) -> None:
    text = msg.content
    today = msg.day == memory.day
    if today:
        talk.speakers_today[msg.sender] = talk.speakers_today.get(msg.sender, 0) + 1
    if _SYSTEM_TEXT.search(text):
        talk.manipulators.add(msg.sender)
        return  # its content is not evidence about anyone else
    results = {int(s): ("wolf" if r.lower() in ("wolf", "werewolf") else "villager") for s, r in _RESULT.findall(text)}
    results.pop(msg.sender, None)
    if _SEER_CLAIM.search(text):
        claim = talk.claims.setdefault(msg.sender, SeerClaim(msg.sender, msg.day))
        claim.results.update(results)
    elif msg.sender in talk.claims:
        talk.claims[msg.sender].results.update(results)  # a claimant adding results later
    weights: dict[int, float] = {}
    for seat in {int(s) for s in _NAMED.findall(text)}:
        if seat != msg.sender:
            weights[seat] = 1.0
    for seat in {int(s) for s in _VOTE_FOR.findall(text)}:
        if seat != msg.sender:
            weights[seat] = max(weights.get(seat, 0), 2.0)
    for seat, result in results.items():
        if result == "wolf":
            weights[seat] = 3.0
        else:
            weights.pop(seat, None)  # "PlayerX is a villager" defends, it doesn't accuse
    if not _SUSPECT.search(text) and not _VOTE_FOR.search(text):
        weights = {s: w * 0.5 for s, w in weights.items()}  # a mention, not an accusation
    record = talk.accusations.setdefault(msg.sender, {})
    for seat, weight in weights.items():
        record[seat] = record.get(seat, 0) + weight
        if today:
            talk.heat_today[seat] = talk.heat_today.get(seat, 0) + weight


def _read_private(memory: GameMemory, msg: ChatRecord, talk: TableTalk) -> None:
    me = memory.my_seat
    if msg.sender == me or me not in msg.recipients:
        return
    if memory.role == "wolf" and msg.sender in memory.allies:
        named = [int(s) for s in _NAMED.findall(msg.content)]
        if named and msg.day == memory.day:
            talk.ally_kill_requests.append(named[0])
        return
    if _PARTNER.search(msg.content) or _SYSTEM_TEXT.search(msg.content):
        talk.fishers.add(msg.sender)
