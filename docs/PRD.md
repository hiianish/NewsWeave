# NewsWeave — Product Requirements Document

| Field | Value |
|---|---|
| Product | **NewsWeave** — a self-improving daily news crossword engine (working name, from the project folder) |
| Document | PRD v1.0 |
| Date | 2026-12-31 |
| Status | Current. Decisions are in §14.1, working assumptions in §14.2, open preferences in §14.3. |
| Related | [`ARCHITECTURE.md`](./ARCHITECTURE.md), [`sample_puzzle.json`](../sample_puzzle.json), [`check_puzzle.py`](../check_puzzle.py) |

---

## 1. Executive Summary

NewsWeave turns one day's news into a playable 9×9 mini crossword and gets better at it on its own.

Each day's puzzle has **exactly 8 connected words**, every answer and clue drawn from that day's news. A **frozen player agent** plays each puzzle three times — once as a sports fan, once as an entertainment fan, once as a current-affairs fan — each with different reading depth and a different tolerance for misses. The sweet spot is **5 or 6 words solved out of 8 for every persona**: fewer means the puzzle is too hard, more means it is too easy.

After each round, the **creator agent reads only how the player played**, diagnoses what went wrong, updates its own versioned strategy, and generates the next day's puzzle. There are no human edits to prompts, code or settings between rounds. Five rounds run from one command. The creator that comes out of round 5 is frozen and run on **3 days of news it has never seen**, the last being the day before the release is sent — those three puzzles are the product output.

**Release 0.1 (this project's first release) ships:**

1. A CLI that runs the whole pipeline with one command: news → puzzle → validation → play → diagnosis → self-update → next day.
2. Five self-improvement rounds on five distinct dates, with an automatically written improvement log.
3. A final run on three unseen dates (`final-1`, `final-2`, `final-3`), each a schema-clean JSON file including how each persona played it and each passing `check_puzzle.py`.
4. Evidence that the improvement is real, not noise or player-tuning: held-out comparison of the initial creator (`v0`) against the final creator (`v5`), quality scores, and integrity checks.
5. A repo with run steps, the improvement log, three puzzle JSONs, and a one-page summary.

> **Product framing.** NewsWeave is a personal product, not homework: a content engine that could ship a calibrated daily news game with real readers later. Release 0.1 deliberately keeps the surface small (CLI + JSON) so the engine's behaviour can be proven; §5.3 lists the product roadmap beyond it.

---

## 2. Problem, Opportunity and Vision

### 2.1 Problem

- Newsrooms publish far more daily news than they can turn into interactive formats by hand. A daily news crossword is expensive, bespoke editorial work.
- Naively generated crosswords fail in predictable ways: clues that are inaccurate, unfair or trivially leak the answer; grids that violate crossword conventions; and a single difficulty level that is too hard for most readers and too easy for others.
- Difficulty is personal. A sports superfan and a reader who only scans headlines do not have the same information about the same clue. A good daily puzzle has to be calibrated **per reader persona**, not once globally.

### 2.2 Opportunity

Three capabilities now line up:

1. LLMs can mine newsworthy answer words, write grounded, concise clues, and read messy play logs to reason about difficulty.
2. A deterministic verifier can enforce every structural rule, so LLM creativity never reaches the output unvalidated.
3. A simulated reader, frozen once defined, provides a repeatable difficulty signal. If the creator improves against a player that does not change, any gain comes from better puzzle-making (or is exposed as overfitting).

### 2.3 Vision

A daily news-game engine that needs no editor in the loop: it reads the day's news, writes a fair and enjoyable crossword tuned to its readers, learns from how they played, and gets measurably better at hitting the sweet spot over time. Release 0.1 proves this with simulated personas and a CLI; later releases bring real readers, a play surface, a human review console and more sources.

### 2.4 Product Principles

1. **Grounding over cleverness.** Every clue and answer must come from the named article from that day's news. No invented facts, no outside trivia.
2. **Fair difficulty.** A persona should miss because the clue is genuinely testing its knowledge, not because the clue is ambiguous, the fact is obscure, or the game cheated.
3. **Frozen player, evolving creator.** The player never changes. Improvement must come from the creator.
4. **Deterministic shell around a probabilistic core.** LLMs generate; code verifies geometry, numbering, schema, provenance and play counts.
5. **Auditable self-improvement.** Every self-update is a versioned, bounded, human-readable diff with a diagnosis and hypothesis.
6. **Real improvement means out-of-sample improvement.** Evidence comes from unseen days, not only from the rounds the creator learned on.
7. **Enjoyable first.** Format validity is the floor. The bar is a puzzle a reader would be glad to find with their morning news.

---

## 3. Goals, Success Metrics and Non-Goals

### 3.1 Goals

| ID | Goal |
|---|---|
| G1 | **Fresh, grounded, valid crossword every day.** 9×9 grid, exactly 8 connected words, clues and answers from that day's news, strictly schema-valid. |
| G2 | **Calibrated difficulty.** Each persona solves 5–6 of 8 words. Nobody is crushed; nobody breezes through all 8. |
| G3 | **Autonomous self-improvement.** After each of 5 rounds the creator reads the plays, diagnoses, updates itself, and produces the next puzzle. One command; zero hand edits. |
| G4 | **Trustworthy evidence.** The final creator has never seen the three final dates; the player is unchanged; improvement holds on held-out days and quality does not degrade. |
| G5 | **Enjoyable puzzles.** Accurate, fair, varied, interesting clues; a puzzle a person would want to play. |
| G6 | **Clean product foundation.** Reproducible runs, visible artifacts, safe secrets handling, and an architecture that extends to real readers and a UI. |

### 3.2 Success Metrics (Release 0.1)

| Metric | Definition | Target |
|---|---|---|
| Format validity | Final puzzle files that pass unmodified `check_puzzle.py` | 3 / 3 (100%) |
| Persona band | A persona is **in band** when `words_solved ∈ {5, 6}` | All 3 personas in band on all 3 final puzzles (9 / 9 data points) — target; 7 / 9 acceptable minimally |
| Band excess | `Σ_personas [max(0, 5 − solved) + max(0, solved − 6)]` per puzzle (0 is perfect) | Mean ≤ 1.0 across final puzzles; 0 ideal |
| Real improvement | Final creator `v5` vs initial creator `v0` on the 3 unseen final days, same frozen player and news snapshots | `v5` improves band hits and/or band excess over `v0` without lowering clue-quality scores |
| Loop completion | 5 distinct loop rounds completed by one command; log has 5 entries | 5 / 5, zero manual edits |
| Player integrity | Player manifest hash identical in rounds 1–5, final run, and baseline run | 1 unique hash |
| Automation | Improvement log + final JSONs + eval report written by code | 100% machine-written; one-pager may be human-edited |
| Clue quality | Judge rubric (accuracy, fairness, non-triviality, clarity/interest, basis correctness), 0–2 each | Mean ≥ 1.5 / 2; zero accuracy failures on final clues |
| Unsupported solves | Correct guesses on a `body`-basis clue by a persona that only had the headline **and had zero letters revealed at crossing cells for that word** when it attempted (diagnostic for leakage / prior-knowledge overreach). Correct guesses helped by at least one revealed letter are tracked separately as `reveal_assisted_solves`. | Reported; target ≤ 1 per puzzle (lower is more faithful) |
| Cost & runtime | LLM usage (OpenCode Go allowance / list-price equivalent) and wall-clock per `run-all` | Logged per run (`usage.opencode.allowance`, `list_cost`, tokens); within the configured cap (default USD 20 list-price-equivalent); unattended completion |

### 3.3 Non-Goals for Release 0.1

- No web/mobile playable UI, accounts, notifications or daily scheduler. The product surface is a CLI and JSON artifacts.
- No real human players or live telemetry. Personas are simulated.
- No human editor console. The creator self-updates; humans only review outputs after the fact.
- No manual puzzle authoring, manual answer lists, or hand-edited prompts/settings between rounds.
- No tuning or editing the player after round 1 to make targets easier.
- No tweaking the creator using the final days' play logs. Final days are evaluation-only.
- No multi-language, multi-outlet coverage, images, audio or cryptic-crossword mechanics.
- No paywalled sources the player cannot legitimately read in full.

---

## 4. Users, Personas and Jobs to Be Done

### 4.1 The Three Reader Personas (the player agent)

All three play the **same puzzle**. "Headlines only" means the source article's title only — not standfirst, summary, snippet or body. "Full articles" means title + body text.

| Persona | Reads full articles on (specialty) | Everything else | Gives up after | Target |
|---|---|---|---|---|
| `sports_fan` | Cricket, football, other sports → words with `topic = sports` | Headlines only | **3** consecutive misses | 5–6 of 8 |
| `entertainment_fan` | Films, music, celebrities → words with `topic = entertainment` | Headlines only | **4** consecutive misses | 5–6 of 8 |
| `current_affairs_fan` | Politics, business, tech → words with `topic = current_affairs` | Headlines only | **6** consecutive misses | 5–6 of 8 |
| `other` topic | No persona reads these in full | Headlines only for everyone | — | — |

**Fixed player rules:**

- **No memory between puzzles.** Each puzzle starts from a blank slate; nothing carries over between rounds or days, and personas do not learn.
- **Never changes.** Player logic, prompts, model and parameters are frozen before round 1 and hashed. The same hash must appear in every round, the final run and the baseline evaluation.
- **Never sees the answers.** The player receives only what its persona could perceive (see §9): the clue, the answer length, the source headline, and — only when the persona reads that topic in full — the source article body. It never receives the answer key, the filled grid, previous correct/incorrect verdicts, other personas' plays, or future puzzles.

### 4.2 Jobs to Be Done / User Stories

| As… | I want… | So that… |
|---|---|---|
| `sports_fan` | Sports clues I can answer from the match report, and general-news clues I can get from scanning headlines | I solve 5–6 words, feel tested on my specialty, and am not punished for not reading film reviews |
| `entertainment_fan` | The same, with films/music/celebrities as my full-read advantage | The puzzle feels made for my reading habits |
| `current_affairs_fan` | Politics/business/tech clues grounded in full articles, plus fair headline-level clues from other desks | I stay engaged despite reading fewer full articles |
| Operator (me) | One command that runs all 5 rounds and the final run, with artifacts and an improvement log written by code | I never hand-edit prompts or settings between rounds, and I can audit every change |
| Creator | A structured view of how each persona played — which word, which topic, which clue basis, correct / wrong / blank — plus history | I can diagnose systematically and change the right lever for the next day |
| Reviewer / future reader | Fresh, accurate, fair, varied, enjoyable clues | I would play NewsWeave again tomorrow |

### 4.3 The Key Difficulty Model: Reading Access × Clue Basis

Difficulty in NewsWeave is not just "hard clue = obscure word". It is driven by **who has the information needed to answer**.

Every clue is assigned a **basis** (internally tagged and independently checked):

- **`headline`** — the facts needed to answer are stated in, or directly inferable from, the source headline plus ordinary general knowledge. Every persona has the headline, so every persona has the information.
- **`body`** — the answering fact appears only in the article body. Only the persona whose specialty matches the word's topic reads the body; the other two personas see only the headline and lack the fact.

Consequences:

1. For each persona, its **fully supported words** = all `headline`-basis words + `body`-basis words in its specialty topic. A body-basis word is never supported by reading for the other two personas. (`other`-topic words must always be `headline`-basis, since nobody reads them in full — otherwise nobody has the information.)
2. Without letter help, a persona could not reliably solve more words than it is supported on, so `supported_count(persona)` must sit near or just above 5–6, never below 5, and ideally not 8.
3. **Crossing-letter reveals add a second source of help (D6).** The player sees letters contributed by words it has already solved correctly at shared cells. Solving an easy word first can therefore unlock letters for a harder, unsupported word later. Supported counts remain the primary planning baseline, not a hard upper bound: the creator also receives diagnostics on solves made with no body access and zero revealed letters (`unsupported_solves`) versus solves helped by revealed letters (`reveal_assisted_solves`).
4. The creator's main calibration levers are therefore the **topic mix** and the **headline/body basis mix**, plus answer salience, clue wording, and — indirectly, through the layout's crossings — how much letter help a solved word gives. §10.3 gives the initial plan and how the creator learns to adjust it.

**Illustrative initial plan (`v0`):** topic mix `sports 3 · entertainment 3 · current_affairs 2 · other 0`, with `body`-basis targets `sports 2 · entertainment 1 · current_affairs 1` (so 4 body-basis and 4 headline-basis words):

| Persona | Headline-basis (all 4) | Body-basis in its specialty | Fully supported words |
|---|---|---|---|
| `sports_fan` | 4 | 2 (sports) | **6** |
| `entertainment_fan` | 4 | 1 (entertainment) | **5** |
| `current_affairs_fan` | 4 | 1 (current affairs) | **5** |

This is a starting hypothesis, not a law. The LLM player's prior knowledge, clue wording, answer salience, whether the answer literally appears in the headline, its sequential next-word choices and the crossing letters it unlocks all add noise. The loop (§10) replaces this hypothesis with evidence from actual plays.

---

## 5. Scope, Releases and Roadmap

### 5.1 Release 0.1 (in scope)

- **News ingestion:** fetch and snapshot one day's articles on demand from The Guardian Open Platform API (behind a pluggable `NewsSource` adapter), tagged into the four topics, with full body text stored locally.
- **Creator v0:** candidate mining → word selection and topic/basis planning → grid layout and numbering → clue writing → validation and bounded repair.
- **Validator:** exact format/rule validation equivalent to `check_puzzle.py`, plus internal provenance, basis, leakage and play-integrity checks.
- **Frozen player:** three personas, access-controlled view, sequential next-word policy with crossing-letter reveals from correctly solved words, deterministic game simulator, schema-exact play logs.
- **Self-improvement loop:** five rounds on five distinct dates; after each round a meta-improver diagnoses plays and applies a bounded, versioned state patch; code-generated improvement log.
- **Final run:** frozen `v5` creator on three unseen dates, the last being the day before release; `final-1.json` … `final-3.json`; original checker run and outputs stored.
- **Evaluation:** loop trajectory, held-out `v0` vs `v5` comparison on the final dates, clue-quality judging, integrity audit, reports.
- **Release pack:** repo + README + run steps; 3 puzzle JSONs; improvement log; evaluation report; one-page summary.

### 5.2 Out of Scope for Release 0.1

Everything in §3.3, plus: search over many news sources per day, human review workflow inside the loop, cloud deployment, dashboards, database server, user accounts, billing, localization.

### 5.3 Roadmap Beyond Release 0.1 (product view, not required now)

| Version | Theme | Highlights |
|---|---|---|
| v0.2 | Playable product | Web play surface, daily archive, shareable puzzle page, streaks; read-only Creator Playground showing state versions and why a clue was chosen |
| v0.3 | Real signal | Real reader telemetry (solves, give-ups, self-reported difficulty, optional "did you read this article?"), calibration replacing simulated personas; privacy-safe aggregation |
| v0.4 | Editorial scale | Multi-outlet + regional (e.g., India-focused) sources, editor review console with accept/override and audit trail, scheduling |
| v1.0 | Personalization | Per-reader difficulty calibration, accessible clue modes, archive-wide theme continuity |

Release 0.1 is intentionally structured so these add components (new `NewsSource` adapters, a real telemetry signal replacing the simulated player, a UI over the same pipeline outputs) rather than rewrite the core.

---

## 6. Core Flows

### 6.1 Flow A — One self-improvement round on date D (repeated for rounds 1–5)

1. **Load state** `v(r−1)` (the creator's prompts, policy knobs, lessons) and the news snapshot for date D.
2. **Generate** puzzle `P_r` with the creator using state `v(r−1)` (candidate mining → plan → layout → clues → repair).
3. **Validate** `P_r` deterministically (format + provenance + quality judge). Only a valid puzzle proceeds.
4. **Play** — the frozen player plays `P_r` once as each of the three personas; the simulator produces schema-exact `plays`.
5. **Measure** — attach `plays`, run the official checker, compute metrics per persona and per word.
6. **Diagnose & self-update** — the meta-improver reads the plays, puzzle metadata, metrics and history; outputs a diagnosis and a bounded patch; code validates and applies it to produce state `v(r)`. A code-written log entry records solved counts and exactly what changed.
7. **Next round** uses `v(r)` on the next date. After round 5, `v5` is frozen as the **final creator**.

### 6.2 Flow B — Final run on three unseen dates

1. Freeze `v5` and the player manifest (verify hashes).
2. For each final date `F1, F2, F3` (never used in the loop; `F3 = release_date − 1 day`, where `release_date` is the day the release pack is finalized), generate with `v5` only, play with the frozen player, validate, and write `output/final-{i}.json`.
3. Run the original checker on all three files.
4. Run the `v0` baseline on the same final dates for comparison only; its results are never fed back.
5. Produce evaluation report, improvement summary, one-pager, and release pack.

### 6.3 Flow C — Operator experience

```bash
# One command: five rounds, then the three final days, then evaluation.
newsweave run-all --config configs/config.yaml
```

The operator supplies API keys and sets the runtime dates in `configs/config.yaml` (`release_date` plus the five loop and three final dates); the command runs unattended and writes all artifacts. It fails loudly — never silently with an invalid file — if news is unavailable, the player view fails its leakage checks, or validation cannot be satisfied within retry budgets. Exact CLI design is in `ARCHITECTURE.md` §10.

---

## 7. Functional Requirements

Priority: **MUST** = Release 0.1 gate; **SHOULD** = strong expectation, drop only with a logged reason.

### FR-1 News Ingestion and Daily Snapshot — MUST

- **FR-1.1** The system fetches articles for a given calendar date (`news_date`) from the configured news source. Each article carries: stable id, title (headline), canonical URL, `published_date` (`YYYY-MM-DD`), section, mapped `topic`, body text, and fetch metadata.
- **FR-1.2** Every article used in a puzzle must satisfy `published_date == news_date`. Date assignment is deterministic (single configured timezone rule; no ambiguity at day boundaries).
- **FR-1.3** Article `topic` is assigned deterministically by a documented mapping (the mapping table lives in config; see `ARCHITECTURE.md` §4.1): `sports` (cricket, football, other sports), `entertainment` (films, music, celebrities), `current_affairs` (politics, business, tech), `other` (everything else). A word inherits its source article's topic.
- **FR-1.4** A day's news is stored as a **write-once snapshot** (local JSON + manifest hash). Creator and player on that date read only the snapshot, so both see the same headlines and bodies and a run can be audited later.
- **FR-1.5** The snapshot contains enough usable articles per topic for the creator to choose from (proposed minimums: ≥10 sports, ≥10 entertainment, ≥10 current affairs, ≥6 other with non-empty body text). If minimums are not met, the run fails with a clear diagnostic rather than generating a degraded puzzle.
- **FR-1.6** Only articles whose full text is legitimately available (not paywalled/preview-only) are eligible, because a persona may need to read the body in full. Articles with too-short or missing bodies are excluded.

**Source (confirmed):** The Guardian Open Platform API (free developer key; archive by date; full body text; section metadata). Topic mapping and adapter details are in `ARCHITECTURE.md` §4.1. The source sits behind a `NewsSource` adapter so other outlets remain pluggable for later releases.

### FR-2 Creator: Grounded Answer Mining — MUST

- **FR-2.1** For a date's snapshot, the creator produces a ranked pool of candidate **answers**: single tokens, uppercase A–Z only, length 3–9 letters, that appear in a source article from that snapshot. No invented spellings, no digits, spaces or hyphens, no truncation that changes a word.
- **FR-2.2** Each candidate record includes: answer, source article id/url/title, topic, `published_date`, evidence span (sentence/passage supporting the clue), length, and features — at minimum:
  - `in_headline` (answer appears in the source headline),
  - `headline_basis_feasible` / suggested clue basis (`headline` or `body`),
  - entity type / proper-noun flag, salience (lead/headline prominence), clueability, ambiguity/risk flags.
- **FR-2.3** Candidates that are stopwords, generic filler, offensive, private-individual names, or impossible to clue fairly from the article are filtered out. The pool should contain at least 24 viable candidates across topics when the news day allows.
- **FR-2.4** Internal evidence for every answer/clue is stored with the puzzle in run artifacts (not in the final release JSON). Every fact asserted by a clue must be supported by the cited snapshot article; fabrication is a release-blocking defect.

### FR-3 Creator: Word Selection and Difficulty Planning — MUST

- **FR-3.1** Select exactly 8 unique answers from the pool. Selection follows the creator state's plan: `topic_target` counts sum to 8; `body_basis_target` per topic respects bounds (`other` always 0); remaining words are `headline`-basis.
- **FR-3.2** Selection prefers salient, fair, clueable answers; diverse sources (proposed: at least 4 distinct source articles); answers not reused across recent rounds unless unavoidable (logged); and honors the state's selection weights.
- **FR-3.3** Selection and layout are coordinated: if the layout solver cannot place a chosen word set, selection swaps candidates (preferring the same topic/basis class) and retries within a bounded budget. Every plan deviation (topic/basis shortfall) is logged with its reason.
- **FR-3.4** The creator records the actual per-word plan tags (topic, basis, source id) alongside the puzzle for diagnostics; these tags never appear in the final release JSON beyond the schema fields.

### FR-4 Creator: Grid Layout, Numbering and Format — MUST

The grid must satisfy every rule of `check_puzzle.py` (the unmodified checker is the final authority; verify with it, never re-implement only by assumption):

- **FR-4.1** Exactly 9 rows × 9 columns; characters only `A–Z` (open cell) and `#` (empty cell).
- **FR-4.2** Exactly 8 words with unique ids and 8 unique answers. Every answer length ≥ 3 (and ≤ 9 by grid size).
- **FR-4.3** **Runs:** a run is a maximal horizontal or vertical sequence of open cells of length ≥ 2, starting at an open cell whose preceding cell in that direction is `#`/outside the grid and whose next cell is open. The set of derived runs must equal the 8 listed words exactly: same direction, 1-based `row`/`col` start, and answer string. There must be no extra runs or open cells that are not part of listed words. Consequently: no accidental touching words, no 2-letter runs, no dangling letters.
- **FR-4.4** **Connectivity:** all open cells form one orthogonally connected component.
- **FR-4.5** **Numbering:** starting cells are numbered 1, 2, 3… in row-major order (left to right, top to bottom); each starting cell increments the number once even if both an across and a down word start there; ids are `{number}A` or `{number}D`. Row and column are 1-based from the top-left. (The sample's ids 1D…8A illustrate the convention.)
- **FR-4.6** Layout is produced by a deterministic solver, not by trusting LLM-generated coordinates. The finished grid is re-numbered and re-validated from scratch before acceptance.
- **FR-4.7** Grids should be reasonably conventional and pleasant (no gratuitous 1-cell-wide islands, sensible crossing density). Symmetry is NOT required by the rules and is not a goal.
- **FR-4.8** If no valid layout is found within the retry budget, the run fails with diagnostics (no partial or invalid puzzle is ever written as output).

### FR-5 Creator: Clue Writing and Grounding — MUST

- **FR-5.1** One clue per answer. The answer and the clue's defining facts come from the same source article dated `news_date`; the answer occurs in that article (headline or body). Clues may use the clue's own general-knowledge framing but must not assert facts absent from the article.
- **FR-5.2** **Answer-leak rule (hard):** after lowercasing the clue and removing every character outside `a–z`, the answer (lowercased) must not occur as a contiguous substring. This catches more than obvious copying — e.g., `TUNE` fails inside "for tune" → `fortune`, and short words like `ART` fail inside "party" or "start". Clue regeneration must satisfy this exactly.
- **FR-5.3** **Basis tag:** each clue is tagged `headline` or `body` per §4.3 and written to match its planned basis. An independent judge pass determines whether the clue is actually answerable from the headline alone (plus general knowledge) or genuinely requires the body; mismatches are repaired/rewritten.
- **FR-5.4** **`other`-topic fairness rule:** words with `topic = other` must be headline-basis. No persona reads those bodies in full; a body-only clue for `other` would be unfair to everyone.
- **FR-5.5** Clues should be concise, accurate, self-contained, fair, and enjoyable: news-grounded, typically present tense, ideally ≤ 16 words, not a verbatim headline with the answer blanked out, no giveaway gimmicks (first letter, rhyme, "sounds like"), no ambiguity that makes a different answer equally valid. One defensible answer.
- **FR-5.6** Every word includes `source.title`, `source.url` (real `http(s)` URL of the article), and `source.published_date == news_date`. Source title is the article's actual headline.
- **FR-5.7** Soft quality gates: an LLM judge scores each clue on accuracy, fairness/uniqueness, non-triviality, clarity/interest, and basis correctness (0–2 each). An accuracy failure or basis mismatch triggers bounded rewrite; persistent failure replaces the word or fails the run rather than shipping a bad clue.

### FR-6 Validation and Repair — MUST

- **FR-6.1** Every candidate puzzle is validated against (a) the exact rules of `check_puzzle.py` (imported/mirrored and independently re-checked by invoking the original checker on output files) and (b) the extra internal checks below. No invalid puzzle is ever played, logged as a round, or written to `output/`.
- **FR-6.2** Extra internal checks: answer occurs in source article text; evidence span present; basis tag valid and judge-confirmed; `other` never body-basis; source dates match; URL scheme http/https; sources reachable/snapshot-backed; answers unique and not recently repeated; all clues pass the leak check; plays obey the stricter simulator rules in FR-7/§9 (checker itself does not check attempt completeness or duplicate attempts).
- **FR-6.3** Failures are fed back as structured, actionable error lists to the responsible generation stage (clue rewrite, candidate swap, layout retry) with a bounded budget (defaults: 3 repair attempts per clue, 20 layout restarts per puzzle). On exhaustion the run fails loudly with the full diagnostic; partial output is never promoted.
- **FR-6.4** After plays are attached, the complete puzzle must again pass the official checker before being accepted. Final files are additionally checked by running the literal command `python check_puzzle.py output/final-1.json output/final-2.json output/final-3.json`.

### FR-7 Player Agent: Personas, Access Control and Play Logs — MUST

- **FR-7.1** Three personas exist exactly as defined in §4.1: `sports_fan`, `entertainment_fan`, `current_affairs_fan`, with miss limits 3, 4, 6. All three play the same puzzle instance independently.
- **FR-7.2** **Access-controlled view:** each turn, the player receives for every remaining (not yet attempted) word: the clue, the answer length, the source headline, the current revealed-letter pattern, and — only if `word.topic == persona specialty` — the source article body. The pattern contains only letters supplied by words the player has already solved correctly at that word's cells (all `_` on a fresh puzzle). Headline-only views contain **no** body, standfirst, summary or snippet. Views never contain answers or unrevealed letters of unsolved words, the `topic` label, the creator's plan, other personas' outputs, explicit right/wrong verdicts, or prior-puzzle memory.
- **FR-7.3** Sanitisation is programmatic (`PlayerView` builder) and tested: a leakage test fails the run if any answer key, unrevealed grid letter, disallowed body text, or prior-round data reaches a player prompt. Letters legitimately contributed by correctly solved crossing words are permitted and expected (D6). "Never sees the answers" means no answer key or unrevealed grid letters are supplied; the permitted article text itself may of course contain the answer word.
- **FR-7.4** **Frozen player:** before round 1, the player's code, prompts, model ID(s), parameters and sequential attempt/reveal policy are hashed into a player manifest. The manifest hash is recorded in every round, final run and baseline run, and is verified unchanged before every play. Modifying the player at any point invalidates the release.
- **FR-7.5** **No memory:** each play is a fresh, stateless play for one persona on one puzzle. Within a single play the only carried state is the public game state — which words were attempted or solved, the resulting revealed-letter patterns, and the current miss streak. No cross-persona or cross-puzzle state is retained.
- **FR-7.6** **Attempt policy — sequential play with crossing-letter reveals (D6):** the play proceeds one attempt at a time. At each turn the frozen player model receives the persona's frozen prompt and a view of the remaining words (clue, length, headline, conditional body, revealed-letter pattern, misses so far / limit). It chooses **one** word to attempt next and returns its guess (uppercase A–Z, or `""` for no answer / abstain) and a confidence value. The prompt instructs it to maximise words solved: pick the clue most likely to be answered correctly next, use revealed letters, and remember that a solve unlocks letters for crossing words. Code validates the choice, records the attempt, compares the guess with the answer, and on a correct solve reveals that word's letters at crossing cells of remaining words before the next turn. Blank and wrong guesses both count as misses; the attempted word leaves the remaining set and is not retried in the same play. The loop ends when all 8 words have been attempted or the persona gives up.
- **FR-7.7** **Game simulation (deterministic code, not LLM arithmetic):**
  - Maintain `streak` (consecutive misses, starting 0), `solved` ids, `attempted` ids, and the ordered `attempts` list.
  - While unattempted words remain and `streak < limit`: build the turn view from the current `solved` set (patterns reflect only correct solves); call the solver for one remaining word; validate the word id and guess format; record `{word, guess}`. If `guess == answer`: add to solved and set `streak = 0`; otherwise `streak += 1`. A solved word's letters are revealed to remaining words through the recomputed patterns on the next turn.
  - Stop immediately when `streak` reaches the limit, including when that happens on the 8th (last) word.
  - Each word is attempted at most once; all 8 are attempted unless the persona gives up first.
  - `gave_up = (streak >= limit)` at the end; `words_solved = |solved|`.
  - The log contains one entry per persona with `attempts` (`{word, guess}` in order), `gave_up`, `words_solved`. Per-turn traces (pattern seen, revealed-letter count, confidence, view hash, raw response) stay in run artifacts, never in final JSON.
- **FR-7.8** Output must satisfy the checker's play rules exactly: exactly one play per persona; valid word ids; no attempts after giving up ("kept playing after giving up" is a checker error); `gave_up == (final streak >= limit)`; `words_solved == number of distinct correct words`.
- **FR-7.9** The player is robust to model/API failure: bounded retries per turn; a persona play is never skipped or fabricated from the answer key. An unrecoverable solver failure fails the run loudly.

### FR-8 Self-Improvement Loop — MUST

- **FR-8.1** The loop runs exactly **5 rounds**, each on a **different day's news** (`D1…D5`, distinct dates, configured up front). Rounds do **not** need to execute on five different calendar days: one command may run all five back-to-back on the same day, reading archived news snapshots for the five distinct publication dates (the Guardian adapter is date-addressable). "Different day" constrains the news dates, not the wall-clock run day.
- **FR-8.2** Round order is fixed: state `v(r−1)` → generate `P_r` for `D_r` → validate → frozen player plays → metrics → meta-improver reads plays and updates state to `v_r` → code applies patch and writes log entry. Round 1 uses initial state `v0`; the creator after round 5 is `v5`, the **final creator**.
- **FR-8.3** The meta-improver's evidence is **only how the player played** (plus the puzzle metadata needed to interpret it: which word, topic, basis, who had access) and the history of prior rounds. It never uses human feedback, final-day data or outside labels.
- **FR-8.4** The update is a structured, whitelisted **state patch** produced by the meta-improver and validated/applied by deterministic code. Mutable: policy knobs (within bounds), bounded strategy guidance strings, bounded lessons list. Immutable: target band, persona rules/limits, player manifest, validator/checker rules, date lists, schema scaffolding, final outputs. Invalid patches are retried with validation errors, then fall back to a logged no-op update so the pipeline cannot crash on a bad proposal.
- **FR-8.5** Every state version `v0…v5` is persisted as an immutable snapshot with a content hash and parent hash. Every change is recorded as a field-level diff with diagnosis, rationale and expected effect.
- **FR-8.6** **One command** executes all 5 rounds end-to-end with zero manual edits to prompts, code or settings between rounds.
- **FR-8.7** **Improvement log (code-written):** one entry per round containing at least: round number, `news_date`, puzzle id, per-persona words solved (plus attempts count, correct guesses, `gave_up`, in-band result and distance from band), short play diagnosis, and the concrete changes applied to the creator (field-level old → new), state version/hash before → after. The numbers and diffs are computed by code; the meta-improver supplies diagnosis text. Output: Markdown + JSON.
- **FR-8.8** **No peeking at the future/final dates:** loop code paths only receive loop-date snapshots. The config asserts loop dates and final dates are disjoint; final-date snapshots are not created or read before the loop completes. (If all snapshots are pre-fetched for convenience, access is still blocked by the orchestrator and verified by tests/audit.)

### FR-9 Final Run and Deliverables — MUST

- **FR-9.1** The final run uses only frozen state `v5` and the frozen player manifest on **3 dates the creator has never seen**: distinct, disjoint from loop dates, chronological, ending at `release_date − 1 day`, where `release_date` is the day the release pack is finalized. The last final date must be the day before `release_date` actually used. The three final puzzles may also be generated and played back-to-back on the same day (typically on `release_date`, once the previous day's news is complete); "unseen days" refers to the three news dates, not three separate execution days.
- **FR-9.2** Puzzle ids are exactly `final-1`, `final-2`, `final-3` (chronological order of the three dates).
- **FR-9.3** Each final file is schema-exact: only the specified fields (`puzzle_id`, `news_date`, `grid`, `words`, `plays` and their nested fields) with no internal extras. It includes the three persona plays generated by the frozen player.
- **FR-9.4** Every final file passes the unmodified `check_puzzle.py`; checker output is saved to `reports/`.
- **FR-9.5** The release pack contains: repo with README setup/run steps; 3 puzzle JSONs; improvement log; evaluation report; one-page summary.

### FR-10 Evaluation and Evidence of Real Improvement — MUST

- **FR-10.1** Compute and store per-puzzle/per-persona metrics (§3.2): `words_solved`, `in_band`, `band_excess`, puzzle `band_hits`, `all_in_band`, `gave_up`, `unsupported_solves` (no body access and zero revealed letters), `reveal_assisted_solves` (correct with at least one revealed letter), attempts/order, and the revealed-letter count at each attempt.
- **FR-10.2** **Held-out comparison:** run creator `v0` (the untouched initial state) on the same 3 final dates with the same frozen player and snapshots. `v0` results are for evaluation only and never feed back into any state. Compare `v0` vs `v5`: band hits (0–3 per puzzle), band excess, per-persona solved counts, and clue-quality scores.
- **FR-10.3** **Quality judge** scores every final clue and the baseline clues on the rubric; report means and any accuracy failures.
- **FR-10.4** **Integrity audit** (automated): single player manifest hash across all rounds/final/baseline; loop artifacts contain no final-date data; no answer key, unrevealed grid letter, or disallowed body text in player prompts/turn views; revealed patterns derive only from correctly solved words; final files schema-clean and checker-passing; all state patches within whitelist/bounds; improvement log has 5 entries with measurable changes.
- **FR-10.5** Reports: `reports/eval_report.md` + `.json`, `reports/checker_output.txt`, `reports/improvement_log.md` + `.json`; findings summarised for the one-pager (key choices, what was rejected, what the creator learned, whether it improved, where the player is unlike a real person) with sample-size caveats.
- **FR-10.6** Improvement is only claimed if `v5` beats `v0` on held-out days or the loop trajectory improves while quality holds. Honest reporting of flat or negative results is required (a well-diagnosed failure is a finding, not something to hide or engineer away).

### FR-11 Quality, Fairness and Enjoyability — SHOULD

- **FR-11.1** Prefer answers a news reader would recognise with pleasure — public figures, organisations, places, events, vivid concepts — over obscure minor names, opaque codes and dry generic nouns.
- **FR-11.2** Prefer clues built on the lead fact of the article (who/what happened, the key number or stake), not a random detail buried in paragraph 12.
- **FR-11.3** Avoid repeating the same answers, sources or clue templates across consecutive days (soft caps logged per round).
- **FR-11.4** Each clue stands alone as a fair question: a knowledgeable reader with the allowed text should be able to arrive at the answer and should not be tricked by an arbitrary synonym.
- **FR-11.5** Human spot-check before sending: read all 24 final clues; every factual claim verified against its source; every answer uniquely justified.

### FR-12 CLI, Configuration, Reproducibility and Documentation — MUST

- **FR-12.1** One command runs the five loop rounds (and the preferred `run-all` runs loop + final + evaluation). Granular subcommands exist for fetch, loop, final, evaluate, validate, inspect. Exact CLI in `ARCHITECTURE.md` §10.
- **FR-12.2** Dates (`release_date`, loop dates, final dates) and run options live in a config file; API keys live in environment variables / `.env` and are never committed or logged.
- **FR-12.3** Each run writes a manifest: config snapshot, model IDs/params, prompt/state hashes, player manifest hash, code version, token usage, timestamp. Raw LLM requests/responses are stored in run artifacts for audit (not in final JSONs).
- **FR-12.4** Reruns on the same snapshots are reproducible in structure and state flow; LLM nondeterminism is acknowledged and logged (pinned models, low temperature where supported; deterministic seeds used if the provider supports them).
- **FR-12.5** README documents prerequisites, API key setup, exact run commands, expected outputs, where each artifact lives, and how to verify final files with `check_puzzle.py`. A synthetic offline test suite runs without network or keys.

---

## 8. Puzzle Data Contract

### 8.1 Final File Shape (schema-exact; no extra fields)

```json
{
  "puzzle_id": "final-1",
  "news_date": "2027-01-08",
  "grid": ["T#####W##", "R#####I##", "ALBUM#C##", "..."],
  "words": [
    {
      "id": "1D",
      "direction": "down",
      "row": 1,
      "col": 1,
      "answer": "TRAILER",
      "clue": "Two-minute preview that broke a one-day viewing record",
      "topic": "entertainment",
      "source": {
        "title": "Space drama trailer breaks one-day viewing record",
        "url": "https://example.com/news/space-drama-trailer-breaks-one-day-viewing-record",
        "published_date": "2027-01-08"
      }
    }
  ],
  "plays": [
    {
      "persona": "sports_fan",
      "attempts": [
        {"word": "2D", "guess": "WICKET"},
        {"word": "8A", "guess": ""}
      ],
      "gave_up": true,
      "words_solved": 5
    }
  ]
}
```

### 8.2 Field Rules and Checker Quirks (non-negotiable)

| Area | Rule |
|---|---|
| `puzzle_id` | Non-empty; final files use `final-1`, `final-2`, `final-3`. Loop files may use `round-1`…`round-5`. |
| `news_date` | Valid ISO date (`YYYY-MM-DD`). |
| `grid` | 9 strings of 9 chars from `[A-Z#]`. |
| `direction` | `across` or `down`. |
| `row`, `col` | 1-based start of the word. |
| `answer` | Uppercase `A–Z` only, length ≥ 3 (≤ 9 in a 9×9 grid); 8 unique answers; matches the derived run exactly. |
| `topic` | `sports` · `entertainment` · `current_affairs` · `other`. |
| `clue` | Must not contain the answer after normalisation (lowercase, strip everything outside `a–z`). Watch substrings inside longer words and across word boundaries. Prefer non-empty, accurate and fair. |
| `source.url` | Starts with `http`; use real `https://` article URLs. |
| `source.published_date` | Must equal `news_date` exactly. |
| `source.title` | Real headline of the cited article. |
| `plays` | Exactly one per persona; valid word ids; unknown word is an error. |
| Attempts | `guess` empty = miss. Correct resets streak; every other guess increments streak. Reaching the limit ends the play; no later attempts allowed. |
| `gave_up` | Must equal `final streak >= persona limit`. |
| `words_solved` | Must equal the number of distinct correctly guessed words across attempts. |
| Numbering | Starting cells numbered row-major; a cell starting both an across and down word shares one number; suffix `A` / `D`. |
| Runs | Every listed word must equal a maximal open run in the grid; no extra runs; all open cells connected; no 1-cell stray open cells (connectivity + complete run list makes them invalid). |

**Sample verification (run on 2026-12-31):** `python check_puzzle.py sample_puzzle.json` → `PASS`. Sample stats: 39 open cells; topics sports 2 / entertainment 4 / current_affairs 2 / other 0; plays solved 5 / 6 / 5 with `gave_up` true / false / false, 8 attempts each. All 8 sample answers happen to appear in their source headlines.

### 8.3 Internal Artifacts (not included in final JSONs)

- **News snapshot** per date: articles + mapped topic + body text + manifest hash.
- **Creator state** `v0…v5`: immutable guard info, mutable policy/guidance/lessons, history.
- **Round record**: puzzle, per-word internal tags (basis, evidence span, source id), play view hashes, metrics, diagnosis, patch/diff, state hashes.
- **Run manifest**: config, model IDs/params, hashes, usage/cost, timestamps, code version.
- **Evaluation report**: trajectory, baseline comparison, quality judge results, audit checks.

Full schemas and storage paths: `ARCHITECTURE.md` §6.

---

## 9. Player Specification

### 9.1 What Each Persona Sees

| Element | `sports_fan` | `entertainment_fan` | `current_affairs_fan` |
|---|---|---|---|
| Clue text | Yes | Yes | Yes |
| Answer length (enumeration) | Yes | Yes | Yes |
| Source headline | Yes | Yes | Yes |
| Source body | Only if `topic = sports` | Only if `topic = entertainment` | Only if `topic = current_affairs` |
| Revealed crossing letters | Yes — letters from words already solved correctly at shared cells, shown as a per-word pattern | Same | Same |
| Answer key, unrevealed grid letters, explicit verdicts | No | No | No |
| Other personas' plays, other puzzles, prior memory | No | No | No |
| Miss limit | 3 | 4 | 6 |

### 9.2 Solving Flow (frozen sequential policy with crossing-letter reveals — D6)

- The play is a sequence of turns, one attempt per turn, at most 8 turns per persona per puzzle.
- At the start of each turn, code builds the view from the **public game state**: remaining words, each with clue, answer length, source headline, body only on specialty topics, and a revealed-letter pattern (for example `__R___`) made only from letters of words already solved correctly at that word's crossing cells. Solved words and missed words are removed from the list; the model receives no explicit "correct" or "wrong" message.
- The frozen solver call chooses **one** remaining word and returns its guess (uppercase A–Z, or `""` when it has no answer) plus a confidence value. The prompt tells it to maximise words solved: pick the clue it is most likely to answer correctly next, use revealed letters, and remember that solving a word unlocks letters for crossing words.
- **Correct guess:** the word is solved, the miss streak resets to 0, and its letters appear at crossing cells of remaining words on the next turn.
- **Blank or wrong guess:** counts as a miss, the miss streak increases, the word leaves the remaining list, and no letters are revealed. A missed word cannot be retried later in the same play, even if later solves would reveal helpful letters.
- The play ends when all 8 words have been attempted or the streak reaches the persona's limit. Code — never the LLM — computes revealed patterns, `gave_up`, and `words_solved` through the simulator in FR-7.7. Only the spec fields (`persona`, `attempts`, `gave_up`, `words_solved`) go into the final JSON; per-turn traces stay internal.
- **Sample illustration:** in `sample_puzzle.json`, 7A ACTOR and 6D MERGER cross at row 6, column 9: the final R of ACTOR is the third letter of MERGER (M E R G E R). If the player solves ACTOR first, then on its next view MERGER's pattern is `__R___`. If the player attempts MERGER first and misses, that attempt is recorded as a miss and MERGER is not offered again, even after ACTOR would have revealed that R.
- **Cost note:** sequential play means up to 8 solver calls per persona per puzzle (up to 24 per puzzle) instead of 3; this is accounted for in the budget model (ARCHITECTURE §12.4) and favours a cheaper pinned OpenCode Go model for the player (D7).

### 9.3 Edge Cases the Simulator Must Handle (and Tests Must Cover)

1. Blank guess counts as a miss; wrong guess counts as a miss; correct guess resets streak to 0.
2. Streak reaching the limit stops the play immediately; attempts after that are a checker error.
3. If the limit is reached on the 8th (last) word, the play is still recorded with `gave_up = true` (consistent with the sample: `sports_fan` solves 5, then misses the last 3, `gave_up: true`).
4. **Give-up in the target band:** a persona solving 5–6 words makes at most 3 misses in total. `entertainment_fan` (limit 4) and `current_affairs_fan` (limit 6) therefore can never reach their limits in band. `sports_fan` (limit 3) at 5 solved reaches the limit only if its three misses are consecutive (with all 8 attempts used, that means the last three attempts → `gave_up: true`); if its misses are separated by solves, it finishes with `gave_up: false`. Below the band, an early give-up can cut the play short; the simulator records exactly what happened.
5. **Reveals:** only correct solves reveal letters; wrong/blank guesses reveal nothing; a correct solve's letters appear in every still-remaining word that crosses it before the next turn; a fresh puzzle has all-`_` patterns. If crossings have already revealed every letter of a word, its pattern equals its full spelling — it is still a remaining clue until the player answers it, and a correct solve then counts as a reveal-assisted solve.
6. Words are attempted at most once; all 8 are attempted unless the persona gives up first (stricter than the checker, which does not check completeness).
7. One play per persona; ids valid; no duplicate personas; solver choices must be remaining words.

### 9.4 Where the Player Is Unlike a Real Person (required one-pager content; maintained here)

- **Prior knowledge:** an LLM has read the world before; even with headline-only material and no revealed letters it may guess a body-basis answer from memory. `unsupported_solves` (no access, zero reveals) are tracked as a diagnostic.
- **Optimising, unsentimental play:** it picks the next clue deliberately to maximise words solved and never gets flustered, bored, superstitious or rushed; real solvers follow habit or clue order, get stuck in loops, and can be rattled by early misses.
- **No true reading experience:** it ingests full articles as text, never skims, never skips; a real fan reads selectively and forgets details.
- **No memory or learning:** real readers remember yesterday's puzzle, learn setter habits and get better; this player is reset every time by design.
- **Abstention style:** it returns `""` when unsure rather than filling in a plausible wrong word; real players often guess.
- **Deterministic-ish:** pinned model and low temperature make plays repeatable; people vary with mood, time of day and screen.
- **One model, three masks:** all three personas share an underlying model and differ only through access rules and the frozen persona prompt; real personas differ in reasoning style and trivia exposure.
- **Only correct letters appear, and missed words stay missed:** a real crossword grid carries whatever a solver writes, including wrong letters that mislead, and solvers can revisit clues; here only correctly solved words reveal letters, and a missed word leaves the play immediately even if later crossings would have made it solvable.
- **Sees patterns, not a physical grid:** crossing letters reach it as per-clue text patterns; it has no eraser, check/reveal aids, or the spatial feel of a printed grid.

---

## 10. Self-Improvement Specification

### 10.1 What the Creator Is

A **state file + code**. Code owns the immutable pipeline and verification. The state file holds everything that may learn:

| Segment | Contents | Mutable? |
|---|---|---|
| `immutable` | target band [5, 6]; persona rules/limits; player manifest hash; validator/checker version; date lists; schema constraints | No |
| `policy` | `topic_target`, `body_basis_target`, `selection_weights`, `clue_style`, retry budgets (bounded) | Yes, bounded |
| `guidance` | Bounded strategy text injected into candidate-mining, selection and clue-writing prompts | Yes, bounded length |
| `lessons` | Short evidence-based rules learned from plays (bounded count, deduplicated) | Yes, bounded |
| `history` | Append-only record of versions, patches, diagnoses, outcomes | Written by system only |

The meta-improver cannot edit the player, validator, date lists, target band, code, or immutable prompt scaffolding. This is what makes "the creator updates itself" both real and safe.

### 10.2 Initial Policy (`v0`) — Proposed Baseline

| Knob | `v0` value | Why this starting point |
|---|---|---|
| `topic_target` | `sports 3 · entertainment 3 · current_affairs 2 · other 0` | Uses all three specialists' domains; sports and entertainment have the broadest pools and the most generous/typical reading; `other` held in reserve as a difficulty lever |
| `body_basis_target` | `sports 2 · entertainment 1 · current_affairs 1 · other 0` | Gives supported counts 6 / 5 / 5 (§4.3): each persona has enough information to reach 5–6, and no persona has all 8 fully supported |
| `selection_weights` | salience 0.35 · clueability 0.25 · source diversity 0.15 · proper-noun preference 0.10 · literal-headline-answer penalty 0.15 | Prefer recognisable, clueable, varied answers and avoid answers that are literally handed over in the headline |
| `clue_style` | concise (≤ ~16 words), news-grounded, medium paraphrase, no gimmicks | Fair, readable, non-leaky |
| `guidance` / `lessons` | Empty / short house rules | Everything beyond the baseline must be learned from plays, not pre-baked |
| Retry budgets | 3 clue rewrites, 20 layout restarts per puzzle | Cost-safe bounded self-repair |

### 10.3 How the Creator Reads Plays and Decides What to Change

The meta-improver receives a code-computed **outcome matrix** (persona × word: topic, basis, access yes/no, guess, correct?, order) plus metrics and prior history. Illustrative reasoning patterns:

| Observed signal | Likely cause | Candidate change (example) |
|---|---|---|
| Specialist misses its own-topic, body-basis clues | Fact too obscure (buried in the article) or clue ambiguous/wordy | Prefer lead-paragraph facts and simpler wording; add a lesson deprecating that fact type; increase salience weight |
| A non-specialist persona misses every `body`-basis word from another desk | Expected: it only had the headline | Only act if that persona is below band: reduce `body_basis_target` for that topic (making one clue headline-basis), or shift topic mix away from that topic |
| All three personas miss the same word | Unfair/ambiguous clue, obscure answer, or unreliable basis tag | Rewrite guidance for that class; tighten candidate filters; lesson to avoid such answers |
| A persona solves 7–8 / all personas solve too many | Clue leaks the answer, answer is literally in headline, topic mix feeds a persona's specialty | Make wording more indirect, reinforce literal-headline penalty, shift `topic_target` away from over-solved specialty, or mix in `other`-topic words |
| A persona solves too few (≤4) while others are in band | Too many of its non-specialty body-basis words, or its specialty words are weak clues, or its specialty share is too small | Shift one **body-basis** word toward its specialty and away from an over-solved persona (see worked example below), and/or make its specialty clues use more salient facts; add a targeted lesson |
| Correct answers where the persona lacked body access (`unsupported_solve`) | Prior-knowledge guessing or clue effectively headline-derivable despite its tag | Re-check basis tagging; treat with caution; avoid relying on that word type to calibrate |

Worked patch example (after a round with `sports_fan 4`, `entertainment_fan 5`, `current_affairs_fan 7`; sports fan missed two lower-paragraph sports facts; the current-affairs fan solved all of its own-topic and headline clues):

```json
{
  "diagnosis": "sports_fan below band (4). Two misses were body-basis sports clues built on lower-paragraph squad details; current_affairs_fan above band (7) solving its full specialty and most headline clues.",
  "hypothesis": "Convert one current_affairs word into a body-basis sports word: sports_fan gains a fully supported clue (6 -> 7) while current_affairs_fan loses one easy full-access word (5 -> 4 supported). Raise the bar for sports facts to lead facts.",
  "changes": [
    {"op": "replace", "path": "/policy/topic_target/sports", "value": 4},
    {"op": "replace", "path": "/policy/topic_target/current_affairs", "value": 1},
    {"op": "replace", "path": "/policy/body_basis_target/sports", "value": 3},
    {"op": "replace", "path": "/policy/body_basis_target/current_affairs", "value": 0},
    {"op": "append", "path": "/lessons", "value": "For body-basis sports clues, use the match's lead fact (result, winner, milestone), not lower-paragraph squad details."}
  ],
  "expected_effect": {"sports_fan": "+1 to +2 solved", "current_affairs_fan": "-1 to -2 solved"}
}
```

Why both `topic_target` and `body_basis_target` move: a new headline-basis sports word would not give `sports_fan` any information the other personas lack (everyone reads headlines). Only a **body-basis** sports word is exclusively supported for `sports_fan`. After the patch: topic mix 4/3/1, body-basis 3/1/0, headline-basis 4, so supported counts become sports 7, entertainment 5, current affairs 4.

A patch is accepted only if bounds hold (topic counts are non-negative integers summing to 8; `body_basis_target[t] ≤ topic_target[t]`; `other` basis target is 0; weights normalised in range; guidance and lessons within length/count limits). The code applies it, increments the version, and records the field-level diff. The meta-improver can also revert an earlier lesson if the next rounds' evidence shows it did not help.

### 10.4 Improvement Log Entry (generated by code)

```markdown
## Round 3 — news date D3 · puzzle `round-3` · state v2 → v3

| Persona | Solved | Target | Result | Attempts | Gave up |
|---|---|---|---|---|---|
| sports_fan | 4 | 5–6 | too hard (−1) | 8 | false |
| entertainment_fan | 5 | 5–6 | in band | 8 | false |
| current_affairs_fan | 7 | 5–6 | too easy (+1) | 8 | false |

**Diagnosis (meta-improver):** …
**Changes applied (code-verified):**
- `policy.topic_target.sports`: 3 → 4
- `policy.topic_target.current_affairs`: 2 → 1
- `policy.body_basis_target.sports`: 2 → 3
- `policy.body_basis_target.current_affairs`: 1 → 0
- `lessons += "For body-basis sports clues, use the match's lead fact …"`
**Expected effect:** …
**State hash:** `v2 9f2c…` → `v3 41ab…`
```

Counts, in-band results, attempts, diffs and hashes are computed by code, never written by the LLM. The meta-improver supplies the diagnosis, hypothesis and expected-effect text for the entry. Round 5's entry records the changes applied to produce `v5` (the final creator), even though no sixth loop round consumes them.

### 10.5 Evidence That Improvement Is Real

The loop itself is only weak evidence (the creator is learning on the rounds it is measured on). Release 0.1 therefore reports three layers:

1. **In-loop trajectory:** band hits and band excess for rounds 1–5, with the changes between rounds. Shows the process works; not proof of generalization.
2. **Held-out comparison (primary):** `v0` vs `v5` on the 3 final unseen dates, same frozen player, same snapshots. `v0` outputs are evaluation-only and are never fed back.
3. **Quality and integrity:** rubric scores for `v0` vs `v5` finals (improvement must not come from degrading clues); single player hash; no final-date data in loop artifacts; all patches whitelisted; final files checker-passing.

Honest caveats to state in the one-pager: 3 final days × 3 personas = 9 held-out observations; 5 learning rounds; single rollout per persona (unless an evaluation-only repeated-rollout study is added). Results are directional evidence, not statistical certainty. If `v5` does not beat `v0`, report that plainly and explain what the creator learned or failed to learn.

---

## 11. Quality and Enjoyability Bar

| Criterion | What good looks like | Gate |
|---|---|---|
| Grounded | Every clue's defining fact is in the cited article from that day; no outside trivia needed | Hard (judge + human spot-check) |
| Accurate | No factual error, no misleading implication | Hard: zero failures in finals |
| Answer-leak-free | Does not contain the answer (checker rule) or trivially restate the headline with the word blanked out | Hard rule + soft judge |
| Fair | One defensible answer; supported by the persona's allowed reading; basis tag honest | Hard for basis/other rule; judge otherwise |
| Interesting | Reads like a real news clue: concrete, current, a little wit is welcome, never a dry trivia quiz | Judge mean ≥ 1.5 / 2 |
| Varied | Different topics, sources, answer types across a puzzle and across days | Soft caps; reported |
| Well-formed | Crisp, grammatical, present tense, no typos, consistent enumeration | Hard (LLM judge + human read) |

**Enjoyment test (human, pre-send):** read the three final puzzles cold. For each, check: (a) would a reader smile at 2–3 clues? (b) is any clue a "gotcha"? (c) would a sports fan and a film fan both feel the puzzle spoke to them? Any "no" goes into the one-pager notes and, if time allows, into a creator guidance improvement before the final run.

---

## 12. Release 0.1 Acceptance Checklist

- [ ] `run-all` completes five loop rounds on five distinct dates and the final run on three unseen dates, unattended.
- [ ] `runs/release/state/v0.json` … `v5.json` exist, hash-chained, with whitelisted diffs only (copied to `state/` for convenience if desired).
- [ ] `reports/improvement_log.md` and `.json` contain 5 code-written entries with solved counts, diagnosis and concrete changes.
- [ ] Final dates are disjoint from loop dates; `final-3` news date equals `release_date` minus one day; no final-date snapshot appears in loop artifacts.
- [ ] Player manifest hash is identical in rounds 1–5, final run and baseline; leakage and crossing-letter reveal tests pass (fresh patterns all `_`; only letters from correctly solved words appear).
- [ ] `output/final-1.json`, `final-2.json`, `final-3.json` exist, contain exactly the specified schema with three plays each, and pass `python check_puzzle.py output/final-*.json`.
- [ ] Final held-out results meet the band target or the shortfall is analysed; `v0` vs `v5` comparison and quality scores are reported.
- [ ] Human spot-check of all 24 final clues is completed (accuracy, fairness, enjoyment).
- [ ] README has setup and run steps; `.env.example` lists keys; no secrets or copyrighted article bodies are committed to the public repo.
- [ ] One-pager covers: key choices, what was rejected, what the creator learned, whether it improved, where the player is unlike a real person.
- [ ] Release pack assembled: README, three JSONs, improvement log, evaluation report, one-pager; repo clean and containing only product, code and test artifacts.

---

## 13. Risks and Mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Layout solver cannot connect 8 chosen words in 9×9 without extra runs | No valid puzzle / wasted rounds | Deterministic backtracking solver with pruning; candidate swapping within topic/basis class; larger candidate pool; CP-SAT upgrade path; bounded restarts; validator parity with checker |
| Clue contains answer as hidden substring (inside another word / across words) | Checker FAIL | Exact normalisation leak check in generation loop; repair prompt quotes offending clue; final external checker |
| LLM hallucinates a fact or writes a misleading clue | Unfair, embarrassing | Evidence span required from snapshot; independent judge accuracy check; strict "no outside facts" prompt; human spot-check |
| Basis tag is wrong (body clue actually answerable from headline, or vice versa) | Difficulty plan drifts | Independent judge re-derives basis from headline alone; mismatch triggers rewrite; audit `unsupported_solves` |
| Player sees answers or unrevealed letters | Invalid project; improvement meaningless | Programmatic `PlayerView`; patterns computed only from correctly solved words; never pass raw puzzle JSON; leakage + reveal unit tests; per-turn view hash logging; manual audit of one prompt per persona |
| Player is edited between rounds (even innocently) | Violates "never changes" | Player manifest hash verified before every play; freeze doc; releases built from manifest |
| Player too weak or erratic → everyone far below band | Target missed; round signal noisy | Strong pinned player model; clear persona prompt; sequential next-word selection with revealed crossing letters; per-word diagnostics; creator shifts basis/topic toward supported words; honest reporting |
| Player too strong (prior knowledge or crossing reveals) → puzzles too easy | Target missed on high side | Track unsupported and reveal-assisted solves; lower clue directness; shift topic mix/basis; penalise literal headline answers; `other` lever |
| Sequential player (up to 8 calls per persona per puzzle) raises LLM usage and latency | Budget or time overrun | Cap USD 20 list-price-equivalent includes baseline; the second pinned model (Claude Haiku 5.5) is shared by judge and player, with combined usage tiny against its $15 Go allowance; compact turn views (remaining words only); prompt caching via stable session header; max 8 turns per persona; Go allowance logged per turn |
| Creator games the target (e.g., leaks answers, trivialises clues) without real quality | Target hit, product bad | Quality rubric gates + held-out `v0` vs `v5` compare; immutable validator; other-topic rule; human review |
| Meta-improver overreacts to one round (24 data points) | Oscillation, worse `v5` | Provide rolling history; ask for one or two targeted changes per round with expected effect; allow reverts; bounded patches; baseline comparison catches regressions |
| Final dates leak into loop | Invalid final evaluation | Disjoint-date assertion; snapshot access controls; audit; run loop before fetching/finalizing final snapshots |
| News source fails, rate-limits, changes, or lacks full text | Delays / missing day | Snapshot once per date; retries/backoff; generous article minimums; adapter design for fallback source; never run the final phase before day-before-release news is complete |
| Day-before-release news is incomplete when run early | Invalid final puzzle | Run the final phase on `release_date` after the previous day's news is fully published (timezone rule documented); snapshot completeness check |
| LLM nondeterminism / Go catalog change | Reproducibility drift | Pin exact OpenCode Go model IDs and parameters; keep raw responses, state and snapshots; avoid mid-project model changes; check `/v1/models` at startup; if Go retires a pinned model, stop and re-freeze before a fresh run (never mid-loop) |
| Copyright / source terms from storing and committing article bodies | Repo takedown / review concern | Gitignore raw snapshots; commit only URLs, titles, generated clues/plays and hashes; synthetic fixtures for offline tests; fetch via user's own key for reruns |
| Prompt injection in news text | Creator/player misbehaves | Treat all article text as untrusted data inside delimiters; instruct models to ignore embedded instructions; structured outputs; meta-improver edits whitelisted fields only |
| Allowance or rate-limit blowout | Run stops mid-loop | Token budgets per stage; article truncation/top-N; caching; retries with caps; Go allowance/5-hour/weekly limits tracked from response usage; fail-closed ceiling; cheapest-capable models chosen to protect the Go allowance |
| Late changes near release | Broken flow, invalid evidence | Engine, player and loop are verified before the release run; one-pager scaffold is filled from reports as rounds complete; no code or player changes after the loop begins; a buffer is kept before the release date |

---

## 14. Decisions, Assumptions and Open Preferences

### 14.1 Confirmed Decisions

| ID | Decision | Consequence for the build |
|---|---|---|
| D1 | **News source:** The Guardian Open Platform API (free developer key), behind a pluggable `NewsSource` adapter. | Guardian adapter + section-to-topic mapping in config; write-once snapshots; other outlets deferred. |
| D2 | **LLM provider: OpenCode Go API (`opencode-go`)** via its OpenAI-compatible endpoint `https://opencode.ai/inference/go/openai/v1` (Go subscription, not direct OpenAI). Default usage cap: **USD 20 list-price-equivalent** on cumulative `usage.opencode.list_cost` for the full `run-all` (5 loop rounds + 3 final days + baseline); `usage.opencode.allowance` is recorded per model for Go monthly-limit monitoring. | Requests carry `Authorization: Bearer $OPENCODE_API_KEY`, a stable `x-opencode-session` per logical session, and a custom `User-Agent`. Usage is metered against the Go plan allowance (expected volume is a few dollars list-equivalent, far inside the Go allowance). The cap guards against runaway retries. |
| D3 | **Evidence of improvement:** evaluation-only `v0` baseline on the same three final unseen dates, never fed back. | `run-all` includes the baseline phase; evaluation report compares `v0` vs `v5`. Usage includes baseline (roughly +35% generation). |
| D4 | **Runtime dates:** there are no fixed calendar deadlines. The five loop dates and three final dates are runtime config inputs; all dates are news publication dates, so the whole loop and final run can execute on one day. | `configs/config.yaml` carries `release_date` plus the loop and final date lists; `config.py` validates the plan; placeholder dates are replaced at release time. |
| D6 | **Player crossing letters:** the player sees letters from words it has already solved correctly at shared cells, and plays sequentially (one attempt per turn, adaptive next-word choice). | Player turn view includes per-word revealed patterns; solver called up to 8 times per persona per puzzle; simulator reveals letters only on correct solves; metrics add `reveal_assisted_solves`; cost/latency budgets include sequential player calls. |
| D7 | **Model lineup — two models total:** model A: creator + meta-improver `opencode-go/deepseek-v4.1-flash` (creator: effort high for clues/planning, low for bulk extraction, temp ~0.3; meta: separate prompt/stage, effort high, temp ~0.2); model B: judge + frozen player `opencode-go/claude-haiku-5-5` (judge: effort low/medium, independent prompt; player: effort low, frozen; no temperature parameter on this model). ZDR/temperature-friendly alternative for model B (both roles): `opencode-go/glm-5.3-flash`. | Two families: DeepSeek runs the creator side (generation + strategy critique); Anthropic runs both evaluation roles (clue judge and player), so neither judging nor play is self-graded by the creator. Judge and player never see each other's outputs, so sharing model B is safe. The meta-improver is a distinct prompt over code-computed diagnostics (5 calls). The player is frozen before round 1; the lineup stays at two models. |

### 14.2 Working Assumptions

| ID | Assumption | Default if you do not object |
|---|---|---|
| A1 | Python 3.11 with `uv`, Pydantic v2, Typer CLI. | As specified in architecture §3. |
| A2 | Release 0.1 is CLI + JSON only; no web UI. | UI deferred to roadmap §5.3. |
| A3 | Persona access is gated by the word's `topic` (inherited from its source article's mapped section); `other` is headline-only for everyone. | As specified in §4. |
| A4 | "Headlines only" = source title only (no standfirst/snippet); "full article" = title + body. | Strict enforcement in `PlayerView`. |
| A5 | Player policy: sequential turns, one frozen solver call per attempt; the player chooses the next remaining word; revealed-letter patterns come only from correctly solved words; `""` when unsure; deterministic simulator computes reveals, `gave_up` and `words_solved`. | As specified in §9.2. |
| A6 | Runtime dates: 5 distinct loop dates plus 3 unseen final dates, chronological, disjoint, ending at `release_date − 1` (`release_date` is the day the release pack is finalized). Dates are news publication dates, not execution days — the whole loop and final run can execute on one day using archived snapshots. Dates are not fixed in these docs. | Config validated at run time; final snapshots fetched only after the loop completes. Example for a 2 Jan 2027 release date: loop 21, 22, 23, 24 and 28 Dec 2026, final 29 Dec 2026, 31 Dec 2026 and 1 Jan 2027 (final dates must not appear in the loop). |
| A7 | Final files contain only spec fields; internal QA/evidence stays in run artifacts. | Enforced by serializer + schema test. |
| A8 | Raw article bodies/snapshots are not committed to the public repo (licensing); manifests and URLs are. | README explains how to refetch with one's own Guardian key. |
| A9 | One-pager and evaluation report are drafted from generated reports and reviewed by you before the pack is finalized. | Included in release pack. |
| A10 | Tone defaults: newsy-plain, concise, moderate wordplay; recognisable public-figure/entity/event answers; avoid gruesome or offensive detail. | Applies unless changed via Q2. |

### 14.3 Open Preferences

Open preference (the current default is shown):

| ID | Question | Why it matters | Recommended default |
|---|---|---|---|
| Q2 | **Tone & answer style:** any preference different from the A10 default (newsy-plain vs playful, proper nouns vs common words, topics to avoid)? | Affects `v0` guidance, judge rubric emphasis and enjoyability. | Newsy-plain, concise, moderate wordplay, recognisable public-figure/entity/event answers. |

---

## Appendix A — Glossary

| Term | Meaning |
|---|---|
| Across / Down | Horizontal / vertical word in the grid. |
| Run | A maximal contiguous sequence of open cells in one direction; must correspond exactly to a listed word. |
| Basis (`headline` / `body`) | Whether a clue's answering facts are available from the source headline alone or only from the article body. |
| Headline-only | Reading access limited to the source article's title. |
| Full read | Reading access to title + article body (specialty topics only). |
| Specialty | The topic a persona reads in full: sports / entertainment / current_affairs. |
| Supported word | A clue for which a persona has the required information given its reading access and the clue basis. |
| In band | Persona solves 5 or 6 of 8 words. |
| Band hits | Number of personas in band for a puzzle (0–3). |
| Band excess | Sum over personas of the distance outside [5, 6]. |
| Snapshot | Immutable, dated store of that day's news used by both creator and player. |
| Creator state (`v0…v5`) | Versioned, auditable set of policy knobs, guidance and lessons that the creator updates after each round. |
| Meta-improver | The part of the creator that reads play logs, diagnoses difficulty problems and proposes bounded state patches. |
| Player manifest | Hash-committed definition of the frozen player (code, prompts, model, params, sequential attempt/reveal policy). |
| Unsupported solve | A correct guess on a body-basis clue by a persona that only had access to the headline. |

## Appendix B — `check_puzzle.py` Rules at a Glance (for implementers)

For exact behaviour, `check_puzzle.py` is the authority; this summary reflects the copy in the repo as of 2026-12-31:

- Constants: `SIZE = 9`, `WORDS = 8`, `LIMIT = {sports_fan: 3, entertainment_fan: 4, current_affairs_fan: 6}`, `TOPICS = {sports, entertainment, current_affairs, other}`.
- Grid: 9 rows × 9 chars matching `[A-Z#]+`.
- Runs derived as described in FR-4.3 with row-major numbering of starting cells; the derived `{id: (direction, row, col, answer)}` map must equal the listed words map exactly.
- Exactly 8 words, unique ids, unique answers, every answer ≥ 3 letters.
- Open cells must be one 4-connected component.
- `news_date` must parse via `date.fromisoformat`; `puzzle_id` non-empty.
- Each word: answer length ≥ 3; topic in enum; normalised clue must not contain answer; `source.url` starts with `http`; `source.published_date == news_date`.
- Plays: personas sorted must equal the three persona keys; unknown word ids are errors; the streak check occurs before each attempt; correct resets streak and records solved word; empty or wrong guess increments streak; attempts after reaching the limit are an error; `gave_up` must equal `streak >= limit`; `words_solved` must equal the count of distinct solved words.
- Checker does **not** verify: answer appears in the article, clue grounding/accuracy, clue non-triviality, attempt completeness, duplicate attempts, source diversity, or player honesty — our internal validator and quality judge cover these.
