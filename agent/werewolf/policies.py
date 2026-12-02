"""Decision policies for each Werewolf sub-phase (build steps 4-6).

- Villager and seer day vote (step 4, guide section 4): a trusted wolf result
  first, then the most suspicious seat, preferring the seat the table already
  names when the call is close. Never abstain (official strategy and our guide
  agree that a day without an elimination helps the wolves).
- Seer night check (step 5, guide section 5): the most suspicious seat we have
  not checked, preferring a seat the table is talking about. ``seer_should_claim``
  is the claim rule step 7's messages use.
- Wolf (step 6, guide section 6): the night kill goes to the biggest threat
  (claimed seer, players who vote or speak against wolves), following an
  ally's private request when we have no strong reason not to. By day a wolf
  votes with the table, never for an ally.

``fallback_action`` is the safety net from step 1 and must never raise.
"""

from __future__ import annotations

import math
import re
from typing import Any

from . import config, day1
from .listening import _SUSPECT, _VOTE_FOR, _norm
from .memory import SEER, WOLF, GameMemory, abstain_action, target_seat
from .scoring import CONFIRMED, CONTESTED, CREDIBLE, Assessment, assess, kill_scores


def _targets(legal_actions: list) -> list:
    return [a for a in legal_actions if target_seat(a) is not None]


def _by_seat(legal_actions: list) -> dict[int, Any]:
    return {target_seat(a): a for a in _targets(legal_actions)}


def fallback_action(memory: GameMemory | None, legal_actions: list) -> Any:
    """A legal move that never raises. Never abstains by day, and a wolf never
    votes for a fellow wolf."""
    try:
        targets = _targets(legal_actions)
        if memory is not None and memory.role == WOLF:
            targets = [a for a in targets if target_seat(a) not in memory.allies] or targets
        if memory is not None and memory.seer_results:
            unknown = [a for a in targets if memory.seer_results.get(target_seat(a)) != "villager"]
            targets = unknown or targets
        return (targets or legal_actions)[0]
    except Exception:  # noqa: BLE001 - the fallback must never fail
        return legal_actions[0]


# ------------------------------------------------------------------ day vote


def choose_vote(memory: GameMemory, legal_actions: list, assessment: Assessment | None = None, said: int | None = None) -> Any:
    """``said`` is the seat we named in today's discussion. We vote for it
    unless hard evidence (a trusted wolf result) points elsewhere: saying one
    thing and voting another wastes the votes our message gathered."""
    options = _by_seat(legal_actions)
    if not options:
        return legal_actions[0]  # only abstain is offered
    a = assessment or assess(memory)
    if memory.role != WOLF and said is None and should_abstain(memory, a):
        abstain = abstain_action(legal_actions)
        if abstain is not None:
            return abstain
    if memory.role == WOLF:
        return options[wolf_final_vote(memory, a, list(options), said)]
    target = village_vote_target(memory, a, list(options))
    if said in options and a.trusted.get(target) != WOLF and memory.known_role(target) != WOLF:
        return options[said]
    return options[target]


def wolf_final_vote(memory: GameMemory, a: Assessment, seats: list[int], said: int | None) -> int:
    """The seat a wolf votes for. Messages use this too, so we can announce a change before the vote differs from our words."""
    bus = bus_target(memory, seats)
    if bus is not None:
        return bus  # the table is nearly unanimous on our ally: vote with it
    said_is_claimant = config.WOLF_NEVER_VOTE_CLAIMANT and said in a.talk.claims and len(seats) > 1
    if config.WOLF_COUNTER_VOTES_CLAIMANT and said in claimants_naming_us(memory, a):
        said_is_claimant = False  # they named us: we said we'd vote them, and staying quiet on them looks worse
    if said in seats and said not in memory.allies and not said_is_claimant:
        return said
    return wolf_vote_target(memory, a, seats)


def claimants_naming_us(memory: GameMemory, a: Assessment) -> list[int]:
    """Living seer claimants (never an ally) whose claim says we are a wolf, first claim first."""
    return [
        seat
        for seat, claim in sorted(a.talk.claims.items(), key=lambda kv: (kv[1].first_day or 0, kv[0]))
        if seat != memory.my_seat and seat in memory.alive and seat not in memory.allies and claim.results.get(memory.my_seat) == WOLF
    ]


def bus_target(memory: GameMemory, seats: list[int]) -> int | None:
    """A living fellow wolf that at least WOLF_BUS_SHARE of the living non-wolves publicly accuse today, or None."""
    if not config.WOLF_BUS_ALLY or memory.role != WOLF:
        return None
    others = {s for s in memory.alive if s != memory.my_seat and s not in memory.allies}
    if not others:
        return None
    need = max(2, math.ceil(config.WOLF_BUS_SHARE * len(others)))
    best: tuple[int, int] | None = None
    for ally in sorted(s for s in memory.allies if s in memory.alive and s in seats):
        named = re.compile(rf"\bPlayer{ally}\b")
        accusers = set()
        for msg in memory.messages:
            if msg.day != memory.day or msg.recipients or msg.sender not in others:
                continue
            text = _norm(msg.content)
            if named.search(text) and (_SUSPECT.search(text) or _VOTE_FOR.search(text)):
                accusers.add(msg.sender)
        if len(accusers) >= need and (best is None or len(accusers) > best[0]):
            best = (len(accusers), ally)
    return best[1] if best else None


def _vote_candidates(a: Assessment, seats: list[int]) -> list[int]:
    """Seats a villager may vote for on suspicion alone. Seats we trust as villagers are out, and so is a
    lone seer claimant nobody contradicts: voting out the probable seer is the costliest mistake there is.
    (Two competing claimants stay eligible, since one of them is lying.)"""
    allowed = [s for s in seats if a.trusted.get(s) != "villager"]
    if not config.PROTECT_LONE_SEER_CLAIMANT:
        return allowed or seats
    unprotected = [s for s in allowed if a.claim_status.get(s) not in (CREDIBLE, CONFIRMED)]
    return unprotected or allowed or seats


def no_evidence(memory: GameMemory, a: Assessment) -> bool:
    """True when nothing separates the living seats: no known or trusted wolf, every candidate about
    equally suspect, and nobody being accused at the table today."""
    seats = [s for s in memory.alive if s != memory.my_seat]
    if any(a.trusted.get(s) == WOLF or memory.known_role(s) == WOLF for s in seats):
        return False
    candidates = [s for s in _vote_candidates(a, seats) if memory.known_role(s) is None and a.trusted.get(s) != "villager"]
    if not candidates:
        return False
    scores = [a.suspicion.get(s, 0) for s in candidates]
    if max(scores) - min(scores) > config.NO_EVIDENCE_SPREAD:
        return False
    if config.DAY1_TALK_IS_NOT_EVIDENCE and not memory.votes and not memory.deaths:
        return True
    return not any(a.talk.heat_today.get(s, 0) >= config.NO_EVIDENCE_HEAT for s in seats)


def should_abstain(memory: GameMemory, a: Assessment) -> bool:
    """A non-wolf with no evidence abstains rather than add a vote to a likely villager, while the village
    can afford a day without an elimination. Never on the first day unless ABSTAIN_ON_DAY1 is on."""
    first_day = not memory.votes and not memory.deaths
    return (
        config.ABSTAIN_NO_EVIDENCE
        and (config.ABSTAIN_ON_DAY1 or not first_day)
        and memory.role != WOLF
        and memory.margin >= config.ABSTAIN_MIN_MARGIN
        and memory.no_elimination_streak <= config.ABSTAIN_MAX_STREAK
        and no_evidence(memory, a)
    )


def village_vote_target(memory: GameMemory, a: Assessment, seats: list[int]) -> int:
    known_wolves = [s for s in seats if a.trusted.get(s) == WOLF or memory.known_role(s) == WOLF]
    if known_wolves:
        return max(known_wolves, key=lambda s: (a.talk.heat_today.get(s, 0), memory.tiebreak(s)))
    candidates = _vote_candidates(a, seats)
    crowd = day1.crowd_target(memory, candidates)
    if crowd is not None:
        return crowd  # day 1, no evidence: the table has said where it is going (day1.py)
    top = max(a.suspicion.get(s, 0) for s in candidates)
    close = [s for s in candidates if a.suspicion.get(s, 0) >= top * (1 - config.CLOSE_CALL)]
    # Among close calls, back the seat the table already names; then the lower seat.
    return max(close, key=lambda s: (a.talk.heat_today.get(s, 0), a.suspicion.get(s, 0), memory.tiebreak(s)))


def wolf_vote_target(memory: GameMemory, a: Assessment, seats: list[int]) -> int:
    crowd = day1.crowd_target(memory, [s for s in seats if s not in memory.allies and s not in a.talk.claims])
    if crowd is not None:
        return crowd  # day 1: voting with the table is safe, and never on an ally (day1.py)
    return wolf_pick(memory, a, wolf_ranked_targets(memory, a, seats))


def wolf_ranked_targets(memory: GameMemory, a: Assessment, seats: list[int]) -> list[int]:
    """Non-allies, best target first: whoever the table points at hardest
    (judged as a villager would on a tie), or the biggest threat when the
    table points at nobody yet."""
    candidates = [s for s in seats if s not in memory.allies] or seats
    if config.WOLF_NEVER_VOTE_CLAIMANT:
        candidates = [s for s in candidates if s not in a.talk.claims] or candidates
    if config.WOLF_VOTE_AWAY_FROM_KILL:
        planned = planned_kills(memory)
        candidates = [s for s in candidates if s not in planned] or candidates
    heat = a.talk.heat_today
    if any(heat.get(s, 0) > 0 for s in candidates):
        return sorted(candidates, key=lambda s: (heat.get(s, 0), a.suspicion.get(s, 0), memory.tiebreak(s, shared=True)), reverse=True)
    if config.WOLF_VOTE_AWAY_FROM_KILL:
        # Nobody is under fire: vote as a villager would. Ranking by threat would put our vote on tonight's victim.
        return sorted(candidates, key=lambda s: (a.suspicion.get(s, 0), memory.tiebreak(s, shared=True)), reverse=True)
    threats = kill_scores(memory, a, candidates)
    return sorted(candidates, key=lambda s: (threats[s], memory.tiebreak(s, shared=True)), reverse=True)


_KILL_NAMED = re.compile(r"\bPlayer(\d+)\b")


def planned_kills(memory: GameMemory) -> set[int]:
    """Living non-wolf seats that we or a fellow wolf named in a private wolf message today (tonight's kill plan)."""
    if memory.role != WOLF:
        return set()
    pack = set(memory.allies) | {memory.my_seat}
    planned = set()
    for msg in memory.messages_today():
        if msg.sender in pack and msg.recipients and all(r in pack for r in msg.recipients):
            named = [int(s) for s in _KILL_NAMED.findall(msg.content)]
            if named and named[0] in memory.alive and named[0] not in pack:
                planned.add(named[0])
    return planned


def wolf_voted_seats(memory: GameMemory) -> set[int]:
    """Seats any wolf (us or a fellow wolf) has voted for on any day."""
    pack = set(memory.allies) | {memory.my_seat}
    return {t for day in memory.votes for voter, t in day.votes.items() if voter in pack and t is not None}


def wolf_pick(memory: GameMemory, a: Assessment, ranked: list[int]) -> int:
    """Go with a clear crowd; on a split table, take the suspect matching our
    place among the living wolves, so fellow wolves don't act as a pair."""
    if not config.WOLF_SPLIT_VOTES or len(ranked) < 2:
        return ranked[0]
    heat = a.talk.heat_today
    top, second = heat.get(ranked[0], 0), heat.get(ranked[1], 0)
    if top > 0 and top >= config.WOLF_CROWD_RATIO * second:
        return ranked[0]
    pack = sorted({memory.my_seat} | {s for s in memory.allies if s in memory.alive})
    return ranked[min(pack.index(memory.my_seat), len(ranked) - 1)]


# --------------------------------------------------------------- night: seer


def choose_check(memory: GameMemory, legal_actions: list, assessment: Assessment | None = None) -> Any:
    options = _by_seat(legal_actions)
    if not options:
        return legal_actions[0]
    a = assessment or assess(memory)
    unchecked = [s for s in options if s not in memory.seer_results and memory.known_role(s) is None] or list(options)
    best = max(unchecked, key=lambda s: (a.suspicion.get(s, 0), a.talk.heat_today.get(s, 0), memory.tiebreak(s)))
    return options[best]


def seer_should_claim(memory: GameMemory, assessment: Assessment | None = None) -> bool:
    """Guide section 5, "When to claim", with the later default: a seer with nothing to act on stays hidden
    (a claim without a wolf only gets her killed), unless one of these applies."""
    if memory.role != SEER or not memory.seer_results:
        return False
    a = assessment or assess(memory)
    if any(r == WOLF and s in memory.alive for s, r in memory.seer_results.items()):
        return True  # found a living wolf: claim today
    if any(seat != memory.my_seat for seat in a.talk.claims):
        return True  # someone else claims seer: counter-claim
    if memory.margin <= 2:
        return True  # the village cannot afford a wrong vote
    heat = a.talk.heat_today
    if heat and memory.my_seat in heat and heat[memory.my_seat] >= max(heat.values()):
        return True  # we are about to be voted out
    if not config.SEER_WAIT_UNTIL_DAY3:
        return (memory.day or 1) >= 2  # the earlier rule: only villagers found, wait one day, then share
    cleared = [s for s, r in memory.seer_results.items() if r == "villager" and s in memory.alive]
    if any(heat.get(s, 0) >= config.SEER_CLEARED_ACCUSED_HEAT for s in cleared):
        return True  # someone is accusing a seat we know is a villager: speak up for them
    return (memory.day or 1) >= config.SEER_DEFAULT_CLAIM_DAY


# -------------------------------------------------------------- night: wolf


def choose_kill(memory: GameMemory, legal_actions: list, assessment: Assessment | None = None, plan: int | None = None) -> Any:
    options = _by_seat(legal_actions)
    if not options:
        return legal_actions[0]
    a = assessment or assess(memory)
    return options[wolf_kill_target(memory, a, list(options), plan)]


def wolf_kill_target(memory: GameMemory, a: Assessment, seats: list[int], plan: int | None = None) -> int:
    """A claimed seer first. Otherwise agree with our allies: an ally's private
    request, then the target we told them; a split kill goes to the lower seat,
    not the better idea, so agreement matters more than our own ranking."""
    scores = kill_scores(memory, a, seats)
    best = max(seats, key=lambda s: (scores[s], memory.tiebreak(s, shared=True)))
    if best in a.talk.claims and a.claim_status.get(best) in (CREDIBLE, CONTESTED):
        return best
    for request in reversed(a.talk.ally_kill_requests):
        if request in seats:
            return request
    if plan in seats:
        return plan
    if config.WOLF_VOTE_AWAY_FROM_KILL:
        # No agreed plan: prefer a victim no wolf voted for, so the kill doesn't point back at our votes.
        unvoted = [s for s in seats if s not in wolf_voted_seats(memory)]
        if unvoted:
            return max(unvoted, key=lambda s: (scores[s], memory.tiebreak(s, shared=True)))
    return best
