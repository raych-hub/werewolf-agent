"""Reference agents for A/B comparisons in the simulator.

    python -m werewolf_sim --agent werewolf_sim.baselines:safety_net --agent agent.werewolf
"""

from __future__ import annotations

from agent.werewolf import policies
from agent.werewolf.player import WerewolfAgent


class SafetyNetAgent(WerewolfAgent):
    """Our agent with every strategy step turned off: only the step-1 fallback."""

    def _decide(self, legal: list):
        return policies.fallback_action(self.memory, legal)

    def choose_message(self, state, context):
        from altruagent import TERMINATE_MESSAGING

        self.memory.update(state, context)
        return TERMINATE_MESSAGING


def safety_net() -> SafetyNetAgent:
    return SafetyNetAgent()


class SilentAgent(WerewolfAgent):
    """Our full strategy (steps 3-6) but no discussion messages: ends every
    discussion turn at once. Used to measure what step 7's messages add."""

    def choose_message(self, state, context):
        from altruagent import TERMINATE_MESSAGING

        self.memory.update(state, context)
        return TERMINATE_MESSAGING


def silent() -> SilentAgent:
    return SilentAgent()
