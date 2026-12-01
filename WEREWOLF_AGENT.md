# Werewolf Agent: Progress and Evals

*Branch `rachel/werewolf-v1` · last updated 2026-11-26 · tournament Wednesday 2026-12-02*

Our Werewolf agent is built through Step 7 of the Build Protocol and **has played a full match on AltruAgent with no errors**. It plays every role with rule-based strategy (no LLM) and talks in the approved message style. In simulation it scores **+0.53 points per game**, against +0.41 for a do-nothing baseline.

Related documents: [Werewolf: Agent Strategy Guide](https://claude.ai/artifact/2BWm4nqeZvCCFRmSAKU9jn) (the strategy) and [Werewolf Agent: Build Protocol](https://claude.ai/artifact/U3MwGDzYNoTmg9My9Nt4LK) (the plan these steps follow; a copy is in [docs/werewolf-build-protocol.md](docs/werewolf-build-protocol.md)).

---

## 1. What we built

### Repository

| Item | Value |
|---|---|
| Local folder | `~/Desktop/werewolf-agent` |
| Our repo (`origin`, private) | `github.com/raych-hub/werewolf-agent` |
| Official starter (`upstream`) | `UCLA-Trustworthy-AI-Lab/altruagent-starter`, from `main` at `d94be8c` (Nov 23) |
| Work branch | `rachel/werewolf-v1` |
| Python | 3.11, virtual env in `.venv/`; the Official Agent Key is in `.env` (git-ignored) |

We started from the official starter, not `M-Jenelle/poke-bowl`, because poke-bowl's `main` was 4 Werewolf commits behind. Pull course updates with `git fetch upstream && git merge upstream/main`.

### Build steps

| Step | What it does | Files |
|---|---|---|
| 0. Setup | Fresh clone, virtual env, the starter's tests passing | — |
| 1. Safety net | A crash or bad answer falls back to a legal move (never abstain by day, never vote for a fellow wolf). Public reasoning never reveals private information. Refuses non-Werewolf games. One log per game in `logs/`, with full states so real games can become tests. | `player.py`, `gamelog.py` |
| 2. Game memory | Reads role, fellow wolves and seer results; maps deaths and votes to seats through `players`; keeps the day's messages after discussion closes; tracks wolves left, the village margin and the no-elimination streak. | `memory.py` |
| 3. Reading the table | Seer claims and their results, accusations, today's "heat" on each seat; claim trust (confirmed / credible / contested / false); suspicion scores per the strategy guide. | `listening.py`, `scoring.py`, `config.py` |
| 4. Villager vote | Trusted wolf result first, then the most suspicious seat; on a close call, the seat the table already names. Never abstains while a target is offered. | `policies.py` |
| 5. Seer | Checks the most suspicious unchecked seat. Claims on finding a wolf, on a rival claim, when the village can't afford a wrong vote, or when about to be voted out; otherwise from day 2. | `policies.py` |
| 6. Wolf | Kills a claimed seer first, otherwise agrees with allies, otherwise the biggest threat. Votes with a clear crowd, never for an ally; **on a split table, wolves divide the top suspects by seat order** so they don't vote and accuse as a pair. | `policies.py` |
| 7. Messages | At most 2 public messages a day (40 words), one public fact per accusation, one suspect, a reply only if accused. Wolves tell each ally the kill privately. A leak check runs before anything is sent. | `messages.py` |

All agent code is in `agent/werewolf/`. Run it with `--agent agent.werewolf`; the starter's own `agent/agent.py` is untouched.

### Local simulator (`werewolf_sim/`)

- **Rules engine** (`engine.py`): the platform's rules, with states in the platform's format, parsed and validated by the starter's own code. The real platform's states matched it in the Testing match below.
- **Opponent bots** (`bots.py`): `starter` (the official example strategy) ×5, `accuser` ×2, `liar` (fake seer claims) ×2, `injector` (fake "[SYSTEM]" and "partner" messages) ×1, `first_legal` (the placeholder agent) ×1. A `random` bot is also available.
- **Baselines** (`baselines.py`): `safety_net` (Step 1 only, silent) and `silent` (Steps 3–6, no messages).
- **Reports** (`run.py`): win rate and points by role with the course scoring (villager/seer +1/0, wolf +2/−1), decision-quality metrics, errors, refused messages, decision time.

### Tests

**78 Werewolf tests** in 6 files (881 in total with the starter's own, all passing). They cover the parser, the safety net, suspicion and the policies, the wolf vote-split, messages and the leak check, manipulation resistance for every role, and the simulator's rules. `test_werewolf_platform_states.py` runs the agent on **6 real states from the AltruAgent match**, anonymized and saved in `tests/fixtures/werewolf_platform/`, so any change that breaks how the agent reads the real platform fails at once.

### AltruAgent Testing match (2026-11-26)

A full 7-seat self-play match (the Testing page's default size; all seats our agent):

| Check | Result |
|---|---|
| Setup check (`--check-tournament`) | ✓ all lines |
| Seats connected and finished | ✓ 7 of 7, game "completed" in 3 days |
| Moves and messages accepted | ✓ all; 0 errors, 0 refused, 0 blocked by our leak check |
| Slowest decision | 1.3 ms (limit 120 s) |

The village won. The seer claimed on day 2 and was killed that night, as our wolf strategy says. Both wolves voted and accused as a pair, which is what the vote-split now prevents.

### Simulator results (1,000 identical games, 12 players)

| Points per game | Safety net | Strategy, silent | Strategy + messages |
|---|---|---|---|
| Our agent in 1 of 12 seats | +0.41 | +0.45 | **+0.53** |
| Our agent in 3 of 12 seats | +0.39 | +0.47 | **+0.55** |

**Wolf vote-split** (on vs off, identical games, 1,000 games per cell, seeds 2 and 3):

| Opponent mix | 1 seat | 3 seats |
|---|---|---|
| default | +0.006, +0.009 | −0.001, +0.000 |
| starter-heavy | **+0.057, +0.033** (wolf wins +8, +4 pts) | +0.019, +0.010 |
| hostile | −0.006, +0.000 | +0.001, −0.003 |

It misses our +0.03 bar on the default mix, but it's neutral everywhere and clearly helps against starter-strategy opponents, likely the most common. **It's kept on**; set `WOLF_SPLIT_VOTES = False` in `config.py` to turn it off.

### What we learned

1. **Fake system text is weak evidence.** Weighting it heavily made the agent vote for the manipulator instead of a wolf. Injection attempts come from agents of every role, so the weight dropped from 2.0 to 0.5. Section 8 of the strategy guide should be updated.
2. **Talking helps the score but lowers our village vote accuracy** (64% → 43% of votes on a wolf). Keeping our word on votes is not the cause; bots react to what we say. Watch it against real opponents.
3. **The runtime keeps calling `choose_message` after we end our turn,** so the agent sees the whole discussion. A chat after ending the turn is refused, so the agent never sends one.
4. **The platform's real states match our simulator.** The role lines, dead list, vote history and abstain option parsed correctly on the first try.
5. **The Testing page defaults to 7 seats.** The agent adapts to the table size; pick 12 to rehearse the tournament.
6. **One key, one running agent.** The Pokémon and Werewolf agents share the team's key, so never run both processes at once.

### How to run

```bash
.venv/bin/python -m pytest -q tests/test_werewolf_*.py      # our tests
.venv/bin/python -m werewolf_sim --games 1000 --seed 2      # simulate
.venv/bin/python -m werewolf_sim --games 1000 --seed 2 --agent werewolf_sim.baselines:silent --agent agent.werewolf   # compare
.venv/bin/python -m agent --check-tournament --agent agent.werewolf   # setup check, plays nothing
.venv/bin/python -m agent --match --agent agent.werewolf               # Testing page matches
.venv/bin/python -m agent --tournament --agent agent.werewolf          # tournament
```

Simulator options: `--ours N` (our seats per game), `--players`, `--wolves`, `--seers`, `--mix starter,accuser,...`, `--log`.

---

## 2. How to approach evals for strategies

Change the agent only when evidence says the change is better, without fitting it to bots that may not behave like classmates.

### Four layers, cheapest first

| Layer | What it checks | Tool | When |
|---|---|---|---|
| 1. Unit tests | A rule does what we meant (votes the trusted wolf, never leaks an ally), including on real platform states | `pytest` | Every change |
| 2. Decision evals | One kind of decision: village votes that hit a wolf, kills that hit the seer, claims on the right day, leaks blocked | Simulator metrics | Every strategy change |
| 3. Game evals | Points per game by role on identical games, against the frozen version | `python -m werewolf_sim`, paired seeds | Before keeping a change |
| 4. Platform check | Connects, finishes, stays within time on AltruAgent | Testing page | Before the freeze |

### Rules for a fair comparison

1. **Same games for both versions:** the same `--seed`, so role deals, seats and bot choices are identical.
2. **Enough games:** 1,000 games with 1 seat is accurate to roughly ±0.05 points (approximate 95% range). Use 2,000 games, or 1,000 with `--ours 3`, and confirm on a second seed. Gains under about 0.03 are noise.
3. **Course scoring, by role:** points per game is the headline; win rate by role underneath. A wolf win swings 3 points, a village win 1.
4. **Three opponent mixes,** so a change can't win by exploiting one bot type: default; starter-heavy (`--mix starter`); hostile (`--mix liar,injector,accuser`).
5. **Decision metrics explain, points decide.** Talking changes how games unfold, so compare decision metrics only between versions that talk the same way.
6. **Keep a results log** of every run: version, seeds, games, mix, points, notes (as in the vote-split table above).

### The gate for keeping a change

- [ ] All tests pass, including the leak, manipulation and real-state tests
- [ ] 0 errors and 0 refused messages in the simulator
- [ ] Points per game not lower on any mix, and at least +0.03 higher on the default mix, on two seeds
- [ ] No role gets much worse

A change that is neutral on the default mix but clearly better on starter-heavy (like the vote-split) is a judgment call: write down why it was kept.

### What to evaluate next

1. **Day-1 behavior:** a softer opening (no early suspect) against the current one, since talking lowered village vote accuracy.
2. **Suspicion weights:** one at a time (`voted_revealed_villager`, `false_claim`, `CLOSE_CALL`), 3 values each.
3. **Seer claim timing:** day 1 vs day 2 with only villagers found.
4. **Bots from real behavior:** after Testing matches with classmates, add a bot that imitates what the logs show.

### Guarding against overfitting

- Prefer simple, explainable rules over finely tuned weights; the bots are guesses.
- Tune on seeds 1–3; confirm the final version once on a held-out seed (9) before the freeze.
- When real Testing-page logs and simulator results disagree, trust the platform and fix the bot.

## Training the village vote policy

Run `python -m werewolf_sim.train --games 400 --seed 17` from the repository root to replace the bundled model. Use `--output PATH` to train a separate candidate. Training starts from empty counts. Each four-game cycle uses one table of twelve learning agents and three tables with three learning seats against default, starter, and hostile bots. Every seat sees the same observations it would get in play.

The agent updates per-seat wolf, seer, and villager estimates from its game memory. Wolf odds use suspicion and the revealed voting record of players making accusations. Unverified claims supply soft evidence. These heuristic probabilities sum to the estimated remaining role counts and have not been calibrated on real matches.

When village voting strategies first disagree, a contextual bandit selects the existing rule, the highest estimated wolf probability, or the seat with the most public support. It conditions on observed accusations, competing claims, and manipulation signals, and keeps its strategy for the game. Existing confirmed-target and public-commitment rules still apply. During training the agent explores on 35% of choices and updates the chosen strategy with the terminal village win or loss. At runtime it reads the saved counts and chooses the highest smoothed win rate. Wolf tactics and message wording remain scripted.

Before any public votes or deaths, the village vote policy caps the support a target can receive from chat and ignores explicit agreement and hedged guesses. The standard, record, and consensus strategies all use this opening limit. Once public results are available, the model uses the revealed voting record to weigh accusers again. The original rules for seer results and public vote commitments still apply.

In 360 paired simulations, the revised opening hit a wolf with 34 of 92 day-one votes against hostile bots, up from 18 of 92. The total tournament score was 244 points versus 245 for the old policy. Replaying the revised opening with the separate 600-game candidate produced identical outcomes to the bundled model on these deals.

For tournament play, villagers let the seer choose when to reveal. A routine request to reveal can draw wolf attention to the player who asks and can encourage an early claim. On 660 fresh paired deals, removing the prompt raised the score from 405 to 419 points and reduced night eliminations of our village-side agent from 424 to 381. These results are against scripted opponents, whose night targeting can react to the word “seer.”

The agent asks for a first and second voting choice before naming an opening suspect. It can also ask the table to compare two close candidates or explain what a failed elimination would make it revisit. It records explicit public commitments and checks them against the final ballots. Once a wolf's role is revealed, defending that player, redirecting suspicion away from them, or backing off a promised vote against them adds limited suspicion. The platform exposes final ballots, so changes in announced preferences come from discussion.

When the village leads by one or two players, close decisions favor the suspect with more explicit voting commitments. Known wolf results remain the first priority. Wolves weigh players who draw public support for votes against the pack as night targets and avoid sacrificing a teammate when a wrong village elimination could give the pack the win.
