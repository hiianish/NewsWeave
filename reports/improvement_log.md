# Improvement Log

_Written by NewsWeave. Solved counts, reward, state diffs and hashes are computed by code; diagnosis, hypothesis and expected effect are the meta-improver's text._

Reward per round = `band_hits - band_excess` (max 3; every persona outside the 5-6 band lowers it).

| Round | News date | Solved (sports / ent / CA) | Reward | Band hits | Excess | State |
|---|---|---|---|---|---|---|
| 1 | 2026-12-21 | 8 / 6 / 6 | 0 | 2 | 2 | v0 -> v1 |
| 2 | 2026-12-22 | 7 / 7 / 7 | -3 | 0 | 3 | v1 -> v2 |
| 3 | 2026-12-23 | 4 / 5 / 5 | 1 | 2 | 1 | v2 -> v3 |
| 4 | 2026-12-24 | 7 / 6 / 8 | -2 | 1 | 3 | v3 -> v4 |
| 5 | 2026-12-28 | 5 / 7 / 5 | 1 | 2 | 1 | v4 -> v5 |

## Round 1 — 2026-12-21 — puzzle `round-1` — state v0 -> v1

| Persona | Solved | Target | Result | Attempts | Gave up |
|---|---|---|---|---|---|
| sports_fan | 8 | 5-6 | too easy (+2) | 8 | False |
| entertainment_fan | 6 | 5-6 | in band | 8 | False |
| current_affairs_fan | 6 | 5-6 | in band | 8 | False |

- **Reward:** 0 (band_hits 2, band_excess 2)
- **Diagnosis:** Round 1 reward 0. sports_fan solved 8/8 (excess 2); entertainment_fan and current_affairs_fan solved 6/8 (in band). The pattern is leak-driven, not support-driven: 4 of 8 words (ANGLO, ROBERTO, AARDMAN, PELLOW) were in_headline=true free solves, and reveal_assisted_solves was 13 with non_specialist_body_solves=4. Both body words outside sports_fan's specialty — LABOUR (current_affairs) and OPENAI (entertainment) — were solved by ALL personas, including non-specialists who guessed from generic 'party of...' and 'company whose models...' giveaways and from crossing letters cascading off the four free headline solves. So sports_fan reached its 6 supported words plus 2 leaked words = 8, while entertainment_fan and current_affairs_fan each reached their 5 supported words plus 1 leak = 6. The supported mix itself (sports 6, entertainment 5, current_affairs 5) is already in band if the leaks are removed; body_basis_target should not be changed.
- **Hypothesis:** Eliminating the free-solve cascade and the generic body-clue giveaways will strip sports_fan's two leaked solves and the two non-specialist leaks for the others, moving all three personas to their supported levels (6/5/5) without changing the topic/body mix. Specifically: raising literal_headline_penalty (0.15->0.30) and lowering salience (0.35->0.20, keeping weights summed to 1.0) selects headline-basis words whose answers are not literally printed in the headline, so direct free solves and the resulting crossing-letter cascade shrink. Raising paraphrase to 'high' plus clue_writer guidance and a lesson against body clues recoverable from generic party/company/category/encyclopedic associations makes body-basis clues hinge on body-only specifics. On a different news day, the supported structure stays 6/5/5, leaks stay suppressed, and reward should rise toward 3.
- **Changes applied:**
  - `guidance.clue_writer`: "" -> "Write clues so body-basis answers are recoverable only from a specific fact in the article body: a unique name, numb...
  - `lessons`: [] -> ["Body clues must hinge on a body-only specific (unique name, number, quote or event); never make the answer recovera...
  - `policy.clue_style.paraphrase`: "medium" -> "high"
  - `policy.selection_weights.literal_headline_penalty`: 0.15 -> 0.3
  - `policy.selection_weights.salience`: 0.35 -> 0.2
- **Expected effect:** sports_fan: drops from 8 to about 6: the two leaked non-specialty body words (LABOUR, OPENAI giveaways) stop being solvable from reveals/general knowledge, while its 4 headline-basis and 2 sports body words remain supported.; entertainment_fan: stays in band at about 5-6: its 5 supported words are unchanged, but its leaked current_affairs body solve (LABOUR) is removed, offset by reduced cascade risk.; current_affairs_fan: stays in band at about 5-6: its 5 supported words are unchanged, but its leaked entertainment body solve (OPENAI) is removed, offset by reduced cascade risk.
- **State hash:** `v0 f627ebc0fb9c...` -> `v1 4da5d1039d0a...`

## Round 2 — 2026-12-22 — puzzle `round-2` — state v1 -> v2

| Persona | Solved | Target | Result | Attempts | Gave up |
|---|---|---|---|---|---|
| sports_fan | 7 | 5-6 | too easy (+1) | 8 | False |
| entertainment_fan | 7 | 5-6 | too easy (+1) | 8 | False |
| current_affairs_fan | 7 | 5-6 | too easy (+1) | 8 | False |

- **Reward:** -3 (band_hits 0, band_excess 3)
- **Diagnosis:** Round 2 reward -3: all three personas solved 7/8 because 4 headline-basis words were in_headline free solves (JONES, JOHNSON, HARRY, JANSEN) and body clues still leaked to non-specialists (6 non_specialist_body_solves, 11 reveal_assisted_solves). Specifically, ALIENS, ASHES and ARSENAL were solved by personas without body access, mostly from famous cast/film, national-team or club references plus revealed letters. The current body targets also left 4 universally supported headline-basis words in play, keeping supported counts at 5-6 for every persona.
- **Hypothesis:** Setting every topic's body_basis_target equal to its topic_target removes all universally supported headline-basis words, leaving each persona supported only on its own specialty topic (sports 3, entertainment 3, current_affairs 2). That forces 2-3 non-specialty solves per persona. The candidate-miner guidance and new lesson target the observed leak source: body facts built around famous films, cast lists, national teams or big clubs. This should cut non-specialist body solves toward chance/crossing-letter level rather than general-knowledge recall, pulling all three personas from 7/8 into the 5-6 band without making the puzzle unfairly obscure.
- **Changes applied:**
  - `guidance.candidate_miner`: "" -> "For body-basis candidates, prefer article-only details—an odd statistic, minor quote, local name or small event—that...
  - `lessons`: ["Body clues must hinge on a body-only specific (unique name, number, quote or event); never make the answer recovera... -> ["Body clues must hinge on a body-only specific (unique name, number, quote or event); never make the answer recovera...
  - `policy.body_basis_target.current_affairs`: 1 -> 2
  - `policy.body_basis_target.entertainment`: 1 -> 3
  - `policy.body_basis_target.sports`: 2 -> 3
- **Expected effect:** sports_fan: Supported words drop from 6 to 3; with only about one non-specialist body leak previously, expect roughly 5-6 solved as crossings and article-only clues supply 2-3 more.; entertainment_fan: Supported words drop from 5 to 3; guidance against famous film/cast facts should reduce ALIENS-style leaks, leaving about 5-6 solved.; current_affairs_fan: Supported words drop from 5 to 2, but this persona leaked most body words (3/3); hardened miner/clue guidance should cut unsupported solves enough to land around 5-6 rather than 7-8.
- **State hash:** `v1 4da5d1039d0a...` -> `v2 b798990bddad...`

## Round 3 — 2026-12-23 — puzzle `round-3` — state v2 -> v3

| Persona | Solved | Target | Result | Attempts | Gave up |
|---|---|---|---|---|---|
| sports_fan | 4 | 5-6 | too hard (-1) | 7 | True |
| entertainment_fan | 5 | 5-6 | in band | 8 | False |
| current_affairs_fan | 5 | 5-6 | in band | 8 | False |

- **Reward:** 1 (band_hits 2, band_excess 1)
- **Diagnosis:** Meta-improver could not produce a valid patch; no changes were applied. Last policy error: no-op patch rejected: sports_fan ended outside the 5-6 band; propose 1-3 concrete changes
- **Changes applied:**
  - No changes applied (fallback no-op).
- **State hash:** `v2 b798990bddad...` -> `v3 ffd5409d4979...`

## Round 4 — 2026-12-24 — puzzle `round-4` — state v3 -> v4

| Persona | Solved | Target | Result | Attempts | Gave up |
|---|---|---|---|---|---|
| sports_fan | 7 | 5-6 | too easy (+1) | 8 | False |
| entertainment_fan | 6 | 5-6 | in band | 8 | False |
| current_affairs_fan | 8 | 5-6 | too easy (+2) | 8 | False |

- **Reward:** -2 (band_hits 1, band_excess 3)
- **Diagnosis:** Round 4 reward -2: all 8 words are already body-basis with no in-headline free solves, yet non_specialist_body_solves=13 and reveal_assisted_solves=13. current_affairs_fan solved 8/8 despite body access to only 2 specialty words, so it gained ~6 solves from leaky body clues (SHELL, AMEX, DELILAH, HUNGARY, AIFF, OXFORD were all solved by non-specialists). sports_fan solved 7/8, gaining 4 solves above its 3 specialty words. entertainment_fan was in band at 6. The leak pattern is clue wording that identifies answers through generic category/location/organization descriptors ('European oil company', 'Brighton's ground', 'which city's university', 'organization that owes...'). Support levels cannot be reduced further because body_basis_target already equals topic_target; the fix must harden clue writing.
- **Hypothesis:** Explicitly banning country/city/stadium/university/company-type/'organization that...' descriptions as identifiers—and requiring body clues to hinge on an obscure body-only name, quote, number or minor event—will cut the non-specialist guess and crossing-letter cascade. Sports and current affairs should drop from 7 and 8 toward the 5-6 band, while entertainment, already at 6, should stay near band. One extra clue rewrite gives the validator/creator another chance to remove any remaining leaky clue before publication.
- **Changes applied:**
  - `guidance.clue_writer`: "Write clues so body-basis answers are recoverable only from a specific fact in the article body: a unique name, numb... -> "Write body-basis clues so the answer is recoverable ONLY from a body-only specific (unique minor name, exact number,...
  - `lessons`: ["Body clues must hinge on a body-only specific (unique name, number, quote or event); never make the answer recovera... -> ["Body clues must hinge on a body-only specific (unique name, number, quote or event); never make the answer recovera...
  - `policy.retry_budget.clue_rewrites`: 3 -> 4
- **Expected effect:** sports_fan: Drop from 7 to about 5-6 as generic company/ground/organization giveaways no longer leak across specialties.; entertainment_fan: Stay around 5-6; its specialty support remains intact and its leaked film/country clues are narrowed.; current_affairs_fan: Drop from 8 toward 5-6 by removing the extra non-specialist solves (especially SHELL, DELILAH, HUNGARY, OXFORD) while keeping its 2 body-accessible current-affairs words.
- **State hash:** `v3 ffd5409d4979...` -> `v4 30862735d875...`

## Round 5 — 2026-12-28 — puzzle `round-5` — state v4 -> v5

| Persona | Solved | Target | Result | Attempts | Gave up |
|---|---|---|---|---|---|
| sports_fan | 5 | 5-6 | in band | 8 | True |
| entertainment_fan | 7 | 5-6 | too easy (+1) | 8 | False |
| current_affairs_fan | 5 | 5-6 | in band | 8 | False |

- **Reward:** 1 (band_hits 2, band_excess 1)
- **Diagnosis:** Round 5 reward 1: sports_fan and current_affairs_fan solved 5/8 (in band), but entertainment_fan solved 7/8. All 8 words were already body-basis with zero in-headline free solves. entertainment_fan solved all 3 entertainment specialty words plus 4 non-specialty leaks (VALENCIA, VAT, TEST, CHEPSTOW), consistent with 10 non_specialist_body_solves and 8 reveal_assisted_solves. Clue-leak levers are already active (paraphrase high, .30 literal_headline_penalty, anti-leak guidance and 3 anti-leak lessons), so entertainment_fan's supported mix is now the cleanest bounded lever. sports_fan is also the most fragile in-band persona (gave_up=true at 5 solved), so shifting one body-basis slot from entertainment to sports should lower entertainment_fan while buffering sports_fan.
- **Hypothesis:** Moving one of the 8 body-basis slots from entertainment to sports reduces entertainment_fan from 3 supported specialty words to 2, likely dropping its 7 solves to 6 for the next day. At the same time sports_fan's supported specialty words rise from 3 to 4, offsetting the loss of one leak and keeping it at 5-6, while current_affairs_fan's support is unchanged at 2 body slots and should stay near 5. This should move all three personas toward the 5-6 band without depending on a large clue-leak calibration shift.
- **Changes applied:**
  - `policy.body_basis_target.entertainment`: 3 -> 2
  - `policy.body_basis_target.sports`: 3 -> 4
  - `policy.topic_target.entertainment`: 3 -> 2
  - `policy.topic_target.sports`: 3 -> 4
- **Expected effect:** sports_fan: Likely stays in band at 5-6: one extra sports specialty slot replaces one leaked solve and cushions its low miss limit.; entertainment_fan: Likely falls from 7 to 5-6: one fewer entertainment specialty word removes one reliable solve while leaks remain possible.; current_affairs_fan: Support is unchanged (2 current-affairs body slots); expected to remain near 5-6, depending on leak variation.
- **State hash:** `v4 30862735d875...` -> `v5 80be0b417e08...`
