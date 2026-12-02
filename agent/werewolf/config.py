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
    # A night-kill victim had accused this seat: wolves silence the people who accuse them, so the
    # accused seat is more suspicious (this was -0.6, which pointed the wrong way).
    "killed_accuser": 1.0,
    # Accusing (or voting for) a seat that a credible or confirmed seer cleared. A wolf has no way to know the
    # seat is innocent, but a villager who heard the claim does, so this is weak-to-medium evidence. Added once
    # per cleared seat the player accused.
    "accused_cleared_villager": 0.6,
    # A lone, uncontested seer claim is probably real (a villager who fakes it gets killed), so the players who
    # push the table to eliminate that claimant lean wolf. The first to do it counts fully; later ones mostly
    # follow the crowd, which a self-preserving villager also does. Only with VILLAGE_PUNISH_CLAIM_ATTACKS.
    "attacked_lone_claimant": 0.8,
    "followed_attack_on_lone_claimant": 0.3,
    "quiet": 0.0,  # official strategy: don't suspect someone only for being quiet
}
# When suspicion is this close to the top score, prefer the seat the table is
# already naming, so the village's votes don't split (guide section 4).
CLOSE_CALL = 0.15

# Bandwagon discount. When more than BANDWAGON_SHARE of the day's voters picked the same target, voting
# for that target says little about a voter (most of the table did, usually villagers who were misled), so
# the "voted for a revealed villager" weight (and, if BANDWAGON_ALSO_WOLF_VOTES, the exonerating "voted
# for a revealed wolf" weight) is multiplied by BANDWAGON_DISCOUNT. 1.0 switches the discount off.
BANDWAGON_SHARE = 0.65
BANDWAGON_DISCOUNT = 0.25
BANDWAGON_ALSO_WOLF_VOTES = True
# What a wolf may cite as a fact in a message: a vote only counts when at most this many players cast it. A class
# game has at most 3 wolves, so if 4 or more voted for the same villager, at least one of them was a villager and
# the vote proves nothing about any single voter. (A table where most of the votes went one way is also out.)
FACT_MAX_VOTERS = 3
# Villagers and the seer follow the same rule. Before, a villager could open with "On day 1 they voted for Player0,
# who was a villager" when 5 of 7 had voted that way; in practice (Nov 29, game 395f94ed) that pushed a vote onto a
# villager and split a 5-player day into a tie, which lost the game. Without such a fact a villager names nobody.
VILLAGE_FACTS_DISTINGUISH = True
# Inside a seer claim, a seat named after a guessing word ("so I suspect Player5 as the wolf") is the claimant's
# guess, not a check result. Medium agents phrase their checks that way; reading the guess as a result made us vote
# out villagers and call a real seer's claim false (games 7ce84b9b, 395f94ed).
SEER_GUESS_IS_NOT_A_RESULT = True
# Our fixed lines (day-1 opening, listening, plain defence, "no clear read", counter) came out word for word in
# every game, and a Strong agent quoted our opening back at us (practice, Nov 29). ON: each line has a few short
# wordings, picked per game and day from the session id, so every wolf and villager still sounds alike. OFF: the
# original wording.
VARY_LINES = True
# How our seer words a claim. ON: like the reference seers, "I am the Seer: I investigated Player1, and Player1 is a
# WOLF. I vote for Player1." In practice (Nov 29-30, Medium) a reference seer's claim in that form drew 5 of 6 votes,
# while ours ("I'm the seer. Check 1: Player1 WOLF. Vote Player1.") drew 1-2 and our seer was voted out as "quiet".
# It keeps "Seer" and "PlayerN is a WOLF", the patterns rule-based bots look for. OFF: the old "Check 1:" list.
SEER_CLAIM_NATURAL = True

# Seer claim timing. A seer who only has results on dead seats, or who cleared nobody under attack, gains
# nothing by claiming and is usually killed the next night. Besides the emergency triggers (found a wolf,
# a rival claim, a tight margin, about to be voted out), the seer claims early only when someone accuses a
# living seat she has cleared; otherwise she waits until SEER_DEFAULT_CLAIM_DAY.
SEER_WAIT_UNTIL_DAY3 = True
SEER_DEFAULT_CLAIM_DAY = 3
SEER_CLEARED_ACCUSED_HEAT = 1.0  # today's heat on a cleared seat that counts as "being accused"

# Abstaining. A non-wolf with no real evidence abstains instead of voting for whoever sorts first, as long
# as the village can afford it: margin (living villagers - living wolves) at least ABSTAIN_MIN_MARGIN and at
# most ABSTAIN_MAX_STREAK no-elimination days just before (three in a row lose).
ABSTAIN_NO_EVIDENCE = True
ABSTAIN_MIN_MARGIN = 3
ABSTAIN_MAX_STREAK = 1
NO_EVIDENCE_SPREAD = 0.05  # candidates whose suspicion differs by less than this are "equally suspect"
NO_EVIDENCE_HEAT = 1.0  # a seat with at least this much accusation today counts as evidence
# Before any vote or death, every accusation is a guess ("they're quiet"). On that first day talk alone is not
# evidence: a villager abstains and says so, unless a trusted seer result names a wolf.
DAY1_TALK_IS_NOT_EVIDENCE = True
# Abstaining on the first day (before any vote or death). OFF: in Strong practice games on AltruAgent (Nov 28),
# every time we opened with "I'll abstain... I suggest everyone does the same", a reference agent called it a
# wolf's stall and voted for us; we were voted out on day 1 as a villager and as the seer. LLM tables expect
# villagers to vote from day 1. With this off, non-wolves vote on day 1 and never say they will abstain;
# abstaining with no evidence on later days is unchanged (ABSTAIN_NO_EVIDENCE).
ABSTAIN_ON_DAY1 = False

# Speak second (every role; for wolves it applies to the day-1 opening line, since from day 2 they have their own
# timing). Our rules answer in milliseconds, so in every practice game we opened the
# day's discussion, and our opening line read as someone steering the table ("they keep directing the
# conversation"); against Strong agents we were often the night-1 kill. With this on, when nobody else has spoken
# yet, we wait SPEAK_SECOND_PAUSE seconds before our opening line, so the reference agents post first. The
# platform refuses a chat once we have ended our turn, so waiting means pausing inside our own turn.
SPEAK_SECOND = True
SPEAK_SECOND_PAUSE = 4.0
# A wolf named by a seer claim answers it at once: the claim is unproven, a wolf would fake one, and we vote the
# claimant (the one exception to WOLF_NEVER_VOTE_CLAIMANT). In practice (Nov 29) the seer named us on day 1, we
# answered "I vote on facts, not on who talks most", and were voted out on day 2, while three Medium agents had
# already called the claim unfounded.
WOLF_COUNTER_SEER_CLAIM = True
# Whether that answer also votes the claimant. Voting the seer is the tell WOLF_NEVER_VOTE_CLAIMANT avoids; with
# this off we dispute the claim, ask the table not to vote on it, and vote with the table as usual.
# OFF: in the simulator voting the claimant cost wolves about 0.10 points per wolf seat against starter bots
# (2000 games x 2 seeds), disputing without the vote about 0.07, and both were neutral against the default mix.
WOLF_COUNTER_VOTES_CLAIMANT = False
# Keep listening (every role). Before this, once we had nothing new to say we ended our turn after one message,
# so we never saw or answered later accusations: Medium agents accused us six times in one day for being
# "silent" and we said nothing. With this on, instead of ending our turn we pause LISTEN_PAUSE seconds and post
# one short line restating where we stand, which keeps our turn open so we can answer whoever accuses us.
KEEP_LISTENING = True
LISTEN_PAUSE = 8.0
# Public messages a day at most (opening line, the listening line, one answer); the platform allows 5.
MAX_PUBLIC_MESSAGES = 3
# The platform's own limit on chats per agent per window, public and private together.
PLATFORM_MAX_CHATS = 5
# Never pause into the end of the window: a chat after it closes is refused.
PAUSE_MARGIN_SECONDS = 15.0

# Never vote for a lone seer claimant nobody contradicts (the probable seer) while other seats remain.
PROTECT_LONE_SEER_CLAIMANT = True

# Wolves, day 2 and later: the public message is a real fact first, then a word-versus-vote mismatch (skipped
# when more than MISMATCH_MAX_SHARE of that day's voters did it), then the accusation the table already leads.
WOLF_CALLOUTS = True
# A wolf never votes (or publicly accuses) a seer claimant: it kills them at night instead. Voting the seer off
# in front of the table is the tell the village remembers ("the only one who voted for the seer").
WOLF_NEVER_VOTE_CLAIMANT = True
# Bus the ally: when at least WOLF_BUS_SHARE of the living non-wolves publicly accuse a fellow wolf today, that
# wolf is going out anyway, so we vote with the village (and say so) instead of standing with them.
WOLF_BUS_ALLY = True
WOLF_BUS_SHARE = 0.70
MISMATCH_MAX_SHARE = 0.40
# From day 2 a wolf sends the ally note first and speaks publicly after. OFF by default: in the simulator the
# later public message cost wolves about 0.47 points per wolf seat (identical games, 3000 seat-games per arm),
# because the table anchors on whoever accuses first. The fact / callout / copy steps are neutral either way.
WOLF_ALLY_FIRST = False
# Speak first only when a real fact or a mismatch applies; otherwise send the ally note, let the table talk, and
# copy its leading accusation. OFF by default: in the simulator this still cost wolves about 0.31 points per
# wolf seat (identical games, 1412 wolf seats), since real facts are rare early and the table anchors on the
# first accuser. ON for the tournament: against real LLM tables we want to be second, not first, and the sim's
# bots anchor on the first accuser far more than LLM agents do. Set False to go back to speaking first.
WOLF_WAIT_WITHOUT_FACT = True
WOLF_CALLOUT_STEPS = ("fact", "callout", "copy")  # which steps of the wolf opening are on (for A/B tests)

# Tie-breaks. Equal scores used to go to the lowest seat (everyone piled onto Player0 on day 1, and wolves
# named Player0 as the first kill). With RANDOM_TIEBREAKS the winner is a stable pseudo-random seat instead:
# per agent for votes and checks, and the same for every wolf at the table for kills, so wolves still agree.
RANDOM_TIEBREAKS = True

# Wolf vote-split (guide section 6: "don't vote with your ally every time").
# When the table clearly agrees (top suspect's heat >= WOLF_CROWD_RATIO x the
# next one's), wolves go with the crowd. Otherwise they divide the top
# suspects by seat order, so fellow wolves don't vote and accuse as a pair.
WOLF_SPLIT_VOTES = True
WOLF_CROWD_RATIO = 2.0

# Keep the wolf's day vote and night kill apart (practice games, Nov 30): a wolf that votes by day for the player
# it kills that night gets caught by "On day 1 they voted for Player6, who was a seer". With this on, a wolf never
# votes for a seat a wolf named privately as tonight's kill, picks its no-heat vote as a villager would (suspicion,
# not threat), and at night prefers a victim no wolf voted for. WEREWOLF_WOLF_VOTE_AWAY=0 turns it off for A/B tests.
WOLF_VOTE_AWAY_FROM_KILL = os.environ.get("WEREWOLF_WOLF_VOTE_AWAY", "1") != "0"

# Self-preserving villagers answer an accusation with a fake seer claim that names their accuser (simulator bot
# self_preserver: our wolf was named in 195 of 203 games and voted out in 179).
# DEFER: a wolf is never the first to publicly name a seat to vote for; if nobody else has named it today, the
# message becomes the plain "no read" line (our vote still follows the table). WEREWOLF_WOLF_DEFER picks the mode:
#   adaptive (default): defer only once the table has shown the self-preserving pattern, a seer claim made right
#     after the claimant was named or voted on. Simulator A/B (2000 games a table, one seed, noise about
#     +-0.07): +0.62 wolf points against self-preservers; 0.00, +0.01, -0.04 and -0.01 on the strategist, mixed,
#     starter and default tables.
#   1: always defer. +0.69 against self-preservers but -1.02 against the starter strategy, whose bots follow the
#     first accuser, so it is not the default.
#   0: never defer (the behaviour before this setting existed).
WOLF_DEFER_MODE = os.environ.get("WEREWOLF_WOLF_DEFER", "adaptive")
WOLF_DEFER_ACCUSATION = WOLF_DEFER_MODE in ("1", "adaptive")
WOLF_DEFER_ADAPTIVE = WOLF_DEFER_MODE == "adaptive"
# ANSWER_CLAIM: when a seer claim names us, the answer states the checkable fact that the claim came after the
# claimant was named or voted on (or that two claims cannot both be real), instead of the generic "unproven" line.
# OFF: the simulator's bots ignore what a message says, so its effect is unmeasured. WEREWOLF_WOLF_ANSWER_CLAIM=1
# turns it on.
WOLF_ANSWER_DEFENSIVE_CLAIM = os.environ.get("WEREWOLF_WOLF_ANSWER_CLAIM", "0") == "1"

# Village-side seer-claim handling (villagers only; both OFF until the simulator shows they help).
# PUNISH_CLAIM_ATTACKS: raise suspicion on whoever publicly attacks the one credible seer claimant (see the
# SUSPICION weights above). ACK_LONE_CLAIM: on the day a lone credible claim has no wolf result in it, our first
# villager line says we treat the claim as real unless someone contradicts it and asks who disagrees; it names no
# seat, so a table that counts every name as an accusation cannot pile onto the claimant or the cleared seat.
VILLAGE_PUNISH_CLAIM_ATTACKS = os.environ.get("WEREWOLF_VILLAGE_CLAIM_ATTACKS", "0") == "1"
ACK_LONE_CLAIM = os.environ.get("WEREWOLF_VILLAGE_ACK_CLAIM", "0") == "1"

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

# LLM reader (v3). An LLM turns other players' public messages into facts (seer claims, seer results,
# accusations, fake system text) that the patterns in listening.py missed. It only ADDS facts: every fact must
# quote the message word for word (and name the seat it is about), the patterns' reading is never changed, and an
# accusation only the LLM found counts at most LLM_ACCUSE_WEIGHT (a seer's wolf result counts 3.0). It never sees
# our role, our allies, our seer results or private messages, and nothing it returns is sent to the table.
# OFF unless WEREWOLF_LLM=1. Needs OPENAI_API_KEY (and optionally OPENAI_MODEL) in the environment or .env;
# without a key, or after LLM_MAX_FAILURES errors in a game, the agent plays exactly like v2.
LLM_READER = os.environ.get("WEREWOLF_LLM") == "1"
LLM_TIMEOUT = 6.0  # seconds per request
LLM_MAX_CALLS_PER_GAME = 40
LLM_MAX_CALLS_PER_DAY = 6  # during discussion; the read before a move may go over it (still within the game cap)
LLM_MIN_BATCH = 2  # during discussion, wait until this many messages are unread (before a move: any)
LLM_MAX_BATCH = 8  # messages per request (about 2-4 s with gpt-4o-mini)
LLM_MAX_FAILURES = 2
LLM_ACCUSE_WEIGHT = 1.0
# Optional JSON file of saved replies (simulator and evals): the same message is never paid for twice.
LLM_CACHE = os.environ.get("WEREWOLF_LLM_CACHE") or None

# LLM writer (v3). The code still decides everything: who to accuse or vote for, which facts to cite, whether to
# speak at all. The writer only rewords the line the code already chose, so it sounds like a person answering this
# conversation instead of a fixed line that repeats from game to game. Only replies and "still here" lines are
# reworded (WRITER_KINDS); seer claims, vote changes, call-outs of fake claims, abstain lines and private messages
# to allies always keep their exact wording. The writer never sees our role, our allies or private messages.
# Every rewrite is checked (llm_writer.check): it must name exactly the seats the draft names (plus the accuser),
# add no number, no role word and no fact the draft lacks, and stay within WRITER_MAX_WORDS. Anything else, a
# slow or failed request, or a leak_check failure sends the original line. OFF unless WEREWOLF_LLM_WRITER=1;
# needs OPENAI_API_KEY (and optionally OPENAI_MODEL). WEREWOLF_LLM_CACHE also saves rewrites for reruns.
LLM_WRITER = os.environ.get("WEREWOLF_LLM_WRITER") == "1"
# "counter" (a wolf answering a seer claim that names it) is left out: the line is tuned from a real loss and one
# test rewrite came out garbled. Add it to the tuple to let the writer reword it too.
WRITER_KINDS = ("reply", "defense", "listen")
WRITER_TIMEOUT = 5.0  # seconds per request; never asked when the discussion window is too close to its end
WRITER_MAX_CALLS_PER_GAME = 15
WRITER_MAX_FAILURES = 2  # errors or timeouts in one game; then the writer is off until the game ends
WRITER_MAX_WORDS = 30

# Day-1 plan (day1.py). In 44 practice games against the reference agents the table voted out Player0 on day 1 in
# 40 (63% of all day-1 votes), by their own account as a "placeholder". DAY1_FOLLOW_CROWD: with no evidence, vote the
# seat at least DAY1_CROWD_MIN other players say in public they will vote (a trusted seer result still comes first,
# and a wolf never follows a crowd onto an ally). DAY1_SEAT0_PLAN: as Player0, speak first (no SPEAK_SECOND pause)
# and say a placeholder vote on the lowest seat is no reason, naming the seat we will vote instead.
DAY1_FOLLOW_CROWD = True
DAY1_CROWD_MIN = 2
DAY1_SEAT0_PLAN = True

# Replies to accusations (accusation.py). The accuser's point is answered with facts from records other players
# cannot write (message senders, the published vote tally, revealed roles), never with anything they said.
# At most this many accusers are answered a day, one answer each.
ACCUSATION_MAX_REPLIES = 2

# Blend in on day 1 (on by default; WEREWOLF_BLEND_IN=0 turns it off). In 184 practice replays our seat drew about 1.5x
# the day-1 votes of a reference villager, and against Medium our villager was killed on night 1 72% of the time after
# 3+ day-1 messages vs 33-43% after 1-2, 69% after naming a seat vs 36%. Nearly every reference villager's day-1 line
# asks the seer to share; ours never did, and the Player0 "placeholder vote on the lowest seat" line drew 5 votes both
# times. A villager or seer (not a wolf) on day 1 says only cooperative lines that ask the seer to share and
# name no seat: no suspect, no seat-0 speech. A seer claim, a trusted wolf result and answers to accusations are kept.
# Votes are unchanged.
# Simulation (Dec 2): -0.01 to -0.05 points per villager game on every mix (we are voted out less, but the village
# lands fewer votes on wolves). Practice vs Reference bots (17 villager/seer games): village win 33% vs Medium
# (14% before) and 75% vs Strong (47% before). Turned on for the practice result; revisit with more games.
BLEND_IN_DAY1 = os.environ.get("WEREWOLF_BLEND_IN", "1") == "1"

# Experiment flags, recorded in every game log so results can be split by what was on (scripts/replay_stats.py).
EXPERIMENT_FLAGS = ("BLEND_IN_DAY1",)


def active_flags() -> list[str]:
    return [name for name in EXPERIMENT_FLAGS if globals().get(name)]
