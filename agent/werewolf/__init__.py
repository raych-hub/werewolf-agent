"""Our Werewolf agent. Run it with:

    python -m agent --match --agent agent.werewolf
    python -m agent --tournament --agent agent.werewolf

It plays Werewolf only; run the Pokémon agent in its own process.
"""

from .player import WerewolfAgent


def create_agent() -> WerewolfAgent:
    return WerewolfAgent()
