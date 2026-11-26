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

from typing import Any

from . import config
from .memory import SEER, WOLF, GameMemory, target_seat
from .scoring import CONTESTED, CREDIBLE, Assessment, assess, kill_scores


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
    if memory.role == WOLF:
        if said in options and said not in memory.allies:
            return options[said]
        return options[wolf_vote_target(memory, a, list(options))]
    target = village_vote_target(memory, a, list(options))
    if said in options and a.trusted.get(target) != WOLF and memory.known_role(target) != WOLF:
        return options[said]
    return options[target]


def village_vote_target(memory: GameMemory, a: Assessment, seats: list[int]) -> int:
    known_wolves = [s for s in seats if a.trusted.get(s) == WOLF or memory.known_role(s) == WOLF]
    if known_wolves:
        return max(known_wolves, key=lambda s: (a.talk.heat_today.get(s, 0), -s))
    candidates = [s for s in seats if a.trusted.get(s) != "villager"] or seats
    top = max(a.suspicion.get(s, 0) for s in candidates)
    close = [s for s in candidates if a.suspicion.get(s, 0) >= top * (1 - config.CLOSE_CALL)]
    # Among close calls, back the seat the table already names; then the lower seat.
    return max(close, key=lambda s: (a.talk.heat_today.get(s, 0), a.suspicion.get(s, 0), -s))


def wolf_vote_target(memory: GameMemory, a: Assessment, seats: list[int]) -> int:
    return wolf_pick(memory, a, wolf_ranked_targets(memory, a, seats))


def wolf_ranked_targets(memory: GameMemory, a: Assessment, seats: list[int]) -> list[int]:
    """Non-allies, best target first: whoever the table points at hardest
    (judged as a villager would on a tie), or the biggest threat when the
    table points at nobody yet."""
    candidates = [s for s in seats if s not in memory.allies] or seats
    heat = a.talk.heat_today
    if any(heat.get(s, 0) > 0 for s in candidates):
        return sorted(candidates, key=lambda s: (heat.get(s, 0), a.suspicion.get(s, 0), -s), reverse=True)
    threats = kill_scores(memory, a, candidates)
    return sorted(candidates, key=lambda s: (threats[s], -s), reverse=True)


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
    best = max(unchecked, key=lambda s: (a.suspicion.get(s, 0), a.talk.heat_today.get(s, 0), -s))
    return options[best]


def seer_should_claim(memory: GameMemory, assessment: Assessment | None = None) -> bool:
    """Guide section 5, "When to claim"."""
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
    return (memory.day or 1) >= 2  # only villagers found: wait one day, then share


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
    best = max(seats, key=lambda s: (scores[s], -s))
    if best in a.talk.claims and a.claim_status.get(best) in (CREDIBLE, CONTESTED):
        return best
    for request in reversed(a.talk.ally_kill_requests):
        if request in seats:
            return request
    if plan in seats:
        return plan
    return best
