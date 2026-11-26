"""Settings for the Werewolf agent, kept in one place so they are easy to tune.

Defaults follow the platform's Werewolf guide (`<control_plane>/skill/werewolf`)
and our course tournament (one 12-player table: 3 wolves, 1 seer, 8 villagers).
Organizers can change the table, so the agent reads the table size from each
game and uses these only where the game does not say.
"""

from __future__ import annotations

import os

GAME_TYPE = "werewolf"

# Discussion limits from the platform guide (section 8). Our own message style
# stays below them: at most 2 messages a day, 40 words each.
PLATFORM_MAX_MESSAGES_PER_WINDOW = 5
PLATFORM_MAX_WORDS = 50
OUR_MAX_MESSAGES_PER_DAY = 2
OUR_MAX_WORDS = 40

# Where per-game decision logs go (one JSON-lines file per game and seat).
LOG_DIR = os.environ.get("WEREWOLF_LOG_DIR", "logs")


def default_wolf_count(table_size: int) -> int:
    """Wolves at a table of this size, unless WEREWOLF_WOLVES overrides it.

    Platform defaults: 2 wolves up to 11 players, 3 for 12-15, 4 for 16.
    """
    override = os.environ.get("WEREWOLF_WOLVES")
    if override and override.isdigit():
        return int(override)
    if table_size >= 16:
        return 4
    if table_size >= 12:
        return 3
    return 2
