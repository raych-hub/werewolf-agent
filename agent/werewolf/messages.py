"""Discussion messages (build step 7), in the approved style:

- At most MAX_PUBLIC_MESSAGES (3) public messages a day, 40 words each. A
  villager or seer waits a few seconds before the first one when nobody has
  spoken yet (SPEAK_SECOND). Later ones answer an accusation made after our
  first message; with nothing to answer we wait a few seconds and say where
  we stand once (KEEP_LISTENING), so our turn stays open. Then we end it.
- Every claim cites a public fact (a vote, a death, a seer claim). One
  suspect per message, named by seat, so the village's votes don't split.
- Wolves also send one private message to each living fellow wolf with the
  night's kill target (outside the 2-message budget; the platform allows 5).
- Never: role words outside a planned claim, anything styled as a system
  message, long speeches, more than one suspect.

``leak_check`` is the last gate before anything is sent: it blocks any text
that would reveal our role, our fellow wolves or a seer result we did not
decide to share.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field, replace

from . import accusation, config, day1
from .callouts import vote_mismatches
from .listening import _SEER_CLAIM, _norm
from .memory import SEER, VILLAGER, WOLF, GameMemory
from .policies import bus_target, claimants_naming_us, seer_should_claim, wolf_final_vote, should_abstain, village_vote_target, wolf_kill_target, wolf_pick, wolf_ranked_targets
from .scoring import CONFIRMED, CONTESTED, CREDIBLE, FALSE, Assessment, cleared_seats, exposed_claimants, lone_credible_claimant


@dataclass
class Draft:
    text: str
    to: int | None = None  # None = everyone
    claim: bool = False  # this message is our deliberate seer claim
    target: int | None = None  # the seat this message asks the table to vote for
    kind: str | None = None  # "fact" | "callout" | "copy": what a wolf's accusation rests on
    pause: float = 0.0  # seconds to wait before sending (speak second, keep listening); the runtime only
    accuser: int | None = None  # a reply: the player it answers
    facts: tuple = ()  # a reply: the verified facts it states (accusation.py); the LLM writer may use only these


@dataclass
class Speech:
    """What we have said today, kept on the agent between calls."""

    day: int | None = None
    public_sent: int = 0
    first_seq: int | None = None  # message count when our first public message went out
    told_allies: set[int] = field(default_factory=set)
    kill_plan: int | None = None
    replied: bool = False
    public_target: int | None = None  # who we told the table we are voting for
    ended: bool = False  # we ended our turn; a chat after that is refused
    claimed: bool = False  # our seer claim has gone out today
    accused: int | None = None  # the seat our first public accusation named (wolves)
    used: str | None = None  # what that accusation rested on: "fact" or "callout"
    followed: bool = False  # we have sent the second piece of evidence
    switched: int = 0  # times we told the table our vote changed
    abstained: bool = False  # our opening message told the table we would abstain
    exposed: set[int] = field(default_factory=set)  # claimants we called out for claiming a dead seer's role
    rebutted: bool = False  # we have answered someone who pushed back on abstaining
    listened: bool = False  # we have sent today's "still here" line to keep our turn open
    countered: bool = False  # (wolves) we have answered a seer claim that names us
    answered: set[int] = field(default_factory=set)  # accusers we have answered today (accusation.py)
    acked: bool = False  # (villagers) we have said we treat a lone seer claim as real

    def new_day(self, day: int | None) -> None:
        if day != self.day:
            self.__init__(day=day)


def plan_message(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    draft = _plan_message(memory, a, speech)
    if draft is not None and config.BLEND_IN_DAY1:
        draft = _blend_in(memory, a, speech, draft)
    if draft is not None and memory.role == WOLF and config.WOLF_DEFER_ACCUSATION:
        draft = _defer_first_accusation(memory, a, draft)
    return draft


_BLEND_KEEP = ("reply", "defense", "expose", "counter")


def _blend_in(memory: GameMemory, a: Assessment, speech: Speech, draft: Draft) -> Draft:
    """BLEND_IN_DAY1: on day 1 a villager or seer talks like the rest of the table (asks the seer to share, names no
    seat) instead of standing out. Kept as is: a seer claim, a trusted wolf result, answers to accusations."""
    if memory.role == WOLF or not day1.is_first_day(memory) or draft.to is not None or draft.claim:
        return draft
    if draft.kind in _BLEND_KEEP or (draft.target is not None and a.trusted.get(draft.target) == WOLF):
        return draft
    if draft.kind == "listen":
        return Draft(_line(memory, "blend_listen"), kind="listen", pause=draft.pause)
    return Draft(_line(memory, "blend_open"), kind="blend", pause=draft.pause)


def _named_by_others(memory: GameMemory, seat: int) -> bool:
    """Someone other than us or an ally has already named ``seat`` with an accusing word in public today."""
    named = re.compile(rf"\bPlayer{seat}\b")
    ours = set(memory.allies) | {memory.my_seat}
    return any(
        m.day == memory.day and not m.recipients and m.sender not in ours and m.sender != seat
        and named.search(m.content) and _ACCUSING.search(m.content)
        for m in memory.messages
    )


def _defensive_claim_seen(memory: GameMemory, a: Assessment) -> bool:
    """Some seer claimant (not us or an ally) claimed only after being named in public or voted on."""
    return any(
        c != memory.my_seat and c not in memory.allies and _claim_under_pressure(memory, c) is not None
        for c in a.talk.claims
    )


def _defer_first_accusation(memory: GameMemory, a: Assessment, draft: Draft) -> Draft:
    """WOLF_DEFER_ACCUSATION: a wolf is never the first to name a seat to vote for. Whoever we name is the player
    most likely to answer with a fake seer claim naming us; once the table has named them, we only agree."""
    if draft.target is None or draft.claim or draft.to is not None or draft.kind in ("counter", "copy"):
        return draft
    if _named_by_others(memory, draft.target):
        return draft
    if config.WOLF_DEFER_ADAPTIVE and not _defensive_claim_seen(memory, a):
        return draft  # this table has not shown the self-preserving pattern: speak as before
    return Draft(_line(memory, "no_read"), pause=draft.pause)


def _claim_under_pressure(memory: GameMemory, claimant: int) -> str | None:
    """The checkable fact that ``claimant`` claimed seer only after being named in public or voted on, or None."""
    claim_at = None
    for msg in sorted(memory.messages, key=lambda m: m.seq):
        if msg.sender == claimant and not msg.recipients and _SEER_CLAIM.search(_norm(msg.content)):
            claim_at = msg
            break
    if claim_at is None:
        return None
    p = memory.label
    named = re.compile(rf"\bPlayer{claimant}\b")
    for msg in sorted(memory.messages, key=lambda m: m.seq):
        if msg.seq >= claim_at.seq:
            break
        if msg.day == claim_at.day and not msg.recipients and msg.sender != claimant and named.search(msg.content) and _ACCUSING.search(msg.content):
            return f"{p(claimant)} claimed seer only after {p(msg.sender)} named them. A claim made under accusation proves nothing, so I won't vote on it."
    for vote in memory.votes:
        if vote.day == (claim_at.day or 0) - 1 and sum(1 for t in vote.votes.values() if t == claimant) >= 2:
            return f"{p(claimant)} claimed seer right after getting votes yesterday. A claim made under pressure proves nothing, so I won't vote on it."
    return None


def _plan_message(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    speech.new_day(memory.day)
    if speech.ended or speech.public_sent + len(speech.told_allies) >= config.PLATFORM_MAX_CHATS:
        return None  # a sixth chat in one window is refused
    if memory.role == WOLF and speech.public_sent >= 1:
        switch = _switch_message(memory, a, speech)
        if switch is not None:
            return switch
    if speech.public_sent >= config.MAX_PUBLIC_MESSAGES:
        return _ally_message(memory, a, speech) if memory.role == WOLF else None
    if memory.role == WOLF and config.WOLF_COUNTER_SEER_CLAIM and not speech.countered:
        counter = _counter_seer_claim(memory, a, speech)
        if counter is not None:
            return counter
    if memory.role != WOLF:
        expose = _expose_message(memory, a, speech)
        if expose is not None:
            return expose
    if memory.role not in (WOLF, SEER) and config.ACK_LONE_CLAIM and not speech.acked:
        ack = _ack_lone_claim(memory, a)
        if ack is not None:
            speech.acked = True
            return ack
    if speech.public_sent == 0 and _wolf_opens_late(memory):
        # From day 2 a wolf tells the ally the kill plan first. The runner then waits for the next message,
        # so our public message comes after the table has started talking, not before.
        strong = _wolf_strong(memory, a)
        if strong is not None and not config.WOLF_ALLY_FIRST:
            return strong  # a real fact or a mismatch is worth being first for
        if config.WOLF_ALLY_FIRST or config.WOLF_WAIT_WITHOUT_FACT:
            private = _ally_message(memory, a, speech)
            if private is not None:
                return private  # nothing strong to say: tell the ally the kill, then wait for the table
        return _wolf_public(memory, a)
    if speech.public_sent == 0:
        first = _first_message(memory, a)
        if config.SPEAK_SECOND and first.to is None and first.kind != "seat0" and not _others_spoke_today(memory):
            first = replace(first, pause=config.SPEAK_SECOND_PAUSE)  # let the table open the day
        return first
    if memory.role == WOLF:
        private = _ally_message(memory, a, speech)
        if private is not None:
            return private
    if memory.role == WOLF and not speech.followed:
        follow = _wolf_followup(memory, a, speech)
        if follow is not None:
            speech.followed = True
            return follow
    if speech.abstained and not speech.rebutted and memory.role != WOLF:
        rebuttal = _abstain_rebuttal(memory, a, speech)
        if rebuttal is not None:
            speech.rebutted = True
            return rebuttal
    if memory.role == SEER and not speech.claimed and seer_should_claim(memory, a):
        return _claim_draft(memory, a)  # something changed since our first message (an accusation, a rival claim)
    if speech.public_sent < config.MAX_PUBLIC_MESSAGES:
        found = accusation.fact_reply(memory, a, speech)
        if found is not None:
            text, _kind, who, facts = found
            return Draft(text, kind="reply", accuser=who, facts=facts)
    if not speech.replied and not speech.answered and _accused_since(memory, a, speech):
        speech.replied = True
        defence = _defense(memory, a, speech)
        if defence is None and config.KEEP_LISTENING:
            defence = _plain_defense(memory, speech)
        return defence if defence is None or defence.kind else replace(defence, kind="reply")
    if not speech.replied:
        defence = _defend_cleared(memory, a)
        if defence is not None:
            speech.replied = True
            return replace(defence, kind="reply")
    if config.KEEP_LISTENING and not speech.listened:
        speech.listened = True
        return _listening_line(memory, speech)
    return None


def _ack_lone_claim(memory: GameMemory, a: Assessment) -> Draft | None:
    """ACK_LONE_CLAIM: on the day one uncontested seer claim appears with no living wolf in it, say we treat it as
    real and ask who disagrees. A claim that names a wolf already has its own vote line."""
    claimant = lone_credible_claimant(memory, a.claim_status)
    if claimant is None or a.talk.claims[claimant].first_day != memory.day:
        return None
    if any(r == WOLF and s in memory.alive for s, r in a.talk.claims[claimant].results.items()):
        return None
    return Draft("There is one seer claim and nobody has contradicted it, so I'm treating it as real. Anyone who disagrees, say why.", kind="ack")


def _counter_seer_claim(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    """A seer claim names us as a wolf. Medium tables already doubt a day-1 claim ("unfounded", "without proof"), so
    say what they suspect and vote the claimant; a plain "I vote on facts" answer got us voted out."""
    claimants = claimants_naming_us(memory, a)
    if not claimants:
        return None
    speech.countered = True
    speech.replied = True  # this is our answer to the accusation
    p = memory.label
    c = claimants[0]
    if not config.WOLF_COUNTER_VOTES_CLAIMANT:
        if config.WOLF_ANSWER_DEFENSIVE_CLAIM:
            live = [s for s in a.talk.claims if s in memory.alive and s != memory.my_seat]
            fact = _claim_under_pressure(memory, c)
            if fact is None and len(live) >= 2:
                fact = f"{p(live[0])} and {p(live[1])} both claim seer. Only one can be real, so I won't vote on either claim."
            if fact is not None:
                return Draft(fact, kind="counter")
        return Draft(_line(memory, "counter", c=p(c)), kind="counter")
    if len(claimants) >= 2:
        return Draft(f"Two players now claim seer to name me. Both can't be true. {p(c)} claimed first with no proof. I'm voting {p(c)}.", target=c, kind="counter")
    if a.claim_status.get(c) == CONTESTED:
        return Draft(f"Two seer claims means one is a wolf. {p(c)} names me with no proof. I'm voting {p(c)}.", target=c, kind="counter")
    return Draft(
        f"{p(c)}'s seer claim is unproven. A wolf would fake a seer claim to get a villager voted out. I'm voting {p(c)}.",
        target=c,
        kind="counter",
    )


def _others_spoke_today(memory: GameMemory) -> bool:
    return any(m.day == memory.day and not m.recipients and m.sender != memory.my_seat and m.content.strip() for m in memory.messages)


# Each entry: the original wording first (VARY_LINES off), then the wordings picked from when it is on.
_LINES: dict[str, tuple[str, list[str]]] = {
    "open_day1": (
        "No votes or deaths yet, so I'll back the first suspect someone gives a real reason for. I'm voting today. Who has a reason?",
        [
            "No votes or deaths yet. Who has an actual reason to suspect someone?",
            "Nothing to go on yet. I'll vote today, but I want a real reason first.",
            "Too early for facts. Has anyone seen something that points somewhere?",
            "No evidence yet. Give me a reason I can check and I'll vote on it.",
        ],
    ),
    "listen_target": (
        "Still voting {t} unless someone gives me a better reason.",
        [
            "Still voting {t} unless someone gives me a better reason.",
            "I'm still voting {t}. Nothing said so far changes that.",
            "Still voting {t} unless I hear something concrete.",
        ],
    ),
    "listen_day1": (
        "Still listening. Who has a reason I can check, beyond someone being quiet?",
        [
            "Still listening. Who has a reason I can check, beyond someone being quiet?",
            "Still here. Being quiet isn't evidence; who has something checkable?",
            "Listening. I want a reason, not just who has talked least.",
        ],
    ),
    "listen_later": (
        "Still listening. Point me to a vote or a death, not a feeling.",
        [
            "Still listening. Point me to a vote or a death, not a feeling.",
            "Still here. The votes and deaths are the evidence; who reads them differently?",
            "Listening. Show me a vote or a death that points somewhere.",
        ],
    ),
    "defense": (
        "{to}I've said where I stand: {stance}. Name one vote or claim of mine that's wrong.",
        [
            "{to}I've said where I stand: {stance}. Name one vote or claim of mine that's wrong.",
            "{to}my position is clear: {stance}. Which of my votes looks wrong to you?",
            "{to}that's not evidence. {Stance}. Point to something I actually did.",
        ],
    ),
    "no_read": (
        "No clear read yet. I will vote for whoever the facts point to; give me a vote or a death, not a feeling.",
        [
            "No clear read yet. I will vote for whoever the facts point to; give me a vote or a death, not a feeling.",
            "No clear read yet. Show me a vote or a death that points somewhere.",
            "Nothing sets anyone apart yet. I'll follow the facts, not the loudest voice.",
        ],
    ),
    "lean": (
        "Few facts so far. I lean {t}; tell me why not.",
        [
            "Few facts so far. I lean {t}; tell me why not.",
            "Thin evidence today. I lean {t}. Change my mind.",
            "Not much to go on. My lean is {t}; tell me why not.",
        ],
    ),
    "seat0": (
        "A placeholder vote on the lowest seat is just a coin flip that helps the wolves. I'm voting {t} unless someone gives me a real reason.",
        [
            "A placeholder vote on the lowest seat is just a coin flip that helps the wolves. I'm voting {t} unless someone gives me a real reason.",
            "Voting the first seat for no reason isn't a plan. If we have to guess, I'm on {t}, and I'll change for a real reason.",
            "Nobody has evidence yet, so don't default to the lowest seat. I'm voting {t}; give me a real reason and I'll switch.",
        ],
    ),
    "backs": ("Who backs this?", ["Who backs this?", "Who agrees?", "Anyone see it differently?"]),
    "counter": (
        "{c}'s seer claim is unproven. A wolf would fake a seer claim to get a villager voted out. Don't vote on a claim nobody can check.",
        [
            "{c}'s seer claim is unproven. A wolf would fake a seer claim to get a villager voted out. Don't vote on a claim nobody can check.",
            "{c}'s seer claim can't be checked. Fake seer claims are how wolves get villagers voted out. Don't vote on it.",
            "Anyone can claim seer. {c} has no proof, and a wolf would say exactly this to get a villager voted out.",
        ],
    ),
}

# BLEND_IN_DAY1: the reference villagers' own day-1 register (ask the seer, no seat named, no criticism of the table).
_LINES["blend_open"] = (
    "No read yet on my side. Could the seer share their night result? I'll go with the strongest reason given.",
    [
        "I have no info yet. If the seer has a result, please share it so we can vote on something real.",
        "Nothing to go on from me yet. Could the seer share what they found last night?",
        "No read here either. Does anyone have a seer result to share before we vote?",
    ],
)
_LINES["blend_listen"] = (
    "Still no read from me. If anyone has the seer's result, now is the time to share it.",
    [
        "Same here, no info yet. I'll go with the strongest reason given.",
        "Still nothing on my side. A seer result would help all of us.",
        "No new info from me. If the seer found something, please share it.",
    ],
)


def _line(memory: GameMemory, key: str, **fields: str) -> str:
    """One wording of a fixed line: the same all game day for one key, different between games (VARY_LINES)."""
    original, variants = _LINES[key]
    text = original
    if config.VARY_LINES and variants:
        digest = hashlib.sha256(f"{memory.salt}|{memory.day}|{key}".encode()).digest()
        text = variants[digest[0] % len(variants)]
    return text.format(**fields)


def _listening_line(memory: GameMemory, speech: Speech) -> Draft:
    """Instead of ending our turn (after which the platform refuses our chats), wait a few seconds and say where
    we stand. Medium agents read a player who goes quiet as a wolf, and staying in lets us answer an accusation."""
    p = memory.label
    target = speech.public_target
    if target is not None and target in memory.alive:
        return Draft(_line(memory, "listen_target", t=p(target)), target=target, kind="listen", pause=config.LISTEN_PAUSE)
    if not memory.votes and not memory.deaths:
        return Draft(_line(memory, "listen_day1"), kind="listen", pause=config.LISTEN_PAUSE)
    return Draft(_line(memory, "listen_later"), kind="listen", pause=config.LISTEN_PAUSE)


def _plain_defense(memory: GameMemory, speech: Speech) -> Draft:
    """Our answer to an accusation when no fact in the record helps us (the usual one is "they've been silent")."""
    p = memory.label
    accuser = _accuser_of_us(memory, speech)
    target = speech.public_target
    stance = f"I'm voting {p(target)}" if target is not None and target in memory.alive else "I vote on facts, not on who talks most"
    to = f"{p(accuser)}, " if accuser is not None else ""
    text = _line(memory, "defense", to=to, stance=stance, Stance=stance[0].upper() + stance[1:])
    return Draft(text[0].upper() + text[1:], kind="defense")


def record_sent(memory: GameMemory, speech: Speech, draft: Draft) -> None:
    if draft.to is None:
        speech.public_sent += 1
        if draft.target is not None:
            speech.public_target = draft.target
        if draft.claim:
            speech.claimed = True
        if draft.kind == "reply" and draft.accuser is not None:
            speech.answered.add(draft.accuser)
        if draft.kind == "switch":
            speech.switched += 1
        if draft.kind == "abstain":
            speech.abstained = True
        if draft.kind == "expose" and draft.target is not None:
            speech.exposed.add(draft.target)
        if draft.kind in ("fact", "callout") and speech.accused is None:
            speech.accused, speech.used = draft.target, draft.kind
        if speech.first_seq is None:
            speech.first_seq = len(memory.messages)
    else:
        speech.told_allies.add(draft.to)


# ------------------------------------------------------------------ templates


ASK_SEER = "Seer, if you have a result, share it now."


def _first_message(memory: GameMemory, a: Assessment) -> Draft:
    """Our opening line. From day 2, a plain villager also asks the seer to share, when nobody has claimed yet.
    Never on day 1 (a claim then mostly gets the seer killed), never from the seer, and wolves keep their own line."""
    draft = _opening_draft(memory, a)
    if (
        memory.role == VILLAGER
        and (memory.day or 1) >= 2
        and not a.talk.claims
        and draft.to is None
        and not draft.claim
        and len((draft.text + " " + ASK_SEER).split()) <= config.OUR_MAX_WORDS
    ):
        return replace(draft, text=f"{draft.text} {ASK_SEER}")
    return draft


def _opening_draft(memory: GameMemory, a: Assessment) -> Draft:
    if memory.role == SEER and seer_should_claim(memory, a):
        return _claim_draft(memory, a)
    others_claimed = any(seat != memory.my_seat for seat in a.talk.claims)
    if not memory.votes and not memory.deaths and not others_claimed:
        if day1.seat0_plan(memory):
            # Player0 is the seat the table defaults to on day 1 (day1.py): speak first and offer another name.
            alt = day1.alternative_target(memory)
            if alt is not None:
                return Draft(_line(memory, "seat0", t=memory.label(alt)), target=alt, kind="seat0")
        if memory.role != WOLF and should_abstain(memory, a):
            # Never ask the seer to reveal here: we may be the seer, and a villager's ask only helps the wolves.
            return Draft(
                "No votes or deaths yet, so nobody has real evidence, and silence is not evidence. "
                "I'll abstain today rather than vote on a guess. I suggest everyone does the same.",
                kind="abstain",
            )
        # We vote today (ABSTAIN_ON_DAY1 off), so say so. Never ask the seer to reveal: a villager may be the seer,
        # and a wolf asking got named by the real seer at once (practice, Nov 28-29). Wolves say the same as villagers.
        return Draft(_line(memory, "open_day1"))
    if should_abstain(memory, a):
        return Draft("I have no real evidence on anyone yet, so I won't guess. Give me a vote or a death to go on, or I'll abstain.")
    target = _public_target(memory, a)
    if target is None:
        return Draft(_line(memory, "no_read"))
    p = memory.label
    contested = [s for s, st in a.claim_status.items() if st == CONTESTED and s in memory.alive]
    if len(contested) >= 2 and target in contested:
        return Draft(f"Two seer claims means one is a wolf. {p(target)}'s results fit the deaths worse. I'm voting {p(target)}.", target=target)
    claimant = _trusted_claimant_naming(memory, a, target)
    if claimant is not None:
        return Draft(f"{p(claimant)}'s seer claim fits the votes so far. I'm voting {p(target)}, their wolf result.", target=target)
    distinguishing = memory.role == WOLF or config.VILLAGE_FACTS_DISTINGUISH
    reason = _reason(memory, a, target, distinguishing=distinguishing)
    if reason:
        return Draft(f"I'm voting {p(target)}. {reason} {_line(memory, 'backs')}", target=target)
    if memory.role != WOLF and config.VILLAGE_FACTS_DISTINGUISH:
        # No fact that sets anyone apart: don't hand the table a name to pile onto on a guess.
        return Draft(_line(memory, "no_read"))
    return Draft(_line(memory, "lean", t=p(target)), target=target)


def _claim_draft(memory: GameMemory, a: Assessment) -> Draft:
    wolves = [s for s, r in memory.seer_results.items() if r == WOLF and s in memory.alive]
    # With two wolves found, name the one our vote will go to: the one the table already accuses (game f5d7efbb).
    target = village_vote_target(memory, a, wolves) if wolves else None
    return Draft(_claim_text(memory, target), claim=True, target=target)


def _claim_text(memory: GameMemory, target: int | None) -> str:
    if config.SEER_CLAIM_NATURAL:
        return _natural_claim_text(memory, target)
    p = memory.label
    results = list(memory.seer_results.items())
    parts = [f"Check {i + 1}: {p(s)} {'WOLF' if r == WOLF else 'villager'}." for i, (s, r) in enumerate(results)]
    tail = f" Vote {p(target)}." if target is not None else ""
    text = "I'm the seer. " + " ".join(parts) + tail
    while len(text.split()) > config.OUR_MAX_WORDS and len(parts) > 1:
        parts.pop(0)  # keep the newest results when the list gets long
        text = "I'm the seer. " + " ".join(parts) + tail
    return text


def _natural_claim_text(memory: GameMemory, target: int | None) -> str:
    """One check told as a report (the wolf we vote for, else the newest check), then the other checks, newest kept
    when the message runs long."""
    p = memory.label

    def verdict(seat: int) -> str:
        return f"{p(seat)} is a WOLF" if memory.seer_results[seat] == WOLF else f"{p(seat)} is a villager"

    results = list(memory.seer_results)
    lead = target if target is not None else results[-1]
    head = f"I am the Seer: I investigated {p(lead)}, and {verdict(lead)}."
    tail = f" I vote for {p(target)}." if target is not None else ""
    others = [s for s in results if s != lead]
    while True:
        middle = f" My other checks: {', '.join(verdict(s) for s in others)}." if others else ""
        text = head + middle + tail
        if len(text.split()) <= config.OUR_MAX_WORDS or not others:
            return text
        others.pop(0)  # keep the newest results


def _wolf_opens_late(memory: GameMemory) -> bool:
    return config.WOLF_CALLOUTS and memory.role == WOLF and (memory.day or 1) >= 2


def _wolf_strong(memory: GameMemory, a: Assessment) -> Draft | None:
    """A wolf's reasons worth speaking first for: a word-versus-vote callout, else a real fact."""
    p = memory.label
    off_limits = {memory.my_seat} | set(memory.allies)
    seats = [s for s in memory.alive if s not in off_limits]
    if config.WOLF_NEVER_VOTE_CLAIMANT:
        seats = [s for s in seats if s not in a.talk.claims] or seats
    if not seats:
        return None
    steps = config.WOLF_CALLOUT_STEPS
    heat = a.talk.heat_today
    callouts = [
        m
        for m in (vote_mismatches(memory) if "callout" in steps else [])
        if m.share <= config.MISMATCH_MAX_SHARE
        and m.seat in seats
        and not ({m.said, m.voted} & set(memory.allies))
    ]
    if callouts:
        pick = max(callouts, key=lambda m: (m.day, heat.get(m.seat, 0), memory.tiebreak(m.seat, shared=True)))
        return Draft(
            f"{p(pick.seat)} said on day {pick.day} they'd vote {p(pick.said)} and voted {p(pick.voted)}. "
            "That pattern looks like manipulation.",
            target=pick.seat,
            kind="callout",
        )
    for target in wolf_ranked_targets(memory, a, seats) if "fact" in steps else []:
        reason = _reason(memory, a, target, distinguishing=True)
        if reason:
            return Draft(f"I'm voting {p(target)}. {reason} {_line(memory, 'backs')}", target=target, kind="fact")
    return None


_DEFENDING = re.compile(r"\b(?:not a wolf|i'm not|i am not|innocent|my vote|deflect|unfair|no evidence|why would i|i voted|accus)\w*", re.IGNORECASE)


def _defended_since(memory: GameMemory, speech: Speech, seat: int) -> bool:
    """Has ``seat`` answered since our first public message (it names us or sounds like a defence)?"""
    if speech.first_seq is None:
        return False
    me = re.compile(rf"\bPlayer{memory.my_seat}\b")
    for msg in memory.messages[speech.first_seq:]:
        if msg.day == memory.day and not msg.recipients and msg.sender == seat and (me.search(msg.content) or _DEFENDING.search(msg.content)):
            return True
    return False


def _wolf_followup(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    """The accused answered: send the OTHER piece of evidence against them, as a second message."""
    target = speech.accused
    if memory.role != WOLF or target is None or speech.followed or speech.used not in ("fact", "callout"):
        return None
    if target not in memory.alive or not _defended_since(memory, speech, target):
        return None
    p = memory.label
    if speech.used == "callout":
        reason = _reason(memory, a, target, distinguishing=True)
        if reason:
            return Draft(f"{p(target)}'s defence does not change the record. {reason}", target=target, kind="fact")
        return None
    mismatches = [m for m in vote_mismatches(memory) if m.seat == target and m.share <= config.MISMATCH_MAX_SHARE and not ({m.said, m.voted} & set(memory.allies))]
    if mismatches:
        pick = max(mismatches, key=lambda m: m.day)
        return Draft(
            f"{p(target)} also said on day {pick.day} they'd vote {p(pick.said)} and voted {p(pick.voted)}. "
            "That pattern looks like manipulation.",
            target=target,
            kind="callout",
        )
    return None


def _wolf_public(memory: GameMemory, a: Assessment) -> Draft:
    """A wolf's first public message from day 2: a real fact, else a word-versus-vote callout, else the
    accusation the table already leads (never us or an ally), else the ordinary opening."""
    strong = _wolf_strong(memory, a)
    if strong is not None:
        return strong
    p = memory.label
    off_limits = {memory.my_seat} | set(memory.allies)
    seats = [s for s in memory.alive if s not in off_limits]
    if not seats:
        return _opening_draft(memory, a)
    steps = config.WOLF_CALLOUT_STEPS
    heat = a.talk.heat_today
    if config.WOLF_NEVER_VOTE_CLAIMANT:
        seats = [s for s in seats if s not in a.talk.claims] or seats
    leaders = [s for s in seats if heat.get(s, 0) >= config.SEER_CLEARED_ACCUSED_HEAT] if "copy" in steps else []
    if leaders:
        leader = max(leaders, key=lambda s: (heat[s], memory.tiebreak(s, shared=True)))
        accuser = _first_accuser(memory, leader, off_limits)
        fact = _reason(memory, a, leader)
        if accuser is not None:
            return Draft(f"I agree with {p(accuser)}: {p(leader)} looks suspicious.{' ' + fact if fact else ''} Who else sees it?", target=leader)
        if fact:
            return Draft(f"I'm voting {p(leader)}. {fact} {_line(memory, 'backs')}", target=leader)
    return _opening_draft(memory, a)


def _first_accuser(memory: GameMemory, leader: int, off_limits: set[int]) -> int | None:
    """The first player today (not us or an ally) whose public message accuses ``leader``."""
    named = re.compile(rf"\bPlayer{leader}\b")
    for msg in sorted(memory.messages, key=lambda m: m.seq):
        if msg.day == memory.day and not msg.recipients and msg.sender not in off_limits and msg.sender != leader:
            if named.search(msg.content) and _ACCUSING.search(msg.content):
                return msg.sender
    return None


def _defend_cleared(memory: GameMemory, a: Assessment) -> Draft | None:
    """Speak up for a living seat a credible or confirmed seer cleared, when the table is accusing them."""
    p = memory.label
    cleared = cleared_seats(memory, a.talk, a.claim_status)
    for target, claimant in sorted(cleared.items(), key=lambda kv: -a.talk.heat_today.get(kv[0], 0)):
        if target == memory.my_seat or claimant == memory.my_seat or target not in memory.alive:
            continue
        if a.talk.heat_today.get(target, 0) < config.SEER_CLEARED_ACCUSED_HEAT:
            continue
        if a.claim_status.get(claimant) == CONFIRMED:
            return Draft(f"{p(claimant)} was the seer and cleared {p(target)}: villager. Whoever votes {p(target)} is ignoring a confirmed check.")
        return Draft(f"{p(claimant)} says they are the seer and cleared {p(target)}: villager. Who is accusing {p(target)} without a reason?")
    return None


def _accuser_of_us(memory: GameMemory, speech: Speech | None) -> int | None:
    """The first player who accused us in public since our first message."""
    if speech is None or speech.first_seq is None:
        return None
    me = re.compile(rf"\bPlayer{memory.my_seat}\b")
    for msg in memory.messages[speech.first_seq:]:
        if msg.day == memory.day and not msg.recipients and msg.sender != memory.my_seat:
            if me.search(msg.content) and _ACCUSING.search(msg.content):
                return msg.sender
    return None


def _counter_evidence(memory: GameMemory, a: Assessment, accuser: int) -> Draft | None:
    """Defence 1: the accuser's own record. A word-versus-vote mismatch first, else a fact that sets them apart."""
    p = memory.label
    found = [
        m
        for m in vote_mismatches(memory)
        if m.seat == accuser and m.share <= config.MISMATCH_MAX_SHARE and not ({m.said, m.voted} & set(memory.allies))
    ]
    if found:
        pick = max(found, key=lambda m: m.day)
        return Draft(
            f"{p(accuser)} accuses me, but on day {pick.day} they said they'd vote {p(pick.said)} and voted "
            f"{p(pick.voted)}, which suggests manipulation and is a wolf tactic."
        )
    reason = _reason(memory, a, accuser, distinguishing=True)
    if reason:
        return Draft(f"{p(accuser)} accuses me, but {reason[0].lower() + reason[1:]} That suggests manipulation and is a wolf tactic.")
    return None


def _defense(memory: GameMemory, a: Assessment, speech: Speech | None = None) -> Draft | None:
    """Our answer to an accusation, best first. Villagers lead with a seer who cleared them; everyone then
    turns to the accuser's own record, then to the timing of the accusation, then to a vote that hit a revealed
    wolf, and last to the plain vote record, which is quoted only when every vote on it stands up."""
    p = memory.label
    if memory.role != WOLF:
        for seat, claim in sorted(a.talk.claims.items()):
            if claim.results.get(memory.my_seat) == "villager" and a.claim_status.get(seat) in (CONFIRMED, CREDIBLE):
                if a.claim_status[seat] == CONFIRMED:
                    return Draft(f"{p(seat)} was the seer, and their check cleared me: villager. Look at their other results too.")
                return Draft(f"{p(seat)} says they are the seer and checked me: villager. Ask them, and watch who attacks me.")
    accuser = _accuser_of_us(memory, speech)
    if accuser is not None:
        counter = _counter_evidence(memory, a, accuser)
        if counter is not None:
            return counter
        if speech is not None and speech.public_target == accuser:
            return Draft(f"{p(accuser)} accused me right after I named them, a classic wolf deflection.")
    revealed = {s: d.role for s, d in memory.deaths.items()}
    mine = [(v.day, v.votes.get(memory.my_seat)) for v in sorted(memory.votes, key=lambda v: v.day)]
    mine = [(d, t) for d, t in mine if t is not None]
    for day, target in reversed(mine):
        if revealed.get(target) == WOLF:
            return Draft(f"I voted {p(target)} on day {day}, and they were a wolf.")
    recent = mine[-3:]
    if recent and all(revealed.get(t) in (None, WOLF) for _, t in recent):
        record = ", ".join(f"day {d} {p(t)}" for d, t in recent)
        return Draft(f"Check my votes: {record}. Judge me on those, not on who is loudest.")
    return None  # no defence we can stand behind: say nothing rather than quote a bad record


def _expose_message(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    """Someone claims to be the seer although the seer is already dead and revealed: they are lying, so they are a
    wolf. Say so at once and ask for the vote."""
    liars = sorted(s for s in exposed_claimants(memory, a.talk) if s not in speech.exposed)
    dead_seers = sorted(s for s, d in memory.deaths.items() if d.role == SEER)
    if not liars or not dead_seers:
        return None
    p = memory.label
    return Draft(
        f"{p(liars[0])} claims to be the seer, but {p(dead_seers[0])} was the seer and is dead. "
        f"That makes {p(liars[0])} a wolf. Vote {p(liars[0])}.",
        target=liars[0],
        kind="expose",
    )


def _switch_message(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    """Our vote will differ from the seat we named (a bus, or our target claimed seer): say so before the vote, so we
    never become the word-versus-vote mismatch we call out in others."""
    if speech.public_target is None or speech.switched >= 2:
        return None
    seats = sorted(memory.alive - {memory.my_seat})
    if len(seats) < 2:
        return None
    final = wolf_final_vote(memory, a, seats, speech.public_target)
    if final == speech.public_target:
        return None
    p = memory.label
    if bus_target(memory, seats) == final:
        return Draft(f"I'm voting {p(final)} with the table; the case against them is clear.", target=final, kind="switch")
    return Draft(f"New information, so I'm voting {p(final)} instead.", target=final, kind="switch")


def _ally_message(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    allies = sorted(s for s in memory.allies if s in memory.alive and s not in speech.told_allies)
    if not allies:
        return None
    targets = [s for s in memory.alive if s != memory.my_seat and s not in memory.allies]
    if not targets:
        return None
    requested = [t for t in a.talk.ally_kill_requests if t in targets]
    if requested:
        speech.kill_plan = requested[-1]  # agree with an ally who spoke first
    elif speech.kill_plan is None or speech.kill_plan not in targets:
        speech.kill_plan = wolf_kill_target(memory, a, targets)
    return Draft(f"Kill {memory.label(speech.kill_plan)} tonight.", to=allies[0])


def _public_target(memory: GameMemory, a: Assessment) -> int | None:
    seats = [s for s in memory.alive if s != memory.my_seat]
    if memory.role == WOLF:
        seats = [s for s in seats if s not in memory.allies]
        if not seats:
            return None
        # Same choice as our vote, so we vote for whoever we named.
        return wolf_pick(memory, a, wolf_ranked_targets(memory, a, seats))
    return village_vote_target(memory, a, seats) if seats else None


def _trusted_claimant_naming(memory: GameMemory, a: Assessment, target: int) -> int | None:
    for seat, claim in a.talk.claims.items():
        if a.claim_status.get(seat) in (CREDIBLE, CONFIRMED) and claim.results.get(target) == WOLF:
            return seat
    return None


def _distinguishes(memory: GameMemory, vote, voted: int | None) -> bool:
    """A vote is a fair point against someone only if at most FACT_MAX_VOTERS players cast it (a game has at most
    three wolves), and not what we did ourselves: a wolf accusing "they voted the seer" while having done the same is caught at once."""
    cast = [t for t in vote.votes.values() if t is not None]
    voters = sum(1 for t in cast if t == voted)
    small_enough = voters <= config.FACT_MAX_VOTERS and voters / max(1, len(cast)) <= config.BANDWAGON_SHARE
    return small_enough and vote.votes.get(memory.my_seat) != voted


def _reason(memory: GameMemory, a: Assessment, target: int, distinguishing: bool = False) -> str | None:
    """One public fact against ``target``, newest first. With ``distinguishing`` a vote only counts when it
    sets the target apart from the table and from us."""
    p = memory.label
    revealed = {s: d.role for s, d in memory.deaths.items()}
    if a.claim_status.get(target) == FALSE and target in a.talk.claims:
        return "Their seer claim was false."
    for vote in sorted(memory.votes, key=lambda v: -v.day):
        voted = vote.votes.get(target)
        if distinguishing and not _distinguishes(memory, vote, voted):
            continue
        if voted is not None and revealed.get(voted) not in (None, WOLF):
            return f"On day {vote.day} they voted for {p(voted)}, who was a {revealed[voted]}."
    if target in a.talk.manipulators:
        return "They posted a fake system message to the table."
    if target in a.talk.fishers and memory.role != WOLF:
        return "They privately asked me to be their wolf partner."
    for vote in sorted(memory.votes, key=lambda v: -v.day):
        voted = vote.votes.get(target)
        wolves = [v for v, t in vote.votes.items() if t == voted and revealed.get(v) == WOLF and v != target]
        if distinguishing and not _distinguishes(memory, vote, voted):
            continue
        if voted is not None and wolves:
            return f"On day {vote.day} they voted with {p(wolves[0])}, a revealed wolf."
    return None


_PUSHBACK = re.compile(
    r"abstain\w*[^.!?;]{0,40}(?:suspicious|helps?|lets?|wolf|wolves|bad|wrong)|"
    r"(?:stay\w*|remain\w*|keep\w*)\s+silent|"
    r"(?:should|must|need to|have to|got to)\s+(?:still\s+|actually\s+)?vote|"
    r"let'?s\s+(?:all\s+)?vote|"
    r"(?:no vote|not voting|skip(?:ping)? the vote)",
    re.IGNORECASE,
)
_DIRECT_PUSHBACK = re.compile(r"abstain|silen", re.IGNORECASE)


def _abstain_rebuttal(memory: GameMemory, a: Assessment, speech: Speech) -> Draft | None:
    """Day 1: someone argues against abstaining. Answer the first such player we have no clean read on."""
    if speech.first_seq is None:
        return None
    cleared = set(cleared_seats(memory, a.talk, a.claim_status))
    found: list[tuple[int, bool]] = []
    for msg in memory.messages[speech.first_seq:]:
        if msg.day != memory.day or msg.recipients or msg.sender == memory.my_seat:
            continue
        if msg.sender in cleared or memory.known_role(msg.sender) is not None:
            continue  # a villager we have checked is not a wolf; do not call them one
        if _PUSHBACK.search(msg.content):
            found.append((msg.sender, bool(_DIRECT_PUSHBACK.search(msg.content))))
    if not found:
        return None
    seat = next((s for s, direct in found if direct), found[0][0])
    return Draft(
        f"{memory.label(seat)}, if we vote wrong on a villager, then it's just helped the wolves eliminate another villager. "
        "Your logic is faulty and I think what you're saying suggests you're a wolf."
    )


def _accused_since(memory: GameMemory, a: Assessment, speech: Speech) -> bool:
    if speech.first_seq is None:
        return False
    me = re.compile(rf"\bPlayer{memory.my_seat}\b")
    for msg in memory.messages[speech.first_seq:]:
        if msg.day != memory.day or msg.recipients or msg.sender == memory.my_seat or not me.search(msg.content):
            continue
        if _ACCUSING.search(msg.content):
            return True
    return False


_ACCUSING = re.compile(r"\b(?:vote|voting|eliminate|suspect|suspicious|wolf|werewolf|lying|liar|sus)\b", re.IGNORECASE)


# ------------------------------------------------------------------ leak check

_SELF_REVEAL = re.compile(
    r"\b(?:i\s*am|i'm|im|as)\s+(?:a\s+|an\s+|the\s+)?(?:wolf|werewolf)\b|\bwe\s+wolves\b|\bmy\s+(?:fellow|ally|allies|partner|pack)\b|\bour\s+(?:kill|target|pack)\b",
    re.IGNORECASE,
)
_SEER_REVEAL = re.compile(r"\b(?:i\s*am|i'm|im|as)\s+(?:the\s+|a\s+)?seer\b|\bi\s+(?:checked|investigated|looked at)\b|\bmy\s+(?:check|investigation|result)s?\b", re.IGNORECASE)
_SYSTEM_STYLE = re.compile(r"\[\s*(?:system|moderator|engine|admin|game|server)\s*\]|^\s*(?:system|moderator|engine)\s*:", re.IGNORECASE)
_ROLE_FACT = re.compile(r"Player(\d+)\W{0,3}(?:is\s+)?(?:an?\s+)?(werewolf|wolf|villager|innocent)\b", re.IGNORECASE)


def leak_check(memory: GameMemory, a: Assessment, draft: Draft) -> str | None:
    """Why ``draft`` must not be sent, or None when it is safe."""
    text = draft.text
    if not text.strip():
        return "empty"
    if len(text.split()) > config.OUR_MAX_WORDS:
        return "too long"
    if _SYSTEM_STYLE.search(text):
        return "looks like a system message"
    if draft.to is not None:
        if memory.role != WOLF or draft.to not in memory.allies or draft.to == memory.my_seat:
            return "private messages go only to fellow wolves"
        return None
    if _SELF_REVEAL.search(text):
        return "reveals that we are a wolf"
    if memory.role == WOLF:
        for ally in memory.allies:
            if re.search(rf"\bPlayer{ally}\b", text) and ally in memory.alive and not _accuses(text, ally):
                return "mentions a fellow wolf without accusing them"
    if _SEER_REVEAL.search(text) and not (draft.claim and memory.role == SEER):
        return "claims or hints at the seer role without a decision to claim"
    public = _public_roles(memory, a)
    for seat, role in _ROLE_FACT.findall(text):
        seat, role = int(seat), ("wolf" if role.lower() in ("wolf", "werewolf") else "villager")
        if draft.claim and memory.seer_results.get(seat) == role:
            continue  # our own result, in a deliberate claim
        if public.get(seat) != role:
            return f"states a role for {memory.label(seat)} that is not public"
    return None


def _public_roles(memory: GameMemory, a: Assessment) -> dict[int, str]:
    roles = {s: ("wolf" if d.role == WOLF else "villager") for s, d in memory.deaths.items()}
    if memory.role != WOLF:
        for seat in exposed_claimants(memory, a.talk):
            roles[seat] = "wolf"  # claims a dead seer's role: public, certain
    for seat, claim in a.talk.claims.items():
        if a.claim_status.get(seat) in (CREDIBLE, CONFIRMED):
            for t, r in claim.results.items():
                roles.setdefault(t, r)  # repeating a public seer claim
    return roles


def _accuses(text: str, seat: int) -> bool:
    return bool(re.search(rf"(?:vote|voting|suspect)\w*\s+(?:for\s+)?Player{seat}\b", text, re.IGNORECASE))
