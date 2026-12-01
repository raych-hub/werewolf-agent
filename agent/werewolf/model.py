"""Seat-local wolf beliefs and a contextual bandit for uncertain village votes."""

import json
import math
from functools import lru_cache
from pathlib import Path

from . import config
from .memory import SEER, VILLAGER, WOLF

ARMS = ("standard", "record", "consensus")
DEFAULT_MODEL = Path(__file__).with_name("vote_model.json")


@lru_cache(maxsize=4)
def load_values(path=DEFAULT_MODEL):
    if path == DEFAULT_MODEL and not path.exists():
        return {}
    data = json.loads(Path(path).read_text())
    if data["version"] != 1:
        raise ValueError("Unsupported Werewolf vote model version")
    return data["values"]


def village_vote_support(memory, assessment):
    if not memory.votes and not memory.deaths:
        return assessment.talk.opening_support
    return assessment.talk.heat_today


def wolf_beliefs(memory, assessment):
    """Fit soft odds to the remaining wolf count. Only seat-visible facts fix a role."""
    beliefs = {}
    odds = {}
    talk = assessment.talk
    has_public_record = bool(memory.votes or memory.deaths)
    reliability = {}
    if has_public_record:
        for speaker in talk.accusations:
            revealed = [memory.deaths[v.votes[speaker]].role for v in memory.votes
                        if v.votes.get(speaker) in memory.deaths]
            reliability[speaker] = (1 + revealed.count(WOLF)) / (3 + len(revealed))
    for seat in memory.alive:
        role = memory.known_role(seat)
        if role is not None or memory.role == WOLF:
            beliefs[seat] = float(role == WOLF)
            continue
        # A speaker's accusations carry more weight after their past votes
        # have hit publicly revealed wolves. Shrink sparse records toward neutral.
        if has_public_record:
            support = sum(min(targets.get(seat, 0), 3) * reliability[speaker]
                          for speaker, targets in talk.accusations.items()
                          if speaker != memory.my_seat)
        else:
            support = talk.opening_support.get(seat, 0) / 3
        score = assessment.suspicion.get(seat, 0)
        odds[seat] = math.exp(min(5, 0.55 * score + 0.4 * support))
    remaining = max(0, min(len(odds), memory.wolves_left - sum(beliefs.values())))
    if remaining in (0, len(odds)):
        beliefs.update(dict.fromkeys(odds, float(remaining > 0)))
        return beliefs
    low, high = 0.0, len(odds) / min(odds.values())
    for _ in range(32):
        scale = (low + high) / 2
        if sum(scale * w / (1 + scale * w) for w in odds.values()) < remaining:
            low = scale
        else:
            high = scale
    beliefs.update({s: high * w / (1 + high * w) for s, w in odds.items()})
    return beliefs


class VoteModel:
    def __init__(self, values=None, exploration=None):
        self.values = load_values() if values is None else values
        self.exploration = exploration
        self.choice = None
        self.beliefs = {}
        self.role_beliefs = {}

    def update(self, memory, assessment):
        self.beliefs = wolf_beliefs(memory, assessment)
        # Allocate remaining seer probability within each seat's non-wolf mass.
        seer = {s: 0.0 for s in memory.alive}
        if memory.my_seat in seer and memory.role == SEER:
            seer[memory.my_seat] = 1.0
        remaining = config.SEERS - sum(d.role == SEER for d in memory.deaths.values()) - sum(seer.values())
        eligible = {s for s in seer if s != memory.my_seat and self.beliefs[s] < 1}
        while remaining > 1e-10 and eligible:
            weights = {s: (1 - self.beliefs[s]) * (3 if assessment.claim_status.get(s) == "credible" else 1)
                       for s in eligible}
            total = sum(weights.values())
            for s, w in weights.items():
                seer[s] = min(1 - self.beliefs[s], remaining * w / total)
            capped = {s for s in eligible if seer[s] >= 1 - self.beliefs[s]}
            if not capped:
                break
            eligible -= capped
            remaining -= sum(seer[s] for s in capped)
        self.role_beliefs = {s: {WOLF: p, SEER: seer[s], VILLAGER: max(0.0, 1 - p - seer[s])}
                             for s, p in self.beliefs.items()}

    def vote(self, memory, assessment, candidates, standard):
        strongest = max(candidates, key=lambda s: (self.beliefs[s], memory.tiebreak(s)))
        heat = village_vote_support(memory, assessment)
        popular = max(candidates, key=lambda s: (heat.get(s, 0),
                                                  self.beliefs[s], memory.tiebreak(s)))
        if standard == strongest == popular:
            return standard
        if self.choice is None:
            talk = assessment.talk
            if talk.manipulators or talk.fishers or len(talk.claims) > 1:
                context = "disputed"
            elif any(s != memory.my_seat for s in talk.accusations):
                context = "accusing"
            else:
                context = "quiet"
            rows = self.values.get(context, {})
            if self.exploration is not None and self.exploration.random() < 0.35:
                arm = self.exploration.choice(ARMS)
            else:
                def value(arm):
                    games, wins = rows.get(arm, (0, 0))
                    return (wins + 2) / (games + 4)
                arm = max(ARMS, key=value)
            self.choice = context, arm
        return dict(zip(ARMS, (standard, strongest, popular)))[self.choice[1]]
