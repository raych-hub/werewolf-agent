"""WerewolfAgent: the object the starter's runtime calls for every decision.

Build step 1 (skeleton and safety net). The runtime calls ``create_agent()``
once per game, in that game's own process, and then:

- ``choose_action(state, context)`` whenever a move is due (a night kill, a seer
  check, or a day vote), and
- ``choose_message(state, context)`` during each day's discussion window. The
  runtime calls it again after every new message, even after we end our turn,
  so the agent sees the whole day's discussion. Messages follow the approved
  style (messages.py) and pass ``leak_check`` before they are sent.

Both hooks catch every exception. An uncaught one stops this game's process
for about a minute while the platform's timers play for us (README, "Writing
your agent"), so a bug must cost one good decision, never the game.
"""

from __future__ import annotations

import os
import time
import traceback
from typing import Any

from altruagent import SendMessage, TERMINATE_MESSAGING, WithReasoning

from . import config, policies
from .model import VoteModel
from .messages import Speech, leak_check, plan_message, record_sent
from .scoring import assess
from .gamelog import GameLog, NullLog
from .memory import GameMemory, target_seat

# Spectators see this text next to every move (README: WithReasoning), so it
# never mentions our role, our fellow wolves or a seer result.
PUBLIC_SUMMARY = {
    "day_vote": "Vote based on the public votes, deaths and discussion.",
    "night_wolf": "Night action.",
    "night_seer": "Night action.",
}


class WerewolfAgent:
    def __init__(self, *, log: bool | None = None, pauses: bool | None = None, vote_model: VoteModel | None = None) -> None:
        self.memory = GameMemory(vote_model=vote_model if vote_model is not None else VoteModel())
        self.speech = Speech()
        if log is None:
            log = os.environ.get("WEREWOLF_LOG", "1") != "0"
        if pauses is None:  # the simulator and the tests turn the real-time waits off
            pauses = os.environ.get("WEREWOLF_PAUSES", "1") != "0"
        self._pauses = pauses
        self._log_enabled = log
        self._log: GameLog | NullLog | None = None
        self.errors: list[str] = []

    # ------------------------------------------------------------------ hooks

    def choose_action(self, state: Any, context: Any) -> Any:
        _require_werewolf(context)
        started = time.monotonic()
        legal = list(state.legal_actions)
        try:
            self.memory.update(state, context)
            pick = self._decide(legal)
            if pick not in legal:  # policies must return one of the offered actions
                raise ValueError(f"policy returned {pick!r}, which is not a legal action")
        except Exception as exc:  # noqa: BLE001 - see module docstring
            self._record_error("choose_action", exc, context)
            pick = policies.fallback_action(self.memory, legal)
        self._logger(context).write(
            "action",
            day=self.memory.day,
            sub_phase=self.memory.sub_phase,
            legal=[a.label for a in legal],
            chose=pick.label,
            target=target_seat(pick),
            seconds=round(time.monotonic() - started, 4),
            state=_loggable_state(state),
        )
        summary = PUBLIC_SUMMARY.get(self.memory.sub_phase or "", "Decision based on the public record.")
        return WithReasoning(pick, summary)

    def choose_message(self, state: Any, context: Any) -> Any:
        _require_werewolf(context)
        blocked = None
        paused = 0.0
        try:
            self.memory.update(state, context)
            decision = TERMINATE_MESSAGING
            if not self.memory.eliminated:
                assessment = assess(self.memory)
                draft = plan_message(self.memory, assessment, self.speech)
                if draft is not None and draft.kind == "listen" and self._pauses and _seconds_to_spare(state) < draft.pause:
                    draft = None  # too close to the end of the window to wait and still be heard
                if draft is None:
                    self.speech.ended = True  # every later call this day ends the turn too
                else:
                    blocked = leak_check(self.memory, assessment, draft)
                    if blocked is None:
                        if draft.pause > 0 and self._pauses:
                            paused = max(0.0, min(draft.pause, _seconds_to_spare(state)))
                            time.sleep(paused)  # the table keeps talking; we see it on our next call
                        record_sent(self.memory, self.speech, draft)
                        decision = SendMessage(draft.text, None if draft.to is None else [draft.to])
        except Exception as exc:  # noqa: BLE001 - see module docstring
            self._record_error("choose_message", exc, context)
            decision = TERMINATE_MESSAGING
        if decision is TERMINATE_MESSAGING:
            self.speech.ended = True
        self._logger(context).write(
            "message",
            day=self.memory.day,
            new_messages=[
                {"seq": m.index, "sender": m.sender, "to": m.recipients, "text": m.content}
                for m in (getattr(state, "new_messages", None) or [])
            ],
            sent=None if decision is TERMINATE_MESSAGING else {"text": decision.content, "to": decision.recipients},
            blocked=blocked,
            paused=paused,
            state=_loggable_state(state),  # full state, so real games can become test fixtures
        )
        return decision

    # -------------------------------------------------------------- internals

    def _decide(self, legal: list) -> Any:
        sub_phase = self.memory.sub_phase
        if sub_phase == "night_wolf":
            return policies.choose_kill(self.memory, legal, plan=self.speech.kill_plan)
        if sub_phase == "night_seer":
            return policies.choose_check(self.memory, legal)
        said = self.speech.public_target if self.speech.day == self.memory.day else None
        return policies.choose_vote(self.memory, legal, said=said)

    def _logger(self, context: Any) -> GameLog | NullLog:
        if self._log is None:
            if self._log_enabled:
                self._log = GameLog(getattr(context, "session_id", None), getattr(context, "seat_position", None))
            else:
                self._log = NullLog()
        return self._log

    def _record_error(self, where: str, exc: Exception, context: Any) -> None:
        text = f"{where}: {exc!r}"
        self.errors.append(text)
        self._logger(context).write("error", where=where, error=repr(exc), trace=traceback.format_exc(limit=5))


def _require_werewolf(context: Any) -> None:
    """This agent only plays Werewolf. A Pokémon game reaching it is a setup
    mistake (run the Pokémon agent in its own process), so say so loudly."""
    game_type = getattr(context, "game_type", None)
    if game_type and game_type != config.GAME_TYPE:
        raise RuntimeError(
            f"This is the Werewolf agent, but it was given a {game_type!r} game. "
            "Run your Pokémon agent for Pokémon games, in its own process."
        )


def _seconds_to_spare(state: Any) -> float:
    """How long we can wait before speaking and still be heard: the window's time left minus a safety margin.
    Unknown time left (an older server) allows the full pause."""
    left = (getattr(state, "raw", None) or {}).get("messaging_seconds_left")
    if not isinstance(left, (int, float)):
        return float("inf")
    return float(left) - config.PAUSE_MARGIN_SECONDS


def _loggable_state(state: Any) -> dict:
    raw = dict(getattr(state, "raw", None) or {})
    raw.pop("legal_actions", None)  # logged separately as labels
    return {"phase": getattr(state, "phase", None), "observation": getattr(state, "observation", ""), "raw": raw}
