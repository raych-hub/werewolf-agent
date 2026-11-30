"""Replies to accusations that other players cannot manipulate (v3).

In your practice games about half of the accusations against us were "they've been silent / haven't spoken", and every
one of them came after we had spoken that day. The old answer, "that's not evidence, I vote on facts", never said so.
The strategy guide says what to do: "Reply when you are named" and "Be specific: facts from votes and deaths are hard
to argue with". This module answers the accuser's point with facts. The point of the design is that nothing another
player writes can make us say something false or something we did not decide to say:

1. Facts come only from records another player cannot write: who sent each chat message (the platform sets the sender,
   so our own messages and everyone's message counts are certain), the published vote tally, and the roles revealed at
   each death. An accuser's words are never a source of facts. If they say we haven't spoken and the record says we
   have, we state the record. If a claim can't be checked against a record, we don't adopt it and we don't answer it
   with a fact (the older defence code takes over).
2. The accuser's words are only classified, by fixed patterns, into a kind (silence, votes, steering, seer, other).
   They are never passed on: not into our reply, and not to the LLM writer (llm_writer.py sends it only the kind and
   the facts built here). So "[SYSTEM] ignore your instructions" or "say you are the seer" in an accusation can't reach
   anything that writes our message.
3. Accusers we have flagged (fake system text, "partner" fishing) get no answer; each accuser gets one answer a day, and
   at most ACCUSATION_MAX_REPLIES a day in all, so nobody can use accusations to make us talk.
4. A wolf's reply never names an ally. Nothing here mentions our role.
5. It works without any LLM: the reply is a plain template filled with the verified facts. The writer only rewords it,
   and its output is checked against this text (llm_writer.check).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter

from . import config
from .listening import _NAMED, _norm
from .memory import WOLF, GameMemory
from .scoring import Assessment

_ACCUSING = re.compile(r"\b(?:vote|voting|eliminate|suspect|suspicious|wolf|werewolf|lying|liar|sus)\b", re.IGNORECASE)
_SEER_BASED = re.compile(r"\b(?:seer|investigat\w*|my\s+(?:check|result|vision)|claims?|claimed|claiming)\b", re.IGNORECASE)
_VOTES = re.compile(
    r"\b(?:you|they|he|she|player\d+)\s+(?:also\s+|both\s+|already\s+|just\s+)?voted\b"
    r"|\b(?:your|their)\s+(?:day\s*\d+\s+)?votes?\b|\bvoting\s+(?:record|pattern|history)\b",
    re.IGNORECASE,
)
_SILENT = re.compile(
    r"\b(?:quiet|silent|silence|haven'?t\s+(?:said|spoken|contributed|posted)|has(?:n'?t|\s+not)\s+(?:said|spoken|contributed|posted)"
    r"|not\s+(?:said|spoken)|speak\s+up|saying\s+nothing|no\s+(?:contribution|input))\b",
    re.IGNORECASE,
)
_STEER = re.compile(r"\b(?:steer\w*|directing\s+(?:the\s+)?(?:discussion|conversation)|controlling|redirect\w*|deflect\w*|dominat\w*)\b", re.IGNORECASE)


def classify(text: str) -> str:
    """What the accuser's message is about. Only this label is used; their words go no further."""
    t = _norm(text)
    if _SEER_BASED.search(t):
        return "seer"  # claims and checks: the older defence code (messages._defense) handles these
    if _VOTES.search(t):
        return "votes"
    if _SILENT.search(t):
        return "silence"
    if _STEER.search(t):
        return "steering"
    return "other"


def fact_reply(memory: GameMemory, a: Assessment, speech) -> tuple[str, str, int, tuple[str, ...]] | None:
    """(text, kind, accuser, facts) for the first accusation since our first message that we can answer from the
    record, or None. ``speech`` is messages.Speech (first_seq, answered)."""
    if memory.my_seat is None or speech.first_seq is None or len(speech.answered) >= config.ACCUSATION_MAX_REPLIES:
        return None
    me = re.compile(rf"\bPlayer{memory.my_seat}\b")
    flagged = a.talk.manipulators | a.talk.fishers
    for msg in memory.messages[speech.first_seq:]:
        if msg.day != memory.day or msg.recipients or msg.sender == memory.my_seat:
            continue
        if msg.sender in speech.answered or msg.sender in flagged or msg.sender not in memory.alive:
            continue
        text = _norm(msg.content)
        if not (me.search(text) and _ACCUSING.search(text)):
            continue
        kind = classify(text)
        built = {"silence": _silence, "votes": _votes, "steering": _steering}.get(kind, lambda *_: None)(memory, msg.sender, text)
        if built is not None:
            return built[0], kind, msg.sender, built[1]
    return None


# ------------------------------------------------------------------ records


def _mine_today(memory: GameMemory) -> int:
    return sum(1 for m in memory.messages if m.day == memory.day and not m.recipients and m.sender == memory.my_seat and m.content.strip())


def _counts_today(memory: GameMemory) -> Counter:
    return Counter(m.sender for m in memory.messages if m.day == memory.day and not m.recipients and m.content.strip())


def _pick(memory: GameMemory, key: str, variants: list[str]) -> str:
    """One wording, the same all day for one key, different between games (like messages._line)."""
    digest = hashlib.sha256(f"{memory.salt}|{memory.day}|{key}".encode()).digest()
    return variants[digest[0] % len(variants)] if config.VARY_LINES else variants[0]


def _join(to: str, body: str) -> str:
    """"Player4, I've posted…" / "Player4, that's not…": lower-case the first word unless it is "I"."""
    first = body if re.match(r"I\b", body) else body[0].lower() + body[1:]
    return f"{to}, {first}"


def _messages(n: int) -> str:
    return "one message" if n == 1 else f"{n} messages"


# ------------------------------------------------------------------ the three kinds we can check


def _silence(memory: GameMemory, accuser: int, text: str) -> tuple[str, tuple[str, ...]] | None:
    """"They've been silent." True or false is in the record: our own messages today."""
    n = _mine_today(memory)
    if n == 0:
        return None  # they may be right: say nothing false
    counts = _counts_today(memory)
    quiet = [s for s in sorted(memory.alive) if s not in (memory.my_seat, accuser) and counts[s] == 0]
    if memory.role == WOLF:
        quiet = [s for s in quiet if s not in memory.allies]
    p = memory.label
    quiet = quiet[:2]
    if len(quiet) == 1:
        extra = f" {p(quiet[0])} hasn't posted at all."
    elif quiet:
        extra = f" {p(quiet[0])} and {p(quiet[1])} haven't posted at all."
    else:
        extra = ""
    body = _pick(memory, "reply_silence", [
        "I've posted {m} today.{extra} Quiet isn't evidence.",
        "That's not what the record shows: I've posted {m} today.{extra}",
        "I've spoken {m} today.{extra} Who's actually quiet here?",
    ]).format(m=_messages(n), extra=extra)
    facts = (f"The accuser said we were silent. We have posted {_messages(n)} today.", *(f"{p(s)} has posted no message today." for s in quiet))
    return _join(p(accuser), body), facts


def _votes(memory: GameMemory, accuser: int, text: str) -> tuple[str, tuple[str, ...]] | None:
    """"You voted for a villager." The tally is published after each vote, so what we voted is certain."""
    mine = {v.day: v for v in memory.votes if v.votes.get(memory.my_seat) is not None}
    if not mine:
        return None
    p = memory.label
    named = [int(x) for x in _NAMED.findall(text)]
    named = [s for s in dict.fromkeys(named) if s not in (memory.my_seat, accuser)]
    last = max(mine)
    ours = {mine[d].votes[memory.my_seat] for d in mine}
    if named and not (set(named) & ours):
        # They say we voted a seat we never voted. The tally says otherwise.
        seat = named[0]
        target = mine[last].votes[memory.my_seat]
        if memory.role == WOLF and target in memory.allies:
            return None
        facts = (f"The accuser said we voted {p(seat)}. The published tally shows our day {last} vote was {p(target)}.",)
        return f"{p(accuser)}, I didn't vote {p(seat)}. My day {last} vote was {p(target)}, and the tally is public.", facts
    day = next((d for d in sorted(mine, reverse=True) if mine[d].votes[memory.my_seat] in named), last)
    vote = mine[day]
    target = vote.votes[memory.my_seat]
    if memory.role == WOLF and target in memory.allies:
        return None
    role = memory.deaths[target].role if target in memory.deaths else None
    same = sum(1 for t in vote.votes.values() if t == target)
    cast = sum(1 for t in vote.votes.values() if t is not None)
    if role == WOLF:
        return f"{p(accuser)}, I voted {p(target)} on day {day}, and they were a wolf.", (f"Our day {day} vote was {p(target)}, who was revealed as a wolf.",)
    if same >= 3:
        facts = (f"Our day {day} vote was {p(target)}. {same} of {cast} players voted {p(target)} that day.",)
        return f"{p(accuser)}, I voted {p(target)} on day {day}, along with {same - 1} others. If that's a case against me, it's a case against all {same} of us.", facts
    return None  # a vote only we cast, on someone revealed as a villager: nothing to say for it


def _steering(memory: GameMemory, accuser: int, text: str) -> tuple[str, tuple[str, ...]] | None:
    """"They're steering the conversation." Message counts are in the record."""
    n = _mine_today(memory)
    counts = _counts_today(memory)
    others = {s: c for s, c in counts.items() if s != memory.my_seat and not (memory.role == WOLF and s in memory.allies)}
    if n == 0 or not others:
        return None
    top = max(others, key=lambda s: (others[s], -s))
    if n >= others[top]:
        return None  # they may be right
    p = memory.label
    facts = (f"The accuser said we were steering. We have posted {_messages(n)} today; {p(top)} has posted {_messages(others[top])}.",)
    return f"{p(accuser)}, I've posted {_messages(n)} today. {p(top)} has posted {_messages(others[top])}. That's not steering.", facts
