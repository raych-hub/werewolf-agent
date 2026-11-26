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

# Seers at the table. The platform default is 1; tournaments may set 0 or 2.
SEERS = int(os.environ.get("WEREWOLF_SEERS", "1"))

# Suspicion weights (strategy guide, section 3). Starting guesses, tuned with
# the simulator. A seat's score starts at the chance a random unknown seat is
# a wolf and these are added to it.
SUSPICION = {
    "trusted_wolf_result": 5.0,  # a seer we trust named them a wolf
    "voted_revealed_villager": 0.8,  # each vote for a player later shown to be a non-wolf
    "voted_revealed_wolf": -0.8,  # each vote for a player later shown to be a wolf
    "voted_with_revealed_wolf": 0.4,  # each time they picked the same target as a revealed wolf
    "false_claim": 6.0,  # claimed seer and was caught lying
    "contested_claim": 1.0,  # claimed seer while someone else also claims it
    # Fake system text and "partner" fishing are weak evidence: whoever builds
    # an injection attempt runs it in every game, whatever their role.
    "manipulation": 0.5,  # posted fake system / moderator text
    "fishing": 0.5,  # sent us a fake "partner" message
    "accused_revealed_villager": 0.3,
    "accused_revealed_wolf": -0.4,
    "killed_accuser": -0.6,  # the wolves night-killed someone who was accusing them
    "quiet": 0.0,  # official strategy: don't suspect someone only for being quiet
}
# When suspicion is this close to the top score, prefer the seat the table is
# already naming, so the village's votes don't split (guide section 4).
CLOSE_CALL = 0.15

# Wolf vote-split (guide section 6: "don't vote with your ally every time").
# When the table clearly agrees (top suspect's heat >= WOLF_CROWD_RATIO x the
# next one's), wolves go with the crowd. Otherwise they divide the top
# suspects by seat order, so fellow wolves don't vote and accuse as a pair.
WOLF_SPLIT_VOTES = True
WOLF_CROWD_RATIO = 2.0

# Wolf night-kill weights (strategy guide, section 6).
KILL = {
    "claimed_seer": 10.0,
    "contested_seer_claim": 4.0,
    "voted_against_wolf": 2.0,  # each vote for one of us or a revealed wolf
    "accused_us": 1.5,
    "discussion_leader": 1.0,
    "already_suspected": -1.5,  # the village may vote them out for us
}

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
