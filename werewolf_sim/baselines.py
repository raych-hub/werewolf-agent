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


def safety_net() -> SafetyNetAgent:
    return SafetyNetAgent()
