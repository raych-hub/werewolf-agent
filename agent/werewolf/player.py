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
from dataclasses import dataclass, replace
from typing import Any

from altruagent import SendMessage, TERMINATE_MESSAGING, WithReasoning

from . import config, policies
from .messages import Speech, _accuser_of_us, leak_check, plan_message, record_sent
from .scoring import assess
from .gamelog import GameLog, NullLog
from .llm_reader import LLMReader
from .llm_writer import LLMWriter
from .memory import GameMemory, target_seat

# Spectators see this text next to every move (README: WithReasoning), so it
# never mentions our role, our fellow wolves or a seer result.
PUBLIC_SUMMARY = {
    "day_vote": "Vote based on the public votes, deaths and discussion.",
    "night_wolf": "Night action.",
    "night_seer": "Night action.",
}


class WerewolfAgent:
    def __init__(
        self, *, log: bool | None = None, pauses: bool | None = None, reader: LLMReader | None = None, writer: LLMWriter | None = None
    ) -> None:
        self.memory = GameMemory()
        self.reader = reader or LLMReader()  # off unless WEREWOLF_LLM=1 (config.LLM_READER)
        self.writer = writer or LLMWriter()  # off unless WEREWOLF_LLM_WRITER=1 (config.LLM_WRITER)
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
            self._read_with_llm(state, context, before_move=True)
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
            flags=config.active_flags(),
            state=_loggable_state(state),
        )
        summary = PUBLIC_SUMMARY.get(self.memory.sub_phase or "", "Decision based on the public record.")
        return WithReasoning(pick, summary)

    def choose_message(self, state: Any, context: Any) -> Any:
        _require_werewolf(context)
        blocked = None
        paused = 0.0
        written = None
        try:
            self.memory.update(state, context)
            decision = TERMINATE_MESSAGING
            if not self.memory.eliminated:
                self._read_with_llm(state, context, before_move=False)
                assessment = assess(self.memory)
                draft = plan_message(self.memory, assessment, self.speech)
                if draft is not None and draft.kind == "listen" and self._pauses and _seconds_to_spare(state) < draft.pause:
                    draft = None  # too close to the end of the window to wait and still be heard
                if draft is None:
                    self.speech.ended = True  # every later call this day ends the turn too
                else:
                    draft, written = self._reword(state, assessment, draft)
                    blocked = leak_check(self.memory, assessment, draft)
                    if blocked is not None and written is not None and written.used:
                        written.used, written.why = False, f"leak_check: {blocked}"
                        draft = replace(draft, text=written.original)  # the writer's line failed: send our own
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
        self._logger(context).write(
            "message",
            day=self.memory.day,
            flags=config.active_flags(),
            new_messages=[
                {"seq": m.index, "sender": m.sender, "to": m.recipients, "text": m.content}
                for m in (getattr(state, "new_messages", None) or [])
            ],
            sent=None if decision is TERMINATE_MESSAGING else {"text": decision.content, "to": decision.recipients},
            blocked=blocked,
            paused=paused,
            written=None if written is None else {"used": written.used, "why": written.why, "seconds": written.seconds, "original": written.original},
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

    def _reword(self, state: Any, assessment: Any, draft: Any) -> tuple[Any, Any]:
        """The LLM writer's wording of ``draft`` when it passes its checks (llm_writer.py), else the draft itself.
        Returns (draft to send, what the writer did or None). Never raises."""
        if not self.writer.wants(draft):
            return draft, None
        try:
            spare = _seconds_to_spare(state) - draft.pause if self._pauses else None
            if spare == float("inf"):
                spare = None
            out = self.writer.rewrite(self.memory, draft, accuser=_accuser_of_us(self.memory, self.speech), spare=spare)
        except Exception as exc:  # noqa: BLE001 - a bad rewrite must never cost the message
            self.errors.append(f"reword: {exc!r}")
            return draft, None
        info = _Reworded(out.used, out.why, out.seconds, draft.text)
        return (replace(draft, text=out.text) if out.used else draft), info

    def _read_with_llm(self, state: Any, context: Any, *, before_move: bool) -> None:
        """The LLM reader adds facts to memory.llm_facts; it never raises (llm_reader.py)."""
        if self.reader.off_reason == "switched off":
            return
        left = (getattr(state, "raw", None) or {}).get("messaging_seconds_left")
        seconds_left = float(left) if isinstance(left, (int, float)) and not before_move else None
        stats = self.reader.update(self.memory, seconds_left=seconds_left, before_move=before_move)
        if stats:
            self._logger(context).write("llm_read", day=self.memory.day, before_move=before_move, **stats)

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


@dataclass
class _Reworded:
    used: bool
    why: str
    seconds: float
    original: str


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
