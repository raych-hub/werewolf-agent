"""Suspicion, claim trust and kill scores (build step 3).

Everything here is computed from what our seat can see: the public record,
the discussion, and our own private knowledge. Policies (step 4-6) only rank
these numbers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from . import config
from .listening import _INVESTIGATED, _SEER_CLAIM, _SUSPECT, _SYSTEM_TEXT, TableTalk, _norm, _voted_seats, read_table
from .memory import SEER, WOLF, GameMemory

CONFIRMED, CREDIBLE, CONTESTED, FALSE = "confirmed", "credible", "contested", "false"


@dataclass
class Assessment:
    talk: TableTalk
    claim_status: dict[int, str]
    trusted: dict[int, str]  # seat -> wolf | villager, from our own checks or a seer we trust
    suspicion: dict[int, float]  # living seats other than us


def assess(memory: GameMemory) -> Assessment:
    talk = read_table(memory)
    status = claim_statuses(memory, talk)
    trusted = trusted_results(memory, talk, status)
    return Assessment(talk, status, trusted, suspicion_scores(memory, talk, status, trusted))


def seer_is_dead(memory: GameMemory) -> bool:
    """Every seer in the game is dead and their role was revealed (a game has config.SEERS of them)."""
    return sum(1 for d in memory.deaths.values() if d.role == SEER) >= max(config.SEERS, 1)


def exposed_claimants(memory: GameMemory, talk: TableTalk) -> set[int]:
    """Living players who claim to be the seer after the real seer died: a revealed role cannot be a lie, so
    these players are lying, and only a wolf has a reason to."""
    if not seer_is_dead(memory):
        return set()
    return {s for s in talk.claims if s != memory.my_seat and s in memory.alive and memory.role != SEER}


def claim_statuses(memory: GameMemory, talk: TableTalk) -> dict[int, str]:
    status: dict[int, str] = {}
    exposed = exposed_claimants(memory, talk)
    for seat, claim in talk.claims.items():
        if seat == memory.my_seat:
            continue
        revealed = memory.deaths.get(seat)
        if revealed is not None:
            status[seat] = CONFIRMED if revealed.role == SEER else FALSE
        elif seat in exposed:
            status[seat] = FALSE  # the seer is already dead and revealed, so this is a lie
        elif memory.role == SEER and config.SEERS <= 1:
            status[seat] = FALSE  # we are the only seer, so this claim is a lie
        elif memory.role == WOLF and seat in memory.allies:
            status[seat] = FALSE  # our ally's bluff
        elif any(memory.deaths.get(t) and (memory.deaths[t].role == WOLF) != (r == WOLF) for t, r in claim.results.items()):
            status[seat] = FALSE  # an announced result contradicted by a revealed role
        else:
            status[seat] = CREDIBLE
    live_claims = [s for s, st in status.items() if st == CREDIBLE]
    if memory.role == SEER and memory.my_seat in talk.claims:
        live_claims.append(memory.my_seat)
    confirmed = sum(1 for st in status.values() if st == CONFIRMED)
    if len(live_claims) + confirmed > max(config.SEERS, 1):
        for seat in live_claims:
            if seat in status:
                status[seat] = CONTESTED
    return status


def trusted_results(memory: GameMemory, talk: TableTalk, status: dict[int, str]) -> dict[int, str]:
    trusted: dict[int, str] = {}
    for seat, st in status.items():
        if st in (CONFIRMED, CREDIBLE):
            trusted.update(talk.claims[seat].results)
    if memory.role != WOLF:
        for seat in exposed_claimants(memory, talk):
            trusted[seat] = WOLF  # claiming to be a seer who is already dead: certainly a wolf
    trusted.update(memory.seer_results)  # our own checks override anything said
    trusted.pop(memory.my_seat, None)
    return trusted


def cleared_seats(memory: GameMemory, talk: TableTalk, status: dict[int, str]) -> dict[int, int]:
    """Seat -> the claimant (or our own seat, for our checks) that cleared it, for every seat a credible or
    confirmed seer called a villager. Includes us when a seer cleared us."""
    out: dict[int, int] = {}
    for seat, st in status.items():
        if st in (CONFIRMED, CREDIBLE) and seat in talk.claims:
            for target, result in talk.claims[seat].results.items():
                if result == "villager" and target != seat:
                    out.setdefault(target, seat)
    for target, result in memory.seer_results.items():
        if result == "villager":
            out[target] = memory.my_seat
    return out


_DEFENDING = re.compile(r"\b(?:believe|trust|support|credible|legit|not\s+a\s+(?:wolf|werewolf)|isn't\s+a\s+(?:wolf|werewolf))\b", re.IGNORECASE)


def lone_credible_claimant(memory: GameMemory, status: dict[int, str]) -> int | None:
    live = [s for s, st in status.items() if st == CREDIBLE and s in memory.alive and s != memory.my_seat]
    others = [st for s, st in status.items() if st in (CONTESTED, CONFIRMED)]
    return live[0] if len(live) == 1 and not others else None


def claim_attackers(memory: GameMemory, status: dict[int, str]) -> dict[int, float]:
    """Seat -> extra suspicion for players who publicly pushed against the one credible seer claimant after the
    claim was made: the first counts SUSPICION["attacked_lone_claimant"], later ones the smaller follower weight.
    Villagers only; asking the claimant to share a result is not an attack."""
    if not config.VILLAGE_PUNISH_CLAIM_ATTACKS or memory.role in (WOLF, SEER):
        return {}
    claimant = lone_credible_claimant(memory, status)
    if claimant is None:
        return {}
    ordered = sorted(memory.messages, key=lambda m: m.seq)
    claim_seq = next(
        (m.seq for m in ordered if m.sender == claimant and not m.recipients
         and (_SEER_CLAIM.search(_norm(m.content)) or _INVESTIGATED.search(_norm(m.content)))),
        None,
    )
    if claim_seq is None:
        return {}
    w = config.SUSPICION
    named = re.compile(rf"\bPlayer{claimant}\b")
    out: dict[int, float] = {}
    for msg in ordered:
        if msg.seq <= claim_seq or msg.recipients or msg.sender in (claimant, memory.my_seat) or msg.sender not in memory.alive:
            continue
        text = _norm(msg.content)
        if not named.search(text) or _SYSTEM_TEXT.search(text) or _DEFENDING.search(text):
            continue
        if not (_SUSPECT.search(text) or claimant in _voted_seats(text)):
            continue
        if msg.sender not in out:
            out[msg.sender] = w["followed_attack_on_lone_claimant"] if out else w["attacked_lone_claimant"]
    return out


def suspicion_scores(memory: GameMemory, talk: TableTalk, status: dict[int, str], trusted: dict[int, str]) -> dict[int, float]:
    w = config.SUSPICION
    me = memory.my_seat
    others = [s for s in memory.alive if s != me]
    known_wolves = {s for s in others if memory.known_role(s) == WOLF or trusted.get(s) == WOLF}
    unknown = [s for s in others if s not in known_wolves and memory.known_role(s) is None and trusted.get(s) != "villager"]
    hidden_wolves = max(0, memory.wolves_left - len(known_wolves) - (1 if memory.role == WOLF else 0))
    base = hidden_wolves / max(1, len(unknown))
    revealed = {s: d.role for s, d in memory.deaths.items()}
    cleared = cleared_seats(memory, talk, status)
    night_victims = [s for s, d in memory.deaths.items() if d.cause == "night_kill"]
    attackers = claim_attackers(memory, status)

    scores: dict[int, float] = {}
    for seat in others:
        if seat in known_wolves:
            scores[seat] = 10.0
            continue
        if memory.known_role(seat) is not None or trusted.get(seat) == "villager":
            scores[seat] = 0.0
            continue
        score = base
        for day in memory.votes:
            target = day.votes.get(seat)
            if target is None or target not in revealed:
                continue
            weight = w["voted_revealed_wolf"] if revealed[target] == WOLF else w["voted_revealed_villager"]
            share = sum(1 for t in day.votes.values() if t == target) / max(1, len(day.votes))
            if share > config.BANDWAGON_SHARE and (revealed[target] != WOLF or config.BANDWAGON_ALSO_WOLF_VOTES):
                weight *= config.BANDWAGON_DISCOUNT  # most of the table voted this way: weak evidence
            score += weight
            wolf_voters = [v for v, t in day.votes.items() if t == target and revealed.get(v) == WOLF and v != seat]
            if wolf_voters and revealed[target] != WOLF:
                score += w["voted_with_revealed_wolf"]
        st = status.get(seat)
        if st == FALSE:
            score += w["false_claim"]
        elif st == CONTESTED:
            score += w["contested_claim"]
        if seat in talk.manipulators:
            score += w["manipulation"]
        if seat in talk.fishers:
            score += w["fishing"]
        for target, weight in talk.accusations.get(seat, {}).items():
            if target in revealed and weight >= 2:
                score += w["accused_revealed_wolf"] if revealed[target] == WOLF else w["accused_revealed_villager"]
        for target, weight in talk.accusations.get(seat, {}).items():
            if weight >= 1.0 and target in cleared and cleared[target] != seat and target != seat:
                score += w["accused_cleared_villager"]
        for victim in night_victims:
            if talk.accusations.get(victim, {}).get(seat, 0) >= 2:
                score += w["killed_accuser"]
        score += attackers.get(seat, 0.0)
        scores[seat] = max(score, 0.01)
    return scores


def kill_scores(memory: GameMemory, assessment: Assessment, targets: list[int]) -> dict[int, float]:
    """Wolves only: how much each possible victim threatens us."""
    k = config.KILL
    talk = assessment.talk
    us = set(memory.allies) | {memory.my_seat}
    wolves = us | {s for s, d in memory.deaths.items() if d.role == WOLF}
    most_talk = max(talk.speakers_today.values(), default=0)
    most_heat = max(talk.heat_today.values(), default=0)
    scores: dict[int, float] = {}
    for seat in targets:
        score = 0.0
        st = assessment.claim_status.get(seat)
        if seat in talk.claims and st in (CREDIBLE, CONFIRMED):
            score += k["claimed_seer"]
        elif st == CONTESTED:
            score += k["contested_seer_claim"]
        score += k["voted_against_wolf"] * sum(1 for day in memory.votes if day.votes.get(seat) in wolves)
        score += k["accused_us"] * min(2.0, sum(talk.accusations.get(seat, {}).get(w, 0) for w in us) / 2)
        if most_talk:
            score += k["discussion_leader"] * talk.speakers_today.get(seat, 0) / most_talk
        if most_heat:
            score += k["already_suspected"] * talk.heat_today.get(seat, 0) / most_heat
        scores[seat] = score
    return scores
