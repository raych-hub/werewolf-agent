"""Decision policies for each Werewolf sub-phase.

Build step 1 puts only the safety-net fallback here. Steps 3-6 (suspicion,
villager vote, seer, wolf) replace ``choose_vote``/``choose_check``/
``choose_kill`` with real strategy; the fallback stays as the last resort.
"""

from __future__ import annotations

from typing import Any

from .memory import WOLF, GameMemory, target_seat


def _targets(legal_actions: list) -> list:
    return [a for a in legal_actions if target_seat(a) is not None]


def fallback_action(memory: GameMemory | None, legal_actions: list) -> Any:
    """A legal move that never raises. Never abstains by day (the official
    strategy and our guide agree a no-elimination day helps the wolves), and a
    wolf never votes for a fellow wolf."""
    try:
        targets = _targets(legal_actions)
        if memory is not None and memory.role == WOLF:
            targets = [a for a in targets if target_seat(a) not in memory.allies] or targets
        if memory is not None and memory.seer_results:
            # A seer never re-checks or votes for a seat it knows is a villager.
            unknown = [a for a in targets if memory.seer_results.get(target_seat(a)) != "villager"]
            targets = unknown or targets
        return (targets or legal_actions)[0]
    except Exception:  # noqa: BLE001 - the fallback must never fail
        return legal_actions[0]


def choose_vote(memory: GameMemory, legal_actions: list) -> Any:
    return fallback_action(memory, legal_actions)


def choose_check(memory: GameMemory, legal_actions: list) -> Any:
    return fallback_action(memory, legal_actions)


def choose_kill(memory: GameMemory, legal_actions: list) -> Any:
    return fallback_action(memory, legal_actions)
