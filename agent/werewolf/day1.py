"""The day-1 plan (v3).

In 44 practice games against the Strong and Medium reference agents (Nov 28-30) the table voted out Player0 on day 1
in 40: 195 of 308 day-1 votes went to Player0, and the agents say why in chat ("I have no info; I'll vote Player0 as
a placeholder"). Whatever we do on day 1, that vote decides who goes, so two things follow:

1. Not Player0: our own day-1 vote can't change the result, and a different seat than the crowd's only makes us the
   odd one out (a word-versus-vote mismatch is what we call out in others). With no evidence, and at least
   DAY1_CROWD_MIN other players saying in public that they will vote the same seat, we vote that seat too.
   A trusted seer result still comes first (policies.village_vote_target), and a wolf never joins a crowd on an ally.
2. Player0: all 9 of our logs as Player0 end on day 1. Waiting a few seconds before our first line (SPEAK_SECOND)
   let the placeholder votes pile up before we said anything. As Player0 we speak first, say that a placeholder vote
   on the lowest seat is no reason, and name another seat we will vote unless someone gives a real reason.

The pattern comes from the reference agents; other agents may not vote Player0. Rule 1 only follows what the table
actually says it will do, and rule 2 costs one line.
"""

from __future__ import annotations

from collections import Counter

from . import config
from .listening import _norm, _voted_seats
from .memory import GameMemory


def is_first_day(memory: GameMemory) -> bool:
    return not memory.votes and not memory.deaths


def stated_votes(memory: GameMemory) -> Counter:
    """Seat -> how many other players said in public today that they will vote for it. A hedged "I'll vote Player0
    as a placeholder" counts in full: for predicting the table it is as good as any other vote."""
    latest: dict[int, set[int]] = {}
    for msg in memory.messages:
        if msg.day != memory.day or msg.recipients or msg.sender == memory.my_seat:
            continue
        seats = _voted_seats(_norm(msg.content)) - {msg.sender}
        if seats:
            latest[msg.sender] = seats  # a player's latest statement is the one that counts
    count: Counter = Counter()
    for seats in latest.values():
        count.update(seats)
    return count


def crowd_target(memory: GameMemory, seats: list[int]) -> int | None:
    """The seat among ``seats`` that most other players say they will vote for on day 1, when at least
    DAY1_CROWD_MIN say so and no other seat has as many. None on any other day, or when there is no clear crowd."""
    if not config.DAY1_FOLLOW_CROWD or not is_first_day(memory):
        return None
    votes = stated_votes(memory)
    ranked = sorted(((votes[s], s) for s in seats if votes.get(s)), reverse=True)
    if not ranked or ranked[0][0] < config.DAY1_CROWD_MIN:
        return None
    if len(ranked) > 1 and ranked[1][0] == ranked[0][0]:
        return None  # a split table: no crowd to follow
    return ranked[0][1]


def seat0_plan(memory: GameMemory) -> bool:
    """We are Player0 on day 1, before any vote: the seat the reference agents default to."""
    return config.DAY1_SEAT0_PLAN and memory.my_seat == 0 and is_first_day(memory)


def alternative_target(memory: GameMemory) -> int | None:
    """The seat we name instead of the placeholder: a stable pseudo-random living seat, never an ally and never a
    seat our own seer check cleared (the seer looks once before day 1)."""
    seats = [
        s for s in sorted(memory.alive)
        if s != memory.my_seat and s not in memory.allies and memory.seer_results.get(s) != "villager"
    ]
    return max(seats, key=memory.tiebreak) if seats else None
