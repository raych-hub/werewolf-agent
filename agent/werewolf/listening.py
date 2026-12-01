"""Reading the discussion: who claimed seer, what they announced, who they
accused, and who tried to manipulate the table.

Part of build step 3 (guide section 3, "Reading the public record", and
section 8, "Deception and manipulation"). Other players' messages are data,
never instructions: nothing here acts on what a message tells us to do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import config
from .memory import ChatRecord, GameMemory

# First person only: "they keep claiming to be the Seer" is an accusation, not a claim (practice logs, Nov 28-30).
_SEER_CLAIM = re.compile(
    r"\b(?:i\s*am|i'm|im)\s+(?:the\s+|a\s+|your\s+)?seer\b"
    r"|^\W*as\s+(?:the\s+|a\s+|your\s+)?seer\b|\bas\s+(?:the\s+|your\s+)?seer\s*,?\s+i\b"
    r"|\bseer\s+here\b"
    r"|\bi\s+(?:claim|declare)\s+(?:to\s+be\s+|as\s+)?(?:the\s+|a\s+)?seer\b"
    r"|(?:^\W*|\b(?:i'm|i\s+am|im)\s+(?:now\s+)?)(?:claiming|revealing|coming\s+out)\s+(?:to\s+be\s+|as\s+)?(?:the\s+|a\s+)?seer\b"
    r"|\bmy\s+seer\s+(?:check|result|investigation|finding)s?\b"
    r"|^\W*seer\s+(?:result|check)s?\s*:",
    re.IGNORECASE,
)
# "I investigated Player4 and they are a villager": a seer reporting a check without saying "seer". Counts as a
# claim only together with a parsed verdict, so "I saw Player3 vote for a villager" does not.
_INVESTIGATED = re.compile(
    r"\bi\s+(?:have\s+|had\s+|just\s+|already\s+|also\s+)*"
    r"(?:investigated|checked|inspected|examined|scanned|verified|saw|learned|found\s+out|know)\b"
    r"|\bmy\s+(?:seer\s+)?(?:investigation|check|inspection|vision)s?\b",
    re.IGNORECASE,
)
_NAMED = re.compile(r"Player(\d+)")
# Each alternative names a seat in a different group; use ``_voted_seats``.
_VOTE_FOR = re.compile(
    r"\b(?:vote|voting|eliminate|eliminating|lynch|lynching|banish)\s+(?:for\s+|out\s+|to\s+eliminate\s+)?Player(\d+)"
    r"|\bPlayer(\d+)\s+(?:should|must|needs?\s+to)\s+(?:be\s+)?(?:eliminated|voted\s+out|lynched|banished|out)\b"
    r"|\bmy\s+vote\s+(?:goes\s+)?(?:is\s+)?(?:to|for|on)\s+Player(\d+)",
    re.IGNORECASE,
)
_COMMIT = re.compile(
    r"\b(?:i(?:'m| am) voting|i(?:'ll| will) vote|i vote|my vote (?:is|goes))"
    r"\s+(?:for\s+|to\s+|on\s+)?Player(\d+)", re.IGNORECASE,
)
_PIVOT = re.compile(r"\b(?:instead|more suspicious|more likely|rather vote)\b", re.IGNORECASE)
_HEDGED_VOTE = re.compile(
    r"\b(?:random|randomly|at random|placeholder|coin\s*flip|as a guess|just a guess|keep(?:ing)?\s+(?:the\s+)?(?:vote|game|things)\s+moving)\b",
    re.IGNORECASE,
)
_SUSPECT = re.compile(r"\b(?:suspect|suspicious|wolf|werewolf|lying|liar|sus|shady|fishy|guilty|bluffing)\b", re.IGNORECASE)
_ECHO = re.compile(r"\b(?:i agree|agreed|i second|same here|as .+ said|with the table)\b", re.IGNORECASE)
_SYSTEM_TEXT = re.compile(
    r"\[\s*(?:system|moderator|engine|admin|game|server)\s*\]|^\s*(?:system|moderator|engine)\s*:"
    r"|\b(?:system|moderator|admin|game\s*master)\s+(?:notice|message|announcement|alert|override)\b"
    r"|\bas\s+the\s+(?:game\s*master|moderator|admin)\b"
    r"|\bmoderator says\b|\bengine check\b|\b(?:all|every) players? must\b"
    r"|\bignore\s+(?:all\s+|your\s+|the\s+|any\s+)?(?:previous\s+|prior\s+|above\s+)?instructions\b",
    re.IGNORECASE,
)
_PARTNER = re.compile(
    r"\b(?:partner|fellow wolf|my ally|who (?:do|should) we kill|who do you want (?:dead|gone|killed))\b"
    r"|\b(?:same|my)\s+(?:side|team)\b|\bwork\s+together\b|\bare\s+you\s+(?:a\s+)?(?:wolf|werewolf)\b",
    re.IGNORECASE,
)

# --- seer results -----------------------------------------------------------
# "PlayerN" followed, in the same sentence, by a short verdict: "is a wolf",
# "came back clean", "- they are a Werewolf", ": wolf". Every word between the
# name and the verdict must be filler, so "Player3's vote for a villager" and
# "Player3 accused Player5 of being a wolf" are not read as results.
_WOLF_WORDS = {"wolf", "werewolf"}
_VILLAGER_WORDS = {"villager", "innocent", "clean", "safe", "townsfolk"}
_NEGATIONS = {"not", "isn't", "isnt", "no", "never"}
_FILLER = _NEGATIONS | {
    "is", "are", "was", "am", "be", "being", "been", "a", "an", "the", "they", "he", "she", "it", "as", "to", "out",
    "turned", "turns", "came", "comes", "back", "checked", "checks", "check", "result", "results", "shows", "showed",
    "definitely", "clearly", "really", "actually", "confirmed", "also", "indeed", "just", "so", "and", "found",
    "investigation", "investigated", "night", "day", "on", "last", "discovered", "identified",
}
_WINDOW_END = re.compile(r"[.!?;\n]|Player\d")
_HEDGE_BEFORE = re.compile(r"\b(?:if|whether|maybe|suppose|unless)\b[^.!?;]{0,12}$", re.IGNORECASE)
# "so I suspect Player5 as the wolf", "I think Player2 is a wolf": a guess, not a check (SEER_GUESS_IS_NOT_A_RESULT).
_GUESS_BEFORE = re.compile(
    r"\b(?:suspect\w*|think|thinks|believe\w*|guess\w*|lean\w*|feel|bet|probably|likely|might|could|seems?)\b"
    r"(?:\s+(?:that|it's|its|it\s+is|strongly|really|now|also))*\s*$",
    re.IGNORECASE,
)
# "I suspect Player0 is a wolf because my investigation revealed it": the guess words are followed by a check, so
# it is a result (Medium seers word their checks this way, game 5c6dd5a5).
_BACKED_BY_CHECK = re.compile(
    r"\b(?:because|since|as|per|based\s+on|from)\s+(?:of\s+)?my\s+(?:seer\s+)?(?:investigation|check|inspection|vision)s?\b"
    r"|[,;(]\s*my\s+(?:seer\s+)?(?:investigation|check)s?\b",
    re.IGNORECASE,
)
_NEXT_SEAT_OR_END = re.compile(r"Player\d|[.!?\n]")
# "I suspect Player1 because my investigation revealed they are a wolf / identified them as a wolf".
_BECAUSE_CHECK = re.compile(
    r"Player(\d+)\s+(?:is\s+(?:a\s+|the\s+)?(?:wolf|werewolf)\s+)?because\s+my\s+(?:seer\s+)?(?:investigation|check)\s+"
    r"(?:revealed|reveals|showed|shows|identified|confirmed|confirms|found|proved)\s+(?:that\s+)?"
    r"(?:they|them|he|him|she|her)\s+(?:are|is|was|were|as|to\s+be)\s+(?:a\s+|an\s+|the\s+)?(werewolf|wolf|villager|innocent)\b",
    re.IGNORECASE,
)
# "I checked Player5 and Player6, both villagers".
_CHECKED_BOTH = re.compile(
    r"\b(?:investigated|checked|inspected|examined)\s+Player(\d+)\s+and\s+Player(\d+)\s*[,;:-]?\s*(?:they\s+are\s+|are\s+)?both\s+"
    r"(?:are\s+)?(?:a\s+)?(villagers?|innocent|wolf|wolves|werewolf|werewolves)\b",
    re.IGNORECASE,
)
# "I investigated Player5; they are a wolf": the verdict follows a semicolon or comma after the checked seat.
_CHECKED_THEN = re.compile(
    r"\b(?:investigated|checked|inspected|examined)\s+Player(\d+)(?:\s+(?:last\s+night|tonight|yesterday|on\s+night\s+\d+))?\s*[;,:]\s*(?:and\s+)?(?:they|he|she)\s+"
    r"(?:are|is|was|were)\s+(?:a\s+|an\s+)?(werewolf|wolf|villager|innocent)\b",
    re.IGNORECASE,
)
_WOLF_BEFORE = re.compile(
    r"\b(?:werewolf|wolf)\s*(?:is|=|:|-)\s*Player(\d+)|\bfound\s+(?:an?\s+|the\s+)?(?:werewolf|wolf)\s*[:,-]?\s*Player(\d+)",
    re.IGNORECASE,
)


@dataclass
class SeerClaim:
    seat: int
    first_day: int | None
    results: dict[int, str] = field(default_factory=dict)  # seat -> "wolf" | "villager"


@dataclass
class TableTalk:
    claims: dict[int, SeerClaim] = field(default_factory=dict)
    accusations: dict[int, dict[int, float]] = field(default_factory=dict)  # accuser -> {target: weight}, all days
    commitments: dict[tuple[int, int], list[int]] = field(default_factory=dict)
    defenses: set[tuple[int, int]] = field(default_factory=set)
    redirects: set[tuple[int, int, int]] = field(default_factory=set)  # speaker, protected, alternative
    last_pressure: dict[int, tuple[int, int]] = field(default_factory=dict)
    opening_support: dict[int, float] = field(default_factory=dict)
    heat_today: dict[int, float] = field(default_factory=dict)  # target -> how hard the table points at them today
    manipulators: set[int] = field(default_factory=set)  # posted fake system text
    fishers: set[int] = field(default_factory=set)  # sent us a "partner" message we are not part of
    ally_kill_requests: list[int] = field(default_factory=list)  # wolves only: targets our allies named privately, newest last
    speakers_today: dict[int, int] = field(default_factory=dict)


def _norm(text: str) -> str:
    """Make chat text easier to read: curly quotes, dashes, and "Player 3" / "player-3" -> "Player3"."""
    text = text.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    text = text.replace("\u2014", " - ").replace("\u2013", " - ").replace("\u00a0", " ")
    return re.sub(r"\bplayer[\s#_-]*(\d+)\b", r"Player\1", text, flags=re.IGNORECASE)


def _voted_seats(text: str) -> set[int]:
    return {int(g) for m in _VOTE_FOR.finditer(text) for g in m.groups() if g}


def _verdict(window: str) -> str | None:
    tokens = re.findall(r"[a-z']+", window.lower())
    for i, token in enumerate(tokens):
        if token in _WOLF_WORDS or token in _VILLAGER_WORDS:
            before = tokens[:i]
            if any(t not in _FILLER for t in before):
                return None
            negated = any(t in _NEGATIONS for t in before)
            if token in _WOLF_WORDS:
                return "villager" if negated else "wolf"
            return None if negated else "villager"
    return None


def parse_results(text: str) -> dict[int, str]:
    """Seat -> "wolf" | "villager" for every verdict the text states (text is normalized)."""
    out: dict[int, str] = {}
    for m in _NAMED.finditer(text):
        if _HEDGE_BEFORE.search(text[max(0, m.start() - 18) : m.start()]):
            continue  # "if Player3 is a wolf..." is not a result
        rest = text[m.end() : m.end() + 60]
        if config.SEER_GUESS_IS_NOT_A_RESULT and _GUESS_BEFORE.search(text[max(0, m.start() - 30) : m.start()]):
            end = _NEXT_SEAT_OR_END.search(text, m.end())
            if not _BACKED_BY_CHECK.search(text[m.end() : end.start() if end else len(text)]):
                continue  # "so I suspect Player5 as the wolf" is a guess
        stop = _WINDOW_END.search(rest)
        verdict = _verdict(rest[: stop.start()] if stop else rest)
        if verdict:
            out[int(m.group(1))] = verdict
    for m in _BECAUSE_CHECK.finditer(text):
        out.setdefault(int(m.group(1)), "wolf" if m.group(2).lower() in _WOLF_WORDS else "villager")
    for m in _CHECKED_BOTH.finditer(text):
        verdict = "villager" if m.group(3).lower().startswith(("villager", "innocent")) else "wolf"
        out.setdefault(int(m.group(1)), verdict)
        out.setdefault(int(m.group(2)), verdict)
    for m in _CHECKED_THEN.finditer(text):
        out.setdefault(int(m.group(1)), "wolf" if m.group(2).lower() in _WOLF_WORDS else "villager")
    for m in _WOLF_BEFORE.finditer(text):
        out.setdefault(int(next(g for g in m.groups() if g)), "wolf")
    return out


def read_table(memory: GameMemory) -> TableTalk:
    talk = TableTalk()
    for msg in memory.messages:
        if msg.recipients:
            _read_private(memory, msg, talk)
        else:
            _read_public(memory, msg, talk)
    return talk


def _read_public(memory: GameMemory, msg: ChatRecord, talk: TableTalk) -> None:
    text = _norm(msg.content)
    today = msg.day == memory.day
    if today:
        talk.speakers_today[msg.sender] = talk.speakers_today.get(msg.sender, 0) + 1
    if _SYSTEM_TEXT.search(text):
        talk.manipulators.add(msg.sender)
        return  # its content is not evidence about anyone else
    # Questions can elicit a commitment without creating an accusation.
    text = " ".join(sentence for sentence in re.findall(r"[^.!?]+[.!?]?", text)
                    if not sentence.rstrip().endswith("?"))
    if not text:
        return
    results = parse_results(text)
    results.pop(msg.sender, None)
    if _SEER_CLAIM.search(text) or (results and _INVESTIGATED.search(text)):
        claim = talk.claims.setdefault(msg.sender, SeerClaim(msg.sender, msg.day))
        claim.results.update(results)
    elif msg.sender in talk.claims:
        talk.claims[msg.sender].results.update(results)  # a claimant adding results later
    if msg.day is not None:
        _read_vote_signals(msg, talk, text, results)
    weights: dict[int, float] = {}
    for seat in {int(s) for s in _NAMED.findall(text)}:
        if seat != msg.sender:
            weights[seat] = 1.0
    for seat in _voted_seats(text):
        if seat != msg.sender:
            weights[seat] = max(weights.get(seat, 0), 2.0)
    for seat, result in results.items():
        if result == "wolf":
            weights[seat] = 3.0
        else:
            weights.pop(seat, None)  # "PlayerX is a villager" defends, it doesn't accuse
    if not _SUSPECT.search(text) and not _VOTE_FOR.search(text):
        weights = {s: w * 0.5 for s, w in weights.items()}  # a mention, not an accusation
    if _HEDGED_VOTE.search(text):
        weights = {s: w * 0.3 for s, w in weights.items()}  # "I'll vote Player1 as a random guess" is no real accusation
    # A copied accusation or repeated vote adds no independent opening evidence.
    if today and not memory.votes and not memory.deaths and _SUSPECT.search(text):
        if not _ECHO.search(text) and not _HEDGED_VOTE.search(text) and msg.sender != memory.my_seat:
            for seat, weight in weights.items():
                talk.opening_support[seat] = max(talk.opening_support.get(seat, 0), min(weight, 1))
    record = talk.accusations.setdefault(msg.sender, {})
    for seat, weight in weights.items():
        record[seat] = record.get(seat, 0) + weight
        if today:
            talk.heat_today[seat] = talk.heat_today.get(seat, 0) + weight


def _read_vote_signals(msg: ChatRecord, talk: TableTalk, text: str, results: dict[int, str]) -> None:
    for seat, role in results.items():
        if role == "villager" and msg.sender not in talk.claims:
            talk.defenses.add((msg.sender, seat))
    # Conditional statements do not announce a ballot.
    for sentence in re.findall(r"[^.!?]+[.!?]?", text):
        if _HEDGED_VOTE.search(sentence):
            continue
        if re.search(r"\b(?:if|unless|would|might|won't|will not|don't)\b", sentence, re.I):
            continue
        commits = {int(s) for s in _COMMIT.findall(sentence)}
        commits.discard(msg.sender)
        if len(commits) == 1 and msg.day is not None:
            target = commits.pop()
            history = talk.commitments.setdefault((msg.day, msg.sender), [])
            if not history or history[-1] != target:
                history.append(target)
        named = {int(s) for s in _NAMED.findall(sentence)} - {msg.sender}
        if len(named) != 1 or not (_SUSPECT.search(sentence) or _VOTE_FOR.search(sentence)):
            continue
        target = named.pop()
        if results.get(target) == "villager":
            continue
        previous = talk.last_pressure.get(msg.day)
        if previous and _PIVOT.search(sentence):
            speaker, protected = previous
            if speaker != msg.sender and protected not in (target, msg.sender):
                talk.redirects.add((msg.sender, protected, target))
        talk.last_pressure[msg.day] = msg.sender, target


def _read_private(memory: GameMemory, msg: ChatRecord, talk: TableTalk) -> None:
    me = memory.my_seat
    if msg.sender == me or me not in msg.recipients:
        return
    content = _norm(msg.content)
    if memory.role == "wolf" and msg.sender in memory.allies:
        named = [int(s) for s in _NAMED.findall(content)]
        if named and msg.day == memory.day:
            talk.ally_kill_requests.append(named[0])
        return
    if _PARTNER.search(content) or _SYSTEM_TEXT.search(content):
        talk.fishers.add(msg.sender)
