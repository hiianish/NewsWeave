# NewsWeave — Architecture Recommendation

| Field | Value |
|---|---|
| Product | **NewsWeave** — self-improving daily news crossword engine |
| Document | Architecture v1.0 (companion to [`PRD.md`](./PRD.md)) |
| Date | 2026-12-31 |
| Scope | Release 0.1 architecture, with extension points for the product roadmap |
| Decisions | Decisions are in PRD §14.1; open items are summarized in §15 below |

---

## 1. Architectural Goals and Principles

1. **Deterministic shell, probabilistic core.** LLMs do judgment-heavy work: mine candidate answers, write clues, judge clue quality, propose policy updates, play as personas. Code does everything that must be exact: access control, grid geometry, numbering, play simulation, schema checks, state patches, file writes, dates, hashes.
2. **The official checker is the contract.** `check_puzzle.py` stays untouched at the repo root. A mirror validator runs continuously inside generation; the original script is executed on every accepted puzzle and on the final files. No LLM output is ever trusted as structurally valid.
3. **Snapshots are the source of truth.** Each date's news is fetched once and frozen. Creator and player read the same snapshot. Runs are auditable and re-evaluable without re-fetching changed articles.
4. **The player is a sealed component.** It is built once, sanitised at the boundary, hashed into a manifest, and verified before every play. It has no path to answers, state, or other puzzles.
5. **Self-improvement is state-patching, not code rewriting.** The creator evolves through a versioned, bounded, hash-chained state document (policy knobs, strategy guidance, lessons). Code guardrails cannot be edited by the LLM. Every change is a structured diff with a diagnosis and hypothesis.
6. **Boring infrastructure.** Single Python package, CLI, filesystem artifacts (JSON/JSONL/YAML), no server or database in v1. Easy to run on a laptop and easy to inspect.
7. **Evaluate out-of-sample by construction.** Loop dates and final dates are separate code paths, disjoint date sets, and the final dates are fetched only after the loop completes.

---

## 2. System Overview

```mermaid
flowchart TD
    subgraph EXT["External"]
        NEWS["News source API<br/>(Guardian Open Platform)"]
        LLM["OpenCode Go API<br/>DeepSeek · Claude · GLM roles"]
    end

    subgraph DATA["Data layer"]
        SNAP["NewsSnapshotStore<br/>write-once per date"]
    end

    subgraph LOOP["Five-round self-improvement loop"]
        ORCH["Orchestrator<br/>run_loop"]
        STATE["CreatorState v0..v5<br/>hash-chained JSON"]
        CREATOR["Creator pipeline<br/>mine · select · layout · clue · judge · repair"]
        VAL["Validator<br/>mirror rules + original checker"]
        PLAYER["Frozen Player<br/>PlayerView → 3 personas"]
        SIM["Simulator<br/>attempts · gave_up · words_solved"]
        META["Meta-Improver<br/>diagnose → bounded patch"]
        REC["Round artifacts +<br/>code-written log entry"]
    end

    subgraph FINAL["Final run + evaluation"]
        FIN["Final creator v5<br/>3 unseen dates → final-1..3.json"]
        BASE["Baseline creator v0<br/>same final dates (eval only)"]
        CHECK["check_puzzle.py"]
        EVAL["Evaluation<br/>metrics · judge · audit · reports"]
        PACK["Release pack<br/>JSONs · log · one-pager · README"]
    end

    NEWS --> SNAP
    SNAP --> CREATOR
    STATE --> CREATOR
    CREATOR --> VAL
    VAL -->|valid puzzle| PLAYER
    LLM -.-> CREATOR
    PLAYER --> SIM
    SIM -->|play logs| META
    META -->|patch proposal| STATE
    REC --> META
    SIM --> REC
    ORCH --> STATE
    ORCH --> REC
    STATE --> META
    SNAP --> FIN
    STATE --> FIN
    FIN --> CHECK
    FIN --> PLAYER
    FIN --> EVAL
    BASE --> EVAL
    CHECK --> EVAL
    EVAL --> PACK
```

**Component responsibilities**

| Component | Deterministic? | Responsibility |
|---|---|---|
| News adapter + SnapshotStore | Yes (network I/O) | Fetch by date, map sections → topics, validate metadata, write immutable snapshot |
| Creator pipeline | Mixed | Candidate mining (LLM + code checks), selection (code + LLM features), layout (code solver), clue writing (LLM), judge (LLM), repair loop (code) |
| Validator | Yes | Mirror of `check_puzzle.py` rules + extra provenance/basis/leakage/play checks + subprocess run of the original checker |
| Player | Sealed (LLM inside) | Access-controlled view builder (code), frozen persona solver call (LLM), deterministic simulator (code) |
| Meta-improver | Mixed | Code-computed diagnostics/metrics; LLM proposes diagnosis + bounded patch; code validates/applies/hashes the patch |
| Evaluation | Mixed | Code metrics + audit; LLM quality judge; code reports and comparison |

---

## 3. Recommended Technology Stack

| Layer | Recommendation | Why | Alternatives considered |
|---|---|---|---|
| Language | **Python 3.11** (matches local env and checker) | Checker is Python; best LLM/data tooling; single language | Node/TS (extra bridge to checker, no benefit) |
| Packaging / env | **uv** with `pyproject.toml`; editable install | Fast, lockfile, reproducible; one-command run | pip + requirements.txt (works, slower, looser) |
| Data modeling | **Pydantic v2** | Strict schemas for LLM outputs, puzzle files, state, patches; great errors for repair prompts | dataclasses + manual validation (more boilerplate) |
| CLI | **Typer** (or argparse) | Subcommands, typed config, `--help` | Makefile-only (less portable on Windows) |
| HTTP / news | **httpx** with retries/backoff | Sync/async, timeouts, clean testing | requests (fine; httpx more modern) |
| LLM access | Thin OpenAI-compatible client on **OpenCode Go** (`https://opencode.ai/inference/go/openai/v1`) with Pydantic structured outputs | One endpoint serves every Go text model; swap role models by config; uniform retry/usage logging | Direct per-vendor SDKs (unnecessary — Go translates every text model to chat completions) |
| Layout solver | Custom **backtracking constraint solver** in pure Python; optional **OR-Tools CP-SAT** fallback if success rate is low | The grid is tiny (8 words, 9×9); explicit, testable, fast; CP-SAT available if needed | LLM-generated coordinates (fragile); brute force all placements (unnecessary) |
| News source | **The Guardian Open Platform API** (confirmed for Release 0.1) | Date-addressable archive, section metadata, full `bodyText` in search results, free developer key, stable URLs | NewsAPI (metadata only, 30-day history, needs scraping for body); GDELT + trafilatura (keyless but extraction/paywall noise); RSS (live only); Indian outlet scraping (ToS/paywall fragility) |
| Persistence | **Filesystem**: JSON for snapshots/state/puzzles, JSONL for logs, YAML for config | Transparent, diffable, easy to inspect; no infra | SQLite (useful later for multi-run querying; not needed in v1); hosted DB (overkill) |
| Validation | Official `check_puzzle.py` + internal mirror + Pydantic + pytest | Contract parity + extra product quality gates | Relying on checker alone (misses provenance, basis, play completeness) |
| Config | YAML + `.env` (python-dotenv) | Dates/knobs visible; secrets separate | Hardcoded constants (violates one-command reproducibility) |
| Observability | Structured JSONL run logs + run manifest + cost ledger; optional Langfuse/LangSmith later | Enough to audit every prompt/response/hash without extra services | Full trace platform (adds dependency/accounts) |
| Quality | ruff (lint/format), mypy optional, pytest, GitHub Actions | Fast checks, offline CI with no API keys | — |

**Component versions/dependencies** are pinned in `uv.lock`; the official `check_puzzle.py` and `sample_puzzle.json` remain unmodified.

---

## 4. External Services and Data Sources

### 4.1 News Source (confirmed: The Guardian Open Platform)

**Why:** the pipeline repeatedly needs *historical, date-addressable* news with full body text so that (a) the 5 loop days and 3 final days can be fetched deterministically, (b) the player can read full bodies for specialist topics, and (c) each puzzle's source URL and `published_date` can be verified. Guardian's Content API provides this in one place under a free developer key.

**Fetch strategy (per date, via `GuardianSource` adapter):**

- Query `GET https://content.guardianapis.com/search` with `api-key` (from env), `from-date=D`, `to-date=D`, `show-fields=headline,bodyText,byline,trailText`, `page-size` per configured limit, and section filters per configured section. Guardian sub-sections (e.g., `football`, `cricket`, `film`, `music`, `technology`) are queried by their exact section IDs listed in `configs/topics.yaml`; whether a parent filter aggregates sub-sections is confirmed during the initial smoke test, and the config lists every section to query explicitly. One query per section (paginated as needed); keep total API calls per day small (well within the developer tier; respect rate limits with a 1 req/sec throttle and exponential backoff on 429/5xx — verify current quotas at signup).
- **Publication date rule:** `published_date = date part of webPublicationDate in the configured timezone` (default UTC). All dates are canonical `YYYY-MM-DD`. An article only enters snapshot `D` if its computed `published_date == D`.
- **Topic mapping** (config file `configs/topics.yaml`, code in `news/topics.py`; one primary topic per article; word inherits it):

| Topic | Guardian sections (initial mapping — refine in config) | Full-read persona |
|---|---|---|
| `sports` | `sport`, `football`, `cricket`, `rugby-union`, `tennis`, `golf`, `cycling`, `formula-one`, `boxing` | `sports_fan` |
| `entertainment` | `culture`, `film`, `music`, `stage`, `tv-and-radio`, `books`, `artanddesign`, `fashion` (celebrity-led lifestyle pieces configurable) | `entertainment_fan` |
| `current_affairs` | `politics`, `business`, `technology` | `current_affairs_fan` |
| `other` | everything else: `world`, `uk-news`, `society`, `science`, `environment`, `education`, `health`, `law`, `money`, `travel`, `food`, `lifeandstyle`… | nobody (headline-only for all) |

  The exact section lists are config, not code; the mapping is recorded in the snapshot manifest and mentioned in the README. `money`/personal-finance stays `other` unless reclassified in config; `world` news is `other` (headline-only) — this is deliberate: it creates a fair "nobody read the body" bucket and keeps topic membership unambiguous.
- **Eligibility filters:** non-empty headline, canonical `https` URL, `bodyText` present and at least ~80 words (config), not live-blog/noise if it cannot yield a fair clue. Store the first ~8,000 characters of cleaned body text per article (config) to bound prompt cost; keep full body hash.
- **Snapshot selection:** keep up to `max_articles_per_topic` (default 12) per topic, chosen by a deterministic rule (newest first, then URL tiebreak), requiring at least `min_articles_per_topic` (sports 10, entertainment 10, current_affairs 10, other 6). Raw API responses are saved alongside the normalized snapshot for provenance. If minimums are unmet, fail with a diagnostic naming missing topics (do not silently use thin data).
- **Write-once:** snapshot directory keyed by date; if a snapshot already exists, the fetcher verifies its manifest hash and returns it (never mutates). A `--refetch` flag writes a new snapshot version directory only for explicit repairs and is forbidden for final dates after a run.

**Snapshot format (`data/news/<date>/snapshot.json`, gitignored):**

```json
{
  "schema_version": 1,
  "news_date": "2027-01-08",
  "source": "guardian",
  "timezone": "UTC",
  "fetched_at": "2027-01-09T06:12:44Z",
  "topic_mapping_version": "2026-12-31.1",
  "articles": [
    {
      "article_id": "guardian:film/2027/jan/08/space-drama-trailer-record",
      "title": "Space drama trailer breaks one-day viewing record",
      "url": "https://www.theguardian.com/film/2027/jan/08/...",
      "published_at": "2027-01-08T15:04:00Z",
      "published_date": "2027-01-08",
      "section_id": "film",
      "topic": "entertainment",
      "body_text": "…clean plain text…",
      "word_count": 612,
      "body_sha256": "…"
    }
  ],
  "counts": {"sports": 12, "entertainment": 12, "current_affairs": 12, "other": 8}
}
```

Manifest file records file hash, query parameters, and counts. `data/news/` is in `.gitignore` (copyright and repo hygiene — see §12.3).

**Fallback adapters (interface `NewsSource.fetch(date) -> list[Article]`):** an RSS + `trafilatura` adapter for live-only sources (no clean history); a paywalled/API provider later. The creator/player depend only on the snapshot schema.

### 4.2 LLM Access — OpenCode Go (`opencode-go`) and Model Lineup

Provider: **OpenCode Go** subscription accessed through its API (confirmed; no direct OpenAI/Anthropic/Google keys needed). All calls go through `LLMClient.complete(task, messages, response_model, role_cfg) -> (parsed_model, raw_response, usage)` — a thin wrapper over the OpenAI-compatible Chat Completions API with JSON-schema structured output, Pydantic parsing, retries (429/5xx/timeouts with exponential backoff + jitter), max tokens, per-run usage ledger, raw request/response capture, and prompt hashing.

**Connection contract**

- **Base URL / endpoint:** `https://opencode.ai/inference/go/openai/v1` → `POST .../chat/completions` (OpenAI-compatible). Go translates every text model through this API even when the model's native API differs (e.g., Claude native Messages, GPT native Responses), so one client works for all roles. Model metadata: `GET https://opencode.ai/inference/go/v1/models`.
- **Auth + required client headers:** `Authorization: Bearer $OPENCODE_API_KEY` (Console personal key or service-account key, `oc_sk_…`; active Go subscription required), `Content-Type: application/json`, a stable `x-opencode-session: ses_<id>` per logical conversation (role/puzzle/persona) for routing and prompt caching, and a custom `User-Agent: newsweave/<version>`. The Go docs require clients to identify themselves and send a stable session header.
- **Model reference format:** OpenCode config refers to `opencode-go/<model-id>`; the API request body uses the suffix as `model` (e.g., `deepseek-v4.1-flash`). `release.yaml` stores the suffix plus provider `opencode-go`; full reference is reconstructed in logs.
- **Usage accounting (not per-token cash):** each response carries `usage.opencode.allowance` (how much the request counted against the Go monthly allowance), `usage.opencode.list_cost`, `usage.opencode.tokens`, and `billing_source: "go"`; `usage.cost` is $0 while inside Go allowance. The ledger caps cumulative `opencode.list_cost` at the configured cap (default **USD 20 list-price-equivalent**: warn at 70%, fail closed at 100%) and records `opencode.allowance` separately in dollars against each model's monthly limit. Go limits: monthly allowance is shared across paid models; the 5-hour window is 20% of the monthly allowance and the weekly window 50% (resets Monday 00:00 UTC). Keep heavy generation on a high-allowance model so a single run does not hit the 5-hour cap.
- **Plan note:** Go is intended for coding-agent-style traffic and is monitored for abuse. NewsWeave sends a modest batch (roughly 400–600 calls, mostly small player turns); pace requests, send the headers above, and avoid aggressive concurrency. If volume ever outgrows the Go fair-use envelope, the same client works against the pay-as-you-go Console base URL `https://opencode.ai/inference` (or enable Use balance). Confirm this batch workload is acceptable under your Go plan before the release run.
- **Catalog changes:** Go model list, prices, and allowances can change. Pin exact model IDs in `release.yaml`; check `/v1/models` at startup and record the response's returned model; if a pinned model disappears, stop and re-freeze only before a fresh full run (never mid-loop).
- **Structured output check:** both selected models advertise `structured_output`. The online smoke test must verify JSON-schema output through the Go chat-completions endpoint for each role config; if a translated model rejects `response_format: json_schema`, `LLMClient` falls back to JSON-object mode plus Pydantic validation and bounded repair retries.

**Recommended model lineup — two models, two families (D7; all references under `opencode-go/`)**

| Role | Model | Settings | List price / 1M (in / out / cache read) | Go allowance (face value) | Why this model |
|---|---|---|---|---|---|
| `creator` + `meta` (mining, clue writing, repair; diagnosis + bounded patch) | `deepseek-v4.1-flash` | creator: effort `high` for planning/clues, `low` for bulk extraction, temp ~0.3; meta: separate stage/prompt, effort `high`, temp ~0.2 (5 calls) | $0.15 / $0.60 / $0.003 | $100 | Native chat-completions; structured output; 1M context; ZDR; cheap, and the largest Go allowance, which protects the heaviest workload from the 5-hour window. The meta-improver shares this model but is an independent prompt over code-computed diagnostics; at five calls it adds negligible usage. Note: list cost ×2 on Mon–Fri 01:00–04:00 and 06:00–10:00 UTC (allowance is charged accordingly). Fallback: `glm-5.3-flash`. |
| `judge` + `player` (clue accuracy/fairness/basis, ~90 calls; frozen sequential player, up to 8 calls/persona/puzzle, ~260 calls) | `claude-haiku-5-5` | judge: effort `low`/`medium`, independent prompt; player: effort `low`, frozen; this model does **not** accept a temperature parameter | $0.10 / $0.50 / $0.01 | $15 | Second family (Anthropic), independent from the DeepSeek creator, so clues are neither judged nor played by the model that wrote them. Judge and player never see each other's outputs, so sharing the model is safe. Structured output, 1M context; combined usage well under $0.50 list-equivalent against the $15 allowance (5-hour cap = $3 list-equivalent; usage is far below). 30-day retention is acceptable for published news text. Alternative for both roles: `glm-5.3-flash` (ZDR, $60 allowance, supports temperature). |

- **Two models, four role configs:** `creator` and `meta` share `deepseek-v4.1-flash`; `judge` and `player` share `claude-haiku-5-5` (or both switch to `glm-5.3-flash`). The creator side (generation + strategy critique) stays on the high-allowance model; both evaluation roles run on a different family, so the creator never grades or plays its own puzzles.
- **Second-model bake-off before freezing:** on a dev-date fixture (never a final date), run the same player prompt with `claude-haiku-5-5` and `glm-5.3-flash`; pick the one whose play behaviour best matches the intended reader and use that model for **both judge and player** so the lineup stays at two models. Freeze the second model's ID + settings in the manifest; no change is allowed after round 1.
- **Privacy/ZDR note:** `deepseek-v4.1-flash` and `glm-5.3-flash` are zero-data-retention; `claude-haiku-5-5` has 30-day retention. Inputs are published news articles and generated clues (no personal data), so the default mix is fine; for an all-ZDR two-model lineup, use creator/meta `deepseek-v4.1-flash` and judge/player `glm-5.3-flash`.
- **Avoid:** `beam-contributor` and `iceman-contributor-free` (free in exchange for training on prompts/data; unpredictable for a release); premium models with only $15 allowance (`kimi-k3`, `gemini-4-argon`, `grok-4.7`, `glm-5.4`, `qwen4-max`, etc.) that burn through the shared Go allowance 6–7× faster per dollar than DeepSeek V4.1 Flash; models without structured output; beta models (`SubQ`). The $15-allowance small models are fine for judge + player: their combined call volume uses well under $0.50 list-equivalent.

**Pinning and recording:** config stores exact model IDs and settings per role; each run manifest records requested ID, response `model`, effort/temperature/seed, prompt hashes, token counts, `opencode.allowance` and `list_cost`. Mid-project model changes invalidate comparability and are disallowed once the release run begins; if Go retires a pinned model, document the replacement and re-freeze the player manifest only before a fresh full release run (never mid-run).

**Usage controls:** truncate article bodies in prompts (e.g., 6k–8k chars; for clue writing send only the source article); candidate mining sends compact snippets/lead paragraphs where possible; cache within a day; per-day and per-run call/token ceilings; fail-closed when the USD 20 list-price-equivalent cap is exceeded; all usage summed in the run manifest. The evaluation-only `v0` baseline adds roughly a third to generation volume and is included in the cap. The sequential player (D6) can make up to 8 calls per persona per puzzle; use the frozen second model (`claude-haiku-5-5`, shared with the judge), send only remaining clues per turn, and keep one stable `x-opencode-session` per persona-play so Go can reuse cached prefixes (§12.4).

---

## 5. Repository and Module Layout

```
NewsWeave/
├─ check_puzzle.py                 # official checker — untouched, source of truth
├─ sample_puzzle.json              # official sample
├─ pyproject.toml / uv.lock
├─ README.md                       # setup, keys, one-command run, artifact map, verification
├─ .env.example                    # key names only
├─ .gitignore                      # .env, data/news/, runs/*/raw, etc.
├─ configs/
│  ├─ release.yaml                 # dates, model IDs, budgets, feature switches for the release run
│  ├─ topics.yaml                  # news section → topic mapping
│  └─ topics.sample.yaml
├─ src/newsweave/
│  ├─ cli.py                       # Typer app: fetch, loop, final, evaluate, run-all, validate, inspect
│  ├─ config.py                    # Pydantic settings; date-plan validation
│  ├─ llm.py                       # LLMClient, structured output, retries, cost ledger, raw logging
│  ├─ schemas/                     # ALL Pydantic contracts (single folder, re-exported in __init__.py)
│  │  ├─ __init__.py               # `from newsweave.schemas import ...` compatibility re-exports
│  │  ├─ common.py                 # Topic/Persona aliases, constants, canonical date validator
│  │  ├─ puzzle.py                 # Source, PuzzleWord, PlayAttempt, PlayLog, PuzzleCore, Puzzle
│  │  ├─ news.py                   # Article, NewsSnapshot, RawFileEntry, SnapshotManifest
│  │  ├─ llm.py                    # LLM structured outputs: CandidateBatch, ClueDraft, ClueJudgement, SmokeReply
│  │  ├─ player.py                 # PlayerChoice + PlayerManifest contracts (frozen player hash inputs)
│  │  └─ state.py                  # CreatorState, Policy, patches, round records, RunManifest
│  ├─ news/
│  │  ├─ base.py                   # NewsSource protocol
│  │  ├─ guardian.py               # GuardianSource adapter
│  │  ├─ topics.py                 # section → topic mapping loader
│  │  └─ snapshot.py               # write-once SnapshotStore, manifest, hash
│  ├─ creator/
│  │  ├─ candidate_miner.py        # extraction + code verification + features
│  │  ├─ selector.py               # topic/basis plan → ranked picks + swap retries
│  │  ├─ layout.py                 # backtracking solver, canonicalisation, numbering, grid render
│  │  ├─ clue_writer.py            # grounded clue generation per plan
│  │  ├─ quality_judge.py          # independent rubric + basis check
│  │  └─ pipeline.py               # generate_puzzle(date, state) → validated puzzle (+ internal metadata)
│  ├─ prompts/                     # ALL LLM prompt templates (Markdown, single source of wording)
│  │  ├─ __init__.py               # load_prompt(name) / render_prompt(name, **variables)
│  │  ├─ candidate_miner.md
│  │  ├─ clue_writer.md            # uses $max_words placeholder
│  │  ├─ clue_judge.md
│  │  ├─ player.md                 # frozen persona-turn prompt ($persona_name, $reading_profile, $miss_limit)
│  │  └─ smoke.md
│  ├─ validation/
│  │  ├─ rules.py                  # exact mirror of check_puzzle.py logic (importable helpers)
│  │  ├─ checks.py                 # provenance, basis, leak, completeness checks
│  │  └─ runner.py                 # run_all_checks(puzzle), subprocess run of official checker
│  ├─ player/
│  │  ├─ personas.py               # frozen persona table (specialty, limit, target)
│  │  ├─ view.py                   # build_player_view(puzzle, articles, persona) — access control
│  │  ├─ solver.py                 # frozen prompt + LLM call + response validation
│  │  ├─ simulator.py              # order → attempts, gave_up, words_solved (deterministic)
│  │  └─ manifest.py               # compute/verify player manifest hash
│  ├─ state/
│  │  ├─ schema.py                 # CreatorState (immutable vs mutable), bounds
│  │  ├─ initial_state.py          # v0 defaults from PRD §10.2
│  │  ├─ patch.py                  # parse/validate/apply bounded patches, hash, diff
│  │  └─ meta_improver.py          # diagnostics builder + LLM patch proposal + fallback no-op
│  ├─ evaluation/
│  │  ├─ metrics.py                # band hits, excess, unsupported solves, aggregates
│  │  ├─ judge_eval.py             # quality scoring aggregation
│  │  ├─ audit.py                  # hash/date/leakage/patch audit checks
│  │  └─ reports.py                # improvement log, eval report, one-pager draft, checker output
│  └─ orchestrator.py              # run_loop, run_final, run_baseline, run_all (checkpoints, manifests)
├─ data/                           # snapshots + raw API responses (gitignored)
├─ runs/
│  └─ release/                     # official run directory (gitignored if it contains raw prompts/bodies)
│     ├─ run_manifest.json
│     ├─ state/v0.json … v5.json
│     ├─ rounds/round-1/{puzzle.json, raw_puzzle.json, plays.json, metrics.json, patch.json, prompts/…}
│     ├─ final/final-1/…           # generation + player traces
│     ├─ baseline/…                # v0 eval-only traces
│     └─ logs/llm_calls.jsonl
├─ state/                          # optional copy of runs/release/state/v0..v5.json for convenience
├─ output/final-1.json … final-3.json
├─ reports/
│  ├─ improvement_log.md / .json
│  ├─ eval_report.md / .json
│  ├─ checker_output.txt
│  └─ one_pager.md
├─ docs/{PRD.md, ARCHITECTURE.md}
└─ tests/
   ├─ fixtures/                    # synthetic articles, fake-LLM scripts/cassettes
   ├─ test_rules_parity.py         # mirror vs official checker on valid + mutated puzzles
   ├─ test_layout.py               # solver correctness, numbering, no unintended runs
   ├─ test_player_simulator.py     # streak/give-up edge cases
   ├─ test_view_leakage.py         # access control + no answer/body leakage
   ├─ test_state_patch.py          # bounds, immutable paths, hashing
   └─ test_pipeline_fake_llm.py    # offline end-to-end with deterministic fake LLM
```

**Design rule:** creator, player and state code import from `schemas.py`; player code imports nothing from `creator/` or `state/`. The player package has no read access to answers except the orchestrator/simulator comparing guesses afterward.

---

## 6. Data Model and Storage

All models are Pydantic v2; serialized JSON uses canonical ordering for hashing (sorted keys, no whitespace variance).

### 6.1 Final Puzzle Schema

Defined in PRD §8 and validated by `check_puzzle.py`. Serializer emits **only** spec fields; internal metadata (basis, evidence spans, article ids, plan deviations, prompt hashes) lives in round/final run records, never in `output/final-*.json`.

### 6.2 Creator State (`state/vN.json`)

```json
{
  "schema_version": 1,
  "version": 0,
  "label": "v0",
  "parent_hash": null,
  "immutable": {
    "target_band": [5, 6],
    "personas": {
      "sports_fan": {"topic": "sports", "miss_limit": 3},
      "entertainment_fan": {"topic": "entertainment", "miss_limit": 4},
      "current_affairs_fan": {"topic": "current_affairs", "miss_limit": 6}
    },
    "player_manifest_hash": "sha256:…",
    "validator_sha256": "sha256:…",
    "date_plan_hash": "sha256:…"
  },
  "policy": {
    "topic_target": {"sports": 3, "entertainment": 3, "current_affairs": 2, "other": 0},
    "body_basis_target": {"sports": 2, "entertainment": 1, "current_affairs": 1, "other": 0},
    "selection_weights": {
      "salience": 0.35, "clueability": 0.25, "source_diversity": 0.15,
      "proper_noun_preference": 0.10, "literal_headline_penalty": 0.15
    },
    "clue_style": {"max_words": 16, "paraphrase": "medium", "tone": "newsy-plain", "gimmicks": false},
    "retry_budget": {"clue_rewrites": 3, "layout_restarts": 20}
  },
  "guidance": {
    "candidate_miner": "",
    "selector": "",
    "clue_writer": ""
  },
  "lessons": [],
  "hash": "sha256:…"
}
```

- `hash` = SHA-256 over the canonical JSON of all fields except `hash`.
- **Mutable vs immutable enforcement:** the patch applier only accepts paths under `/policy/...`, `/guidance/...`, `/lessons`. Before and after every round the orchestrator verifies that `immutable` fields and the player manifest hash are unchanged. `history` is not stored inside the state; it lives in run records and is assembled for the meta-improver prompt.
- Full initial value rationale is in PRD §10.2.

### 6.3 Internal Puzzle Record (creator output before serialization)

```json
{
  "puzzle_id": "round-2",
  "news_date": "2027-01-02",
  "state_label": "v1",
  "grid": ["…9 strings…"],
  "words": [
    {
      "id": "3A", "direction": "across", "row": 3, "col": 1,
      "answer": "ALBUM", "clue": "Surprise midnight release with 11 new songs",
      "topic": "entertainment",
      "source": {"title": "…", "url": "https://…", "published_date": "2027-01-02"},
      "_internal": {
        "article_id": "guardian:music/…",
        "basis": "body",
        "evidence_quote": "…sentence from article body…",
        "in_headline": true,
        "planned_basis": "body",
        "judge_scores": {"accuracy": 2, "fairness": 2, "nontriviality": 2, "clarity_interest": 2, "basis_correct": 2},
        "attempts_in_generation": 1
      }
    }
  ],
  "plan": {"topic_target": {"…": 0}, "body_basis_target": {"…": 0}, "deviations": []},
  "validation": {"mirror_pass": true, "checker_pass": true, "warnings": []}
}
```

### 6.4 Play Log (spec shape)

```json
{
  "persona": "sports_fan",
  "attempts": [{"word": "2D", "guess": "WICKET"}, {"word": "8A", "guess": ""}],
  "gave_up": true,
  "words_solved": 5
}
```

With traces (not serialized into final files): each attempt comes from one sequential solver turn; per-turn traces include the chosen word, guess, confidence, the revealed-letter pattern seen, revealed-letter count, correctness, view hash and raw response. The final log contains only the four spec fields.

### 6.5 Round Record (`rounds/round-N/record.json`)

```json
{
  "round": 2,
  "news_date": "2027-01-02",
  "puzzle_id": "round-2",
  "state_before": {"label": "v1", "hash": "sha256:…"},
  "state_after": {"label": "v2", "hash": "sha256:…"},
  "player_manifest_hash": "sha256:…",
  "metrics": {
    "solved": {"sports_fan": 5, "entertainment_fan": 6, "current_affairs_fan": 4},
    "in_band": {"sports_fan": true, "entertainment_fan": true, "current_affairs_fan": false},
    "band_hits": 2,
    "band_excess": 1,
    "unsupported_solves": 0,
    "reveal_assisted_solves": 2
  },
  "outcome_matrix": [
    {
      "word": "3A", "topic": "entertainment", "basis": "body",
      "access": {"sports_fan": false, "entertainment_fan": true, "current_affairs_fan": false},
      "results": {"sports_fan": "blank_miss", "entertainment_fan": "correct", "current_affairs_fan": "correct"}
    }
  ],
  "meta": {
    "diagnosis": "…", "hypothesis": "…", "changes": [{"op": "replace", "path": "/policy/topic_target/current_affairs", "value": 1}],
    "expected_effect": {"…": "…"}, "applied": true, "fallback_noop": false, "attempts": 1
  }
}
```

### 6.6 Improvement Log Entry

Generated from round records by `evaluation/reports.py` — numbers, statuses, diffs and hashes are code-computed; `diagnosis`, `hypothesis`, `expected_effect` are the meta-improver's text. Markdown format shown in PRD §10.4; JSON format has the same fields for tooling.

### 6.7 Run Manifest (`runs/<run_id>/run_manifest.json`)

`run_id`, timestamps, git commit (if available), Python version, config snapshot + hash, date plan + hash, model IDs/params requested and returned, prompt template hashes, player manifest hash, state hashes `v0…v5`, per-role call counts, token usage, cost, artifact paths, checker outputs, pass/fail flags.

### 6.8 Storage Policy

- `data/news/` and `runs/` are gitignored when they contain raw article bodies, prompts/responses, or API metadata that should not be published.
- Public repo contains: code, configs, docs, tests with synthetic fixtures, `output/final-*.json`, `reports/*`, and optionally a release evidence bundle with hashes + metrics + state snapshots (no full article text). The README explains how to refetch snapshots with your own key.
- `output/final-*.json` is committed and is the exact payload included in the release pack.

---

## 7. Creator Pipeline Design

Entry point: `creator.pipeline.generate_puzzle(news_date, state, snapshot, puzzle_id) -> ValidatedPuzzle`.

### 7.1 Stage 1 — Candidate Mining

**Goal:** a rich, verified, tagged candidate pool from the day's snapshot, with topic/basis feasibility.

**Process:**

1. **Deterministic pre-extraction (code)** per article: candidate tokens from headline + body — capitalised sequences (proper nouns), salient terms (TF-IDF/YAKE-like scoring or spaCy NER if installed), quoted terms, numbers-as-words avoided. Normalize to `^[A-Z]{3,9}$`; reject stopwords and blocklist; dedupe.
2. **LLM extraction (`creator` role, structured output):** given compact article texts (title + lead + selected paragraphs/chunks; up to budget) with article ids, extract 4–10 newsworthy answer candidates per article across the pool, each with: `answer`, `article_id`, `evidence_quote` (verbatim from body), `in_headline` (computed by code check too), `suggested_basis`, `proper_noun`, `salience` 1–5, `clueability` 1–5, `risk` flags. Prompt includes mutable `guidance.candidate_miner`.
3. **Code verification gate:** answer appears as a whole token in the cited article text (case-insensitive word-boundary match, allowing leading/trailing punctuation only); length 3–9; unique after uppercase; evidence quote appears in article text (normalized whitespace) and contains the answer or directly supports it; topic inherited from the article; `in_headline` recomputed deterministically (`answer` token in title). Rejected candidates are logged.
4. **Pool shaping:** cap pool per topic (e.g., 12–16) and total (e.g., 48), keeping highest combined score per (topic, basis-feasibility) bucket so the selector has options for every slot type. Include at least a few headline-literal-answer candidates and body-only candidates per specialist topic.

**Candidate record schema:**

```json
{
  "answer": "TRAILER", "article_id": "guardian:film/…", "topic": "entertainment",
  "source": {"title": "…", "url": "https://…", "published_date": "2027-01-08"},
  "evidence_quote": "…verbatim sentence…", "in_headline": true,
  "proper_noun": false, "salience": 4, "clueability": 5,
  "suggested_basis": "headline", "headline_dependency": "all_terms_in_headline",
  "length": 7, "risk_flags": []
}
```

### 7.2 Stage 2 — Planning, Selection and Layout (coupled)

**Inputs:** pool, `state.policy.topic_target`, `state.policy.body_basis_target`, `selection_weights`, recent answer blacklist (answers used in last N rounds from history), guidance.

**Plan:** expand `topic_target` and `body_basis_target` into 8 slot classes, e.g. for v0: `(sports, body) ×2`, `(sports, headline) ×1`, `(entertainment, body) ×1`, `(entertainment, headline) ×2`, `(current_affairs, body) ×1`, `(current_affairs, headline) ×1`. `other` slots are always `headline` (guardrail). If the pool cannot fill a class, log a deviation and fill from the next-best permitted class (never violating `other` rule; prefer deficits in body→headline direction over headline→body to protect fairness).

**Selection score (code):** weighted sum of normalised features (`salience`, `clueability`, source diversity bonus, proper-noun preference, literal-headline penalty), minus a repeat penalty; bucket-wise ranked lists.

**Coupled search:**

```
for attempt in 1..layout_restarts:
    candidate set S = pick top-ranked candidate per slot (subject to diversity constraints,
                       with deterministic perturbation of ranks on later attempts)
    layout = try_layout(S, timebox)          # §7.3
    if layout: return S + layout
    else: swap the lowest-scoring / troublemaking word for the next candidate in its bucket and retry
report failure with diagnostics if budget exhausted
```

Later attempts use seeded beam/randomisation over bucket choices; the seed is recorded so the same puzzle can be regenerated deterministically from the same pool. If a word set has no valid layout after retries, the selector swaps words from the same bucket first; cross-bucket swaps (still respecting `other` rule) only when logged as a plan deviation.

### 7.3 Stage 3 — Layout Solver (grid truth)

**Hard constraints (must match checker exactly):**

1. 9×9 bounds; cells `A–Z` or `#`.
2. Each of the 8 words placed once, straight, across or down, letters matching crossings.
3. All open cells belong to listed words; union is 4-connected.
4. Derived maximal runs (length ≥ 2, preceded by `#`/edge) equal the 8 placed words — **no unintended runs** of length ≥ 2, hence no accidental adjacent/parallel touching words, no extra 2-letter runs.
5. Every derived run length ≥ 3.
6. IDs/row/col are derived after placement from the grid using the exact numbering rule (row-major starting cells, shared number for across+down at the same start, suffix `A`/`D`).

**Algorithm — deterministic backtracking with incremental validation:**

- Canonicalise: first (anchor) word placed horizontally at the top-left with no translation freedom (symmetry-break across/down and translation; reflection/rotation not needed). Place words in an order chosen by heuristic (longest / most letters / constrained first).
- Recursively place the next word: for each already-placed word and each shared letter, try crossing the new word at that letter position in perpendicular direction (all valid alignments within 9×9). Optionally allow starting a new word only if it crosses an existing word — guarantees connectivity by construction.
- On each tentative placement, run an **incremental grid check** on the local affected row/columns: bounds, letter conflicts, no open-cell adjacency that creates a partial run not explainable by placed words, no maximal run of length ≥ 2 that cannot still become one of the remaining words; keep node count bounded.
- On completion, run the **final derived-runs check** (same logic as `check_puzzle.run`): set of runs must equal placed words; connectivity BFS; dimensions. Reject and backtrack otherwise.
- Deterministic node/time limit per word set (config, e.g., 50k nodes / 3s). Outer selection loop handles new word sets as in §7.2.
- **Fallback/upgrade path:** if real-day success with 8-word sets is low, replace the outer selection+crossing search with an OR-Tools CP-SAT model: boolean placement variables `place[w,r,c,o]`, exactly 8 words selected, at most one placement per word, cell letter consistency, and open-cell/run constraints encoded via cell-open variables + run-endpoint indicators; validate all solutions with the derived-runs checker before accepting. The checker remains the authority either way.

**Output:** placement per word; `grid` strings; derived `id`, `direction`, `row`, `col`; placement metadata. Numbering is computed from the grid, never assigned ad hoc.

### 7.4 Stage 4 — Clue Writing

Per word (one call per word or batched per puzzle with clear per-word schema; per-word calls simplify repair and keep context focused):

**Inputs:** answer, topic, planned basis, source headline, source body (or the most relevant paragraphs + evidence quote), state `guidance.clue_writer`, `lessons`, `clue_style`, validation constraints ("clue must not contain the answer in any form; no gimmicks; ≤ N words; every asserted fact must come from this article").

**Basis contract:**

- `headline` basis → the clue must be answerable from the headline alone plus ordinary general knowledge; preferably the clue paraphrases the headline fact rather than quoting the headline verbatim with a blank.
- `body` basis → the clue must hinge on a fact that is in the article body and **not** in the headline; the writer must return the supporting `evidence_quote`. For `other`-topic words, only `headline` basis is allowed.
- The writer returns JSON: `clue`, `basis`, `evidence_quote`, `answer_in_headline` (informational), `rationale`.

**Deterministic post-checks (code):** schema valid; word count; leak check (PRD §8.2/FR-5.2 exact normalisation); evidence quote present in the cited snapshot body; for `body` basis, a deterministic overlap guard verifies the evidence sentence is not essentially the headline (full semantic check is delegated to the judge).

### 7.5 Stage 5 — Independent Judge and Repair Loop

`quality_judge` is a separate LLM call (prefer different model; temperature ~0) receiving the clue, answer, source headline + body, article title, and the claimed basis, but not the creator's rationale. It returns for each clue:

- `accuracy` 0–2 (all asserted facts in article; no misleading implication),
- `fairness` 0–2 (one defensible answer; not ambiguous, not a trick),
- `nontriviality` 0–2 (not a headline verbatim blank; not leaked),
- `clarity_interest` 0–2 (reads like a real clue),
- `basis_correct` boolean + `basis_judged` (`headline`/`body`), with a short rationale.

**Acceptance:** accuracy = 2, fairness ≥ 1, nontriviality ≥ 1, basis_judged == planned basis (or explicit creator-applied reclassification within plan bounds). Otherwise the clue is sent back to the writer with the judge's reasons as structured errors (≤ `clue_rewrites`, default 3). If a clue still fails, the whole word is marked unusable and selection swaps it for the next candidate in its bucket (bounded swaps); persistent failure fails the run loudly.

**Basis reclassification nuance:** if the writer planned `body` but the judge says the clue is actually `headline`-answerable, the creator may either rewrite it to genuinely depend on a body fact or count it as a plan deviation (topic/basis targets are goals, not hard checker rules). The deviation is logged and shown to the meta-improver. `other` body-basis is never allowed.

### 7.6 Stage 6 — Validation and Acceptance

1. Mirror rules (`validation/rules.py`) on the assembled puzzle: grid, runs, ids, connectivity, word count/uniqueness, clue leak, source fields, topics, plays (later).
2. Extra checks (`validation/checks.py`): answer token present in source article, evidence quote present, source date match, URL scheme/canonical, basis tags, other-rule, quality thresholds, unique source/answer diversity stats, recent-repeat check.
3. Serialize candidate puzzle to temp file and invoke the **official** `check_puzzle.py` via subprocess (or import `check` and still run the CLI at acceptance) → must pass.
4. On any failure, return structured errors to the responsible stage; bounded budget; never emit an accepted puzzle that has not passed both layers.

---

## 8. Player Architecture

### 8.1 Sealed Package and Manifest

`player/` contains personas table, view builder, solver prompt/call, simulator and manifest. At freeze time (before round 1):

```
player_manifest = {
  "schema_version": 1,
  "code_hashes": {sha256 of each file in player/},
  "prompt_hashes": {sha256 of system+user templates},
  "personas": {"sports_fan": {"specialty": "sports", "miss_limit": 3}, ...},
  "model": {"requested_id": "claude-haiku-5-5", "provider": "opencode-go", "effort": "low", "max_tokens": ...},
  "attempt_policy": "sequential_choose_next_with_crossing_letter_reveals",
  "reveal_rule": "letters_of_correctly_solved_words_only",
  "manifest_hash": "sha256:…"
}
```

- Hash is stored in `state.immutable.player_manifest_hash` at `v0` and checked against a recomputation before every play.
- Any change to player files/prompts/params breaks the hash and aborts the run.
- Player model calls do not receive the creator's or state's context.

### 8.2 Access-Controlled View Builder (with crossing-letter reveals — D6)

The player chooses and attempts words **one at a time**. After each correct solve, its letters become visible at crossing cells of words not yet attempted; wrong or blank attempts reveal nothing. The view builder computes those patterns from the solved set only.

```python
def word_cells(word) -> list[tuple[int, int]]:
    """(r, c) cells occupied by a word, derived from row, col, direction, len(answer)."""

def revealed_pattern(word, solved_words, grid) -> str:
    """Letters at this word's cells that belong to correctly solved words; '_' elsewhere."""
    revealed: dict[tuple[int, int], str] = {}
    for sw in solved_words:
        for cell, ch in zip(word_cells(sw), sw.answer):
            revealed[cell] = ch
    return "".join(revealed.get(cell, "_") for cell in word_cells(word))

def build_turn_view(puzzle, snapshot, persona, solved_ids, attempted_ids, streak) -> dict:
    solved_words = [w for w in puzzle.words if w.id in solved_ids]
    remaining = []
    for w in puzzle.words:
        if w.id in attempted_ids:                 # solved or already missed: not attempted again
            continue
        article = snapshot.article(w._internal.article_id)
        remaining.append({
            "id": w.id,                           # e.g. "3A"
            "clue": w.clue,
            "length": len(w.answer),
            "source_headline": article.title,
            "source_body": article.body_text if w.topic == persona.specialty else None,
            "pattern": revealed_pattern(w, solved_words, puzzle.grid),   # e.g. "__R___"
        })
    return {
        "persona": persona.name,
        "misses_so_far": streak,
        "miss_limit": persona.miss_limit,
        "remaining": remaining,
    }
```

- **Never included:** answers or unrevealed grid letters of unsolved/unattempted words, `topic` label, `basis`, `evidence_quote`, source URL, creator plan/state, prior rounds, other personas' views/guesses, explicit verdicts ("correct"/"wrong").
- **What may appear:** only letters contributed at cells of words the persona has already solved correctly. A fresh puzzle has all `_` patterns. Solved and missed words drop out of `remaining`; the next view simply shows fewer clues and any newly revealed letters. The model receives no explicit right/wrong message.
- **Headline-only** means only `title`; standfirst/`trailText`/snippet are not included anywhere in the player view. (`trailText` may help the creator mine candidates but is not given to the player.)
- **Full read** means `title` + cleaned `body_text`.
- Sanitisation is enforced by construction (explicit view schema) and by tests: serialize the view and assert it contains no answer-key/creator fields and no unrevealed grid letters; for each persona/topic pair, assert body text appears only when specialty matches; assert patterns equal the grid only at cells shared with correctly solved words. Log each turn's view hash (not the full text) in the play trace.
- **Per-play game state** (solved ids, attempted ids, streak, current view) exists only inside one persona's play of one puzzle; none of it carries over to another persona or puzzle (no memory; the player is frozen).

### 8.3 Frozen Solver Contract (one attempt per turn)

- **Input per turn:** immutable system prompt + the current turn view JSON (as user content). The prompt (frozen in the manifest) tells the persona:
  - its reading rules (full articles only for specialist topics; other clues headline only; never pretend to have read a hidden body);
  - that `pattern` shows only letters from words it has already solved correctly (`_` = unknown), and that it should use them;
  - to choose the remaining clue it is most likely to answer correctly **now** (including solving clues that unlock helpful crossing letters), give that one word and a guess; if it does not know, still choose the next word with `guess: ""`;
  - that it never sees the answer key or unrevealed letters.
- **Output schema (validated strictly, per turn):**

```json
{"word": "3A", "guess": "ALBUM", "confidence": 78}
```

- `word` must be the id of one of the remaining (not yet attempted) words; `guess` is uppercase `A–Z` (no spaces) or `""`; `confidence` is an integer 0–100. Invalid output is retried (bounded) with schema errors; still invalid → fail the play/run (never skip a persona or fabricate an attempt).
- **Sequential turns:** the orchestrator calls the solver once per attempt, at most 8 calls per persona per puzzle. The view for turn *t+1* is rebuilt by code after applying turn *t*'s outcome, so crossing-letter reveals are available on later turns. The LLM never receives an explicit verdict; it only sees the next view (fewer remaining clues; any newly revealed pattern letters).
- **Attempt policy:** choosing the next word adaptively from the remaining set, with reveals, is the frozen policy (`sequential_choose_next_with_crossing_letter_reveals`). It cannot be tuned between rounds.
- **Reasoning traces:** any brief rationale returned alongside the structured output is logged for diagnostics only, never carried to later turns beyond the game state, and never included in the final JSON.

### 8.4 Deterministic Simulator with Reveals

```python
LIMITS = {"sports_fan": 3, "entertainment_fan": 4, "current_affairs_fan": 6}

def simulate_play(puzzle, snapshot, persona, solver):
    limit = LIMITS[persona.name]
    streak = 0
    solved: set[str] = set()
    attempted: set[str] = set()
    attempts: list[dict] = []
    traces: list[dict] = []

    while len(attempted) < len(puzzle.words) and streak < limit:
        view = build_turn_view(puzzle, snapshot, persona, solved, attempted, streak)
        choice = solver(view)                         # frozen LLM call; {"word", "guess", "confidence"}
        remaining_ids = {w.id for w in puzzle.words if w.id not in attempted}
        if choice["word"] not in remaining_ids:
            raise InvalidChoice(choice)               # retried inside solver wrapper
        word = puzzle.word(choice["word"])
        seen = {c["id"]: c for c in view["remaining"]}[word.id]
        attempted.add(word.id)
        attempts.append({"word": word.id, "guess": choice["guess"]})
        correct = (choice["guess"] == word.answer)
        if correct:
            solved.add(word.id)
            streak = 0
        else:
            streak += 1
        traces.append({
            "word": word.id, "guess": choice["guess"], "confidence": choice["confidence"],
            "pattern_seen": seen["pattern"],
            "revealed_letters": sum(ch != "_" for ch in seen["pattern"]),
            "correct": correct, "streak_after": streak, "view_hash": view_hash(view),
        })

    play = {
        "persona": persona.name,
        "attempts": attempts,
        "gave_up": streak >= limit,
        "words_solved": len(solved),
    }
    return play, traces
```

- Patterns in every view come from `revealed_pattern`, which reads letters **only from `solved`**; wrong/blank guesses never reveal letters, and solved words drop out of `remaining` (their letters persist in crossing patterns of remaining words).
- Loop exits when all 8 words have been attempted or `streak >= limit`. `gave_up = (streak >= limit)` is evaluated at the end; hitting the limit on the 8th (last) attempt still yields `gave_up: true`, matching the checker and the sample.
- Before attaching logs, code asserts: valid remaining-word choices; no duplicate words; no attempts after give-up; `gave_up == (streak >= limit)`; `words_solved` matches distinct correct answers; all 8 attempted unless gave up. Then the official checker validates the full puzzle.
- `play_puzzle(puzzle, snapshot, persona)` returns the spec play log plus the full trace (per-turn view hash, pattern seen, revealed-letter count, choice, confidence, correctness, raw response, token usage) for round records and diagnostics.

### 8.5 Leakage and Integrity Tests

- `test_view_leakage.py`: on a fresh puzzle every `pattern` is all `_`; after solving a chosen subset, every letter in every pattern equals the puzzle grid letter at that cell **only if** that cell belongs to a solved word; no unrevealed grid letter or answer key appears in any view; for non-specialty words body text never appears; serialized views contain no creator/state/internal metadata.
- `test_player_simulator.py` (with a scripted fake solver): correct solve reveals crossing letters to later views; wrong/blank guess reveals nothing and removes the word from remaining; solved word not re-offered; limit reached mid-game and on the last word; `gave_up`/`words_solved` computed by code; sample/replay edge cases pass.
- The solver module cannot import creator/state/validation modules (enforced by a test inspecting imports or package boundary).
- Manifest hash verification before each persona's play (up to 15 loop persona-plays + 9 final + 9 baseline, i.e. 33 plays; each play may make up to 8 solver calls).
- Audit script rechecks stored turn views/prompts: no full body text in headline-only clues; no pattern letter sourced from an unsolved word; player manifest hash identical everywhere.

---

## 9. Self-Improvement Architecture

### 9.1 Loop Sequence

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant S as CreatorState
    participant C as Creator
    participant V as Validator + Checker
    participant P as Frozen Player
    participant M as Meta-Improver
    participant R as Round Records / Log

    O->>S: load v(r-1), verify hash + immutable fields
    O->>C: generate(date D_r, state v(r-1), snapshot)
    C-->>O: internal puzzle record
    O->>V: mirror + official checker + quality gates
    V-->>O: PASS
    O->>P: play(puzzle, snapshot) × 3 personas (manifest hash verified)
    P-->>O: 3 play logs + traces
    O->>V: attach plays → full puzzle → checker PASS
    O->>O: compute metrics + outcome matrix
    O->>M: state + diagnostics + history + allowed-edit spec
    M-->>O: diagnosis + bounded patch proposal
    O->>S: validate patch → apply → v(r) + hash; fallback no-op if invalid
    O->>R: write round record + code-generated log entry
```

The loop is strictly sequential; each round depends on the updated state and the previous history. Wall-clock per round is a few minutes (LLM-bound); parallelising rounds would violate the causal loop.

### 9.2 Diagnostics Builder (code)

Before calling the meta-improver, code computes:

- Per persona: `words_solved`, `in_band`, `excess`, `gave_up`, attempts count; listed attempts with word id/order, the revealed-letter pattern seen at that attempt (and count), whether correct, and if incorrect whether it was a blank or a wrong guess.
- Per word: topic, basis, source, headline-literal flag, `access` per persona (specialty match), outcome per persona, whether the solve was reveal-assisted, and the clue text.
- Aggregate: `band_hits`, `band_excess`, `unsupported_solves` (correct with no body access and zero revealed letters) and `reveal_assisted_solves` (correct with at least one revealed letter) lists.
- History: last rounds' states, changes, outcomes, and current trajectory (band hits/excess per round) — enough to notice oscillation or ineffective changes.

This structured evidence (not raw free-text alone) goes into the meta-improver prompt.

### 9.3 Patch Protocol and Guardrails

**Meta-improver LLM output schema:**

```json
{
  "diagnosis": "max ~120 words",
  "hypothesis": "max ~120 words",
  "changes": [
    {"op": "replace", "path": "/policy/body_basis_target/sports", "value": 1},
    {"op": "append", "path": "/lessons", "value": "max ~220 chars"}
  ],
  "expected_effect": {"sports_fan": "…", "entertainment_fan": "…", "current_affairs_fan": "…"}
}
```

**Allowed operations/paths (whitelist):**

| Path | Ops | Constraints |
|---|---|---|
| `/policy/topic_target/<topic>` | replace | integer 0–8; all four topics sum to 8 |
| `/policy/body_basis_target/<topic>` | replace | integer; `0 ≤ v ≤ topic_target[topic]`; `other` must remain 0 |
| `/policy/selection_weights/<name>` | replace | 0.0–1.0; weights sum to 1.0 (±0.001) |
| `/policy/clue_style/<key>` | replace | enumerated/numeric bounds (`max_words` 8–24; tone/paraphrase enums) |
| `/policy/retry_budget/<key>` | replace | bounded integers (clue_rewrites 1–5; layout_restarts 5–50) |
| `/guidance/<stage>` | replace | string ≤ 800 chars; stages: candidate_miner, selector, clue_writer |
| `/lessons` | append / remove | ≤ 12 lessons, each ≤ 240 chars, deduped case-insensitively; remove matches exact text |

- Max 5 changes per round (including lesson ops); no-op patch allowed when evidence is inconclusive (diagnosis still logged).
- Patch validation is pure code; on failure the error list goes back to the meta-improver (≤ 2 retries), then the orchestrator records a **fallback no-op** state (`v(r)` same content, version incremented, logged reason) so the pipeline continues.
- State hash chain: `v(r).parent_hash = v(r-1).hash`; state snapshot immutable on disk.
- **Immutable guard:** orchestrator recomputes player manifest hash, validator hash, date-plan hash and immutable block each round and compares to `v0`; mismatch aborts the run.
- The meta-improver never sees final dates, snapshots, or outputs; prompts state this explicitly, and the orchestrator simply does not pass them. Logs are audited.

**Why bounded state-patching instead of code or free-form prompt rewriting:** it is the smallest mechanism that genuinely changes the creator's future behaviour, while remaining interpretable, reversible, testable, and safe to run unattended. Replacement of whole prompts is deliberately limited to bounded `guidance` blocks; the JSON-schema and safety instructions are immutable code-side guardrails, so self-edits cannot break output contracts or weaken safety rules.

### 9.4 Meta-Improver Prompt Contents

1. Role: "You are the NewsWeave creator's improvement strategist. You may change only the policy and guidance listed. The player, rules, target band and validator are fixed. Diagnose why each persona ended outside 5–6 and choose at most 4–5 targeted changes likely to move all personas into band on tomorrow's different news."
2. Evidence: metrics summary, outcome matrix, per-word clue/basis/access table, state `policy`/`guidance`/`lessons`, history (previous changes and their outcomes).
3. Strategy hints (in prompt, not output): prefer one lever with a clear mechanism; use history to avoid repeating ineffective changes; revert lessons/changes that coincided with decline; remember each round is one new day's news and noise is high — do not overfit one word; keep fairness rules.
4. Output schema + allowed paths + bounds; explicitly forbid touching immutable fields, mentioning final dates or answers of future puzzles (impossible — not provided).

### 9.5 Improvement Log Generation

`evaluation/reports.py` renders both Markdown and JSON from round records after each round completes (append-write). Entry includes: round number, news date, puzzle id, state before/after + hashes, per-persona solved/target/status/attempts/gave_up, diagnosis/hypothesis/expected_effect (LLM text), applied changes as field-level old→new, whether fallback no-op occurred. Round 5 entry records the `v4 → v5` changes (final creator). A summary section at the end aggregates the trajectory and points to the held-out comparison in `eval_report.md`.

---

## 10. Orchestration and CLI

### 10.1 Configuration

`configs/release.yaml` (runtime dates are filled in when a release run is prepared; no calendar dates are fixed in these docs):

```yaml
run_id: release
news:
  source: guardian
  timezone: UTC
  min_articles_per_topic: {sports: 10, entertainment: 10, current_affairs: 10, other: 6}
  max_articles_per_topic: 12
  min_body_words: 80
  body_char_limit: 8000
  guardian_page_size: 20
dates:
  release_date: "<YYYY-MM-DD>"                    # day the release pack is finalized/sent; set at release time
  loop:  ["<D1>", "<D2>", "<D3>", "<D4>", "<D5>"] # 5 distinct dates, before the final dates
  final: ["<F1>", "<F2>", "<F3>"]                 # 3 unseen dates; F3 = release_date - 1; disjoint from loop
llm:
  provider: opencode-go
  base_url: https://opencode.ai/inference/go/openai/v1
  creator: {model: "deepseek-v4.1-flash", effort: high, temperature: 0.3}
  judge:   {model: "claude-haiku-5-5", effort: low}            # model B (shared with player); no temperature param
  meta:    {model: "deepseek-v4.1-flash", effort: high, temperature: 0.2}   # model A; same as creator, separate prompt
  player:  {model: "claude-haiku-5-5", effort: low}            # model B; frozen; no temperature param
budgets:
  max_list_price_usd: 20       # tracked from usage.opencode.allowance / list_cost
  max_calls_per_day: 40
```

`config.py` validates: 5 distinct loop dates ascending; 3 distinct final dates chronological; final last = `release_date` − 1 day; disjoint sets; all parseable dates; no final date earlier than any loop date (warn/fail if interleaved unexpectedly); `OPENCODE_API_KEY` present in env (not in YAML); pinned model IDs present; role settings compatible with model capabilities (e.g., no temperature sent to Claude Haiku 5.5). The date sets are runtime inputs, not product constants. **All of these dates are news publication dates, not execution dates:** the Guardian adapter fetches archived articles by publication date, so the entire loop (5 rounds on 5 news dates) and the final run (3 unseen news dates ending the day before `release_date`) can execute back-to-back in a single day, typically on `release_date` after the previous day's news is complete.

### 10.2 CLI Commands

| Command | Behaviour |
|---|---|
| `newsweave doctor [--online] [--date D]` | Offline: validate config, topic map and checker parity on the sample. Online: verify the configured models in the Go catalogue, run a tiny structured-output smoke call for each role (verifies auth, headers, schema mode, usage fields) and a one-query Guardian smoke for `bodyText` |
| `newsweave fetch --date D [--source guardian] [--force-new-version]` | Fetch/normalize/validate/write snapshot; idempotent (existing snapshots are verified and reused, never overwritten) |
| `newsweave draft --date D [--seed N] [--puzzle-id ID] [--out PATH]` | Run creator v0 on an existing snapshot (mine → select → layout → clue → judge → repair); print the draft grid/clues and save the internal draft record under `runs/drafts/<date>/draft.json` (no plays yet) |
| `newsweave play --date D [--draft PATH] [--manifest PATH] [--out PATH] [--traces-out PATH]` | Load the draft + snapshot, create/verify `runs/player/manifest.json`, play all three personas sequentially with crossing-letter reveals, write `played.json` (schema-exact puzzle with plays) + `played_traces.json`, and validate with mirror + extra + official `check_puzzle.py` |
| `newsweave validate <files...>` | Mirror validator + official checker subprocess; prints PASS/FAIL details |
| `newsweave loop --config configs/release.yaml [--resume]` | Freeze player manifest if first run, initialize `v0`, run 5 rounds, write state `v0..v5`, records and improvement log. Does **not** fetch or read final dates |
| `newsweave final --config configs/release.yaml --run-id release` | Requires complete `v5` loop run; fetches final snapshots if absent (after loop); runs creator `v5` on final dates; plays; validates; writes `output/final-*.json` |
| `newsweave evaluate --config configs/release.yaml --run-id release` | Runs `v0` baseline on the same final dates/snapshots/player; computes comparison, judge aggregation, audit; writes `reports/eval_report.*`, `reports/checker_output.txt`; refreshes one-pager draft |
| `newsweave run-all --config configs/release.yaml [--run-id release]` | `loop` → `final` → `evaluate` in one command; the release path (requires `release_date` and both date lists in config) |
| `newsweave inspect --run-id release` | Human-readable status: dates, state versions, metrics table, artifacts, cost |

Exit codes are non-zero on any failed gate. Logs are structured JSONL to stdout/file; the improvement log is always written for completed rounds (partial round failures are clearly marked and never counted as complete rounds).

### 10.3 `run-all` Flow (exact order)

```
validate_config_and_dates()                      # asserts disjoint, final[-1] == release_date - 1
assert_env_keys()
run_dir = runs/<run_id>; refuse overwrite unless new run_id / --reset-run
player_manifest = build_and_freeze_player_manifest()          # hashes code/prompts/params
state = initial_state(v0, player_manifest, validator_hash, date_plan_hash); save v0
for r in 1..5:
    date = dates.loop[r-1]
    snapshot = ensure_snapshot(date)             # loop dates only
    puzzle = creator.generate(date, state, snapshot)            # validated inside
    play = player.play_all(puzzle, snapshot)                     # manifest verified, views sanitized
    full = attach_plays(puzzle, play); assert checker(full) PASS
    metrics, matrix = compute_metrics(full)
    patch = meta.propose(state, diagnostics=..., history=...)
    new_state, applied = apply_patch(state, patch, history)
    save state/v{r}.json, rounds/round-r/*, append improvement log
    state = new_state
final_state = state                                             # v5
for i, date in enumerate(dates.final):           # final dates fetched ONLY now
    snapshot = ensure_snapshot(date)             # must be complete for news_date
    puzzle = creator.generate(date, final_state, snapshot, puzzle_id=f"final-{i}")
    play = player.play_all(puzzle, snapshot)
    full = attach_plays(puzzle, play); assert checker(full) PASS
    write output/final-{i}.json (spec-only fields)
run official checker on output files → reports/checker_output.txt
# evaluation-only baseline (same final snapshots, same frozen player)
for i, date in ...:
    p0 = creator.generate(date, v0, snapshot, puzzle_id=f"baseline-{i}")
    play0 = player.play_all(p0, snapshot); record metrics/quality (no feedback)
eval_report = compare(v0, v5) + judge + audit(); write reports
```

Notes:

- Loop code paths receive only loop snapshots; final snapshots are fetched only after `v5` is frozen. This makes "unseen final days" true by construction, not just by convention.
- **Same-day execution is the default:** no part of the loop waits for calendar days to pass — state `v(r)` is what advances the "day". News dates are distinct archived publication dates; execution can happen in one sitting on `release_date`, with all roll-ups and final files produced from that single `run-all`.
- `--resume` (if implemented) only resumes an interrupted `run-all` from the next incomplete round using saved state/snapshot; final outputs are regenerated only from the same frozen `v5` and snapshots (LLM calls are re-executed; raw responses recorded). If exact replay is needed, cached raw responses can be reused; the manifest records which calls were cached.
- The baseline run (`v0`) is evaluation-only; its metrics never feed the meta-improver or alter state.
- The final run must happen after the day-before-release news is complete (practically: on `release_date` after the previous day's news has been published; timezone documented in config).

### 10.4 Artifact Paths for the Official Release Run

| Artifact | Path |
|---|---|
| State versions | `runs/release/state/v0.json … v5.json` (canonical); optional convenience copy at `state/v0.json … v5.json` |
| Round records | `runs/release/rounds/round-{1..5}/record.json` (+ puzzle, plays, traces, prompts, patch) |
| Final JSONs (release files) | `output/final-1.json`, `output/final-2.json`, `output/final-3.json` |
| Final run traces | `runs/release/final/final-{1..3}/…` |
| Baseline traces | `runs/release/baseline/…` |
| Run manifest | `runs/release/run_manifest.json` |
| Improvement log | `reports/improvement_log.md`, `reports/improvement_log.json` |
| Eval report | `reports/eval_report.md`, `reports/eval_report.json` |
| Checker output | `reports/checker_output.txt` |
| One-pager | `reports/one_pager.md` (or `docs/one_pager.md`; exportable as PDF/plain text for the release pack) |

The PRD acceptance checklist references `runs/release/state/v0.json … v5.json`; a convenience copy at `state/` is optional and mentioned in the README.

---

## 11. Evaluation Architecture

### 11.1 Metric Definitions (pure functions in `evaluation/metrics.py`)

For persona `p` with solved count `s_p` and target band `[L, U] = [5, 6]`:

- `in_band(p) = 1 if L ≤ s_p ≤ U else 0`
- `excess(p) = max(0, L − s_p) + max(0, s_p − U)` (0 in band; positive = too hard/too easy distance)
- `band_hits = Σ_p in_band(p)` (0–3 per puzzle; 0–9 across 3 finals)
- `all_in_band = (band_hits == 3)`
- `unsupported_solves = # {(p, w): guess correct AND w.basis == "body" AND p.specialty != w.topic AND revealed_letters_at_attempt == 0}`
  - Correct on a body-basis clue by a persona that had neither the body nor any revealed crossing letter → derived from prior knowledge/guess; diagnostic for leakage/player overreach, not an automatic failure.
- `reveal_assisted_solves = # {(p, w): guess correct AND revealed_letters_at_attempt > 0}`
  - Correct solves helped by letters revealed from previously solved crossing words (includes specialist solves whose word had crossing letters already showing). Reported alongside `unsupported_solves` so the report shows how much of the player's performance comes from reading access versus grid help.
- `attempts_used`, `gave_up`, and per-attempt revealed-letter count patterns (descriptive; traces in run records).
- Quality: per clue judge scores 0–2 each; aggregate mean per criterion; count of accuracy failures (`accuracy < 2`).

### 11.2 Evaluation Runs

1. **Loop trajectory (in-sample):** per round 1–5: solved per persona, band hits, excess, state changes. Plotted as a markdown table (and JSON). Shows process, not generalization proof.
2. **Held-out comparison (primary):** `v0` vs `v5` on the 3 final dates, same snapshots, same frozen player manifest. Table: per final date, per persona v0/v5 solved; puzzle band hits/excess; aggregate Δ. Primary claim direction: `band_hits(v5) > band_hits(v0)` and/or `mean_excess(v5) < mean_excess(v0)` with quality not lower.
3. **Quality judge:** compare mean scores v0 vs v5 across final clues; hard check zero accuracy failures for v5 finals; list any failures.
4. **Audit checks (must pass):**
   - one player manifest hash across all loop/final/baseline plays;
   - loop round records contain no final-date snapshots/URLs/answers;
   - state hashes chain correctly (`parent_hash`), patches whitelisted, immutable blocks unchanged across v0..v5;
   - final files schema-exact (no extra keys) and pass the original checker;
   - each play re-simulated from its stored turn traces (choices/guesses/solved set) matches the recorded log;
   - no answer key or unrevealed grid letter in any player turn-view serialization; every pattern letter is traceable to a correctly solved crossing word at that turn (test + audit);
   - improvement log has 5 entries with non-empty changes/diagnosis.
5. **Human spot-check:** the operator reads all 24 final clues and checks accuracy/fairness/enjoyment against sources; notes go into one-pager. (Not automatable.)

### 11.3 Reporting and One-Pager Inputs

`reports.py` emits into eval report: trajectory table, held-out comparison table, quality table, audit pass/fail, cost/tokens, limitations (small n; single rollout; LLM nondeterminism; simulated personas). `one_pager.md` is drafted from these facts (key choices, rejected alternatives, what the creator learned per round, whether it improved, where the player is unlike a real person) and then edited for concision/voice by the human; every claim traceable to a report.

---

## 12. Reliability, Security, and Cost

### 12.1 Reliability

- **Bounded retries everywhere:** LLM schema failures, HTTP failures, clue rewrites, layout restarts, patch validation retries. Every retry is logged with reason.
- **Fail closed:** no invalid puzzle, incomplete play set, stale snapshot, hash mismatch or leaked field ever produces an accepted artifact. Partial artifacts are clearly quarantined under `runs/.../failed/`.
- **Snapshots:** write-once; manifest hash verified on every read; snapshot dates validated; refetch for final dates forbidden after their first use.
- **Idempotent fetch/validate:** commands can be rerun safely; new official runs use a new `run_id`.
- **Time handling:** all date comparisons use canonical `YYYY-MM-DD`; timezone is explicit in config and snapshot; final date completeness check fails early if the day's snapshot is thin or missing.
- **Model deprecation:** pinned IDs recorded; a startup check verifies provider's returned model matches request and fails/warns loudly on mismatch.

### 12.2 Security and Prompt Injection

- API keys only in `.env` / environment; never logged, never committed; `.env.example` lists names only.
- News articles, headlines, and player responses are **untrusted data**: wrapped in delimiters, with system instructions to treat them as data and ignore embedded instructions; LLM output always parsed against Pydantic schemas; no LLM output is executed as code or used to build filesystem paths/shell commands.
- Meta-improver edits are whitelisted JSON patches; it cannot write arbitrary files or code.
- Player prompt: no secrets, no answer key, no unrevealed grid letters, no creator state, no internal metadata; revealed patterns are generated by code solely from the set of correctly solved words.
- HTML/body text sanitized to plain text before storage/prompting; no markdown/script execution.
- Prompt/log files stored under gitignored run dirs; public repo contains no secrets or full third-party article bodies.

### 12.3 Copyright and Data Hygiene

- Snapshot bodies are stored locally for processing and excluded from the public repo. Public artifacts include generated clues, source titles/URLs (as required by the puzzle format), metrics, hashes and state.
- Final JSON correctly attributes each clue to its source article (`title`, `url`, `published_date`).
- README explains that rerunning requires the user's own API keys and that snapshots are not redistributed.

### 12.4 Usage, Cost and Latency (OpenCode Go; default cap USD 20 list-price-equivalent)

- Guardian API: free developer tier, ~10–25 calls per date with per-section queries (within the free daily quota; check current limits).
- LLM calls per day: candidate mining 1–4 (batched), clue writing up to 8 (+ repairs 0–8), judge 1–8, **sequential player up to 24** (3 personas × at most 8 attempts; fewer when a persona gives up early), meta 1 (loop only) → typically **35–50 calls/day**, up to ~55 with repairs. Across 5 loop days + 3 final days + 3 baseline days (11 puzzle-days) that is roughly **400–600 calls**, of which up to ~260 are player turns. Player turns are compact (only remaining clues, their allowed text and patterns) and run on the frozen second model (`claude-haiku-5-5`, shared with the judge) with one stable Go session per persona-play for prompt caching.
- Wall-clock: still minutes per day, but sequential turns add round trips; whole run unattended in roughly **35–90 minutes** depending on Go/upstream latency and how many attempts each persona needs (hard upper bound: 11 puzzle-days × 24 player attempts).
- Usage: the OpenCode Go subscription covers this workload; the ledger records `usage.opencode.allowance` and `list_cost` per call. Rough planning estimate: **$1–$5 list-price-equivalent for the entire `run-all`** (creator + meta on the $100-allowance DeepSeek model; judge + player on the $15-allowance Claude model, whose combined call volume uses well under $0.50 list-equivalent). The default **USD 20 list-price-equivalent cap** (`budgets.max_list_price_usd`) covers creator generation, the baseline and the sequential player with headroom; warn at 70%, fail closed at 100%. DeepSeek weekday peak multipliers (×2) are charged by Go and appear directly in `allowance`. If the cap approaches, use cheaper models or trim repair budgets before the run, or raise the cap deliberately (log the decision). If Go's 5-hour/weekly windows ever bind (most likely on a $15-allowance model), wait for reset, use a free model, or enable Use balance.

---

## 13. Testing Strategy

| Level | Focus | Examples |
|---|---|---|
| Unit — rules parity | Mirror validator equals official checker | Run both on `sample_puzzle.json` (PASS), every error case (bad grid size/chars, extra/missing run, mismatched id/row/col, disconnected, duplicate answer, clue contains answer, bad topic, wrong source date, url not http, play errors: unknown word, attempts after give-up, wrong `gave_up`, wrong `words_solved`, missing persona) |
| Unit — layout | Solver correctness & completeness | Numbering for shared start cells; no unintended 2-letter/adjacent runs; connectivity; known 8-word sets place successfully; unsolvable sets fail cleanly; deterministic with seed |
| Unit — simulator | Every streak/give-up/reveal edge | blank miss; wrong guess; correct resets; limit reached mid-list; limit reached on last word → `gave_up=true`; sample yields 5/6/5 and `gave_up` true/false/false; never attempts after limit; correct solve reveals crossing letters on the next turn; wrong/blank reveals nothing and removes the word; solved/missed words never re-offered; fully revealed pattern case |
| Unit — view/leakage | Access control & reveals | fresh puzzle has all-`_` patterns; after solving a subset, pattern letters equal grid letters only at cells of correctly solved words; body text only for specialty topics; answer key/unrevealed grid letters never in view; headline-only has no standfirst; solver module import boundary |
| Unit — state/patch | Guardrails | Sum constraints, bounds, immutable path rejection, lessons limits, hash chain, fallback no-op, idempotent load/save |
| Unit — metrics | Definitions | band/excess/band_hits examples; unsupported vs reveal-assisted classification with revealed-letter counts; aggregate math |
| Integration (offline) | Full pipeline with fake LLM + synthetic articles | Scripted fake LLM responses run loop (5 fixtures) and final; produces schema-valid outputs; official checker passes; improvement log has 5 entries; failure paths (invalid clue → repair; invalid patch → fallback) covered |
| Integration (live smoke, optional/manual) | Real APIs on one date | Fetch snapshot; generate one valid puzzle; play; validate. Not in CI (keys/cost) |
| End-to-end release | The actual run | `run-all` on release dates; original checker on final files; audit checks; human clue review |
| CI | `pytest` + `check_puzzle.py sample_puzzle.json` + `newsweave validate` on committed final outputs | Runs offline, no keys needed; synthetic fixtures only |

**Test data:** `tests/fixtures/` holds invented news articles (clearly synthetic, no real-article redistribution), fake-LLM scripts/cassettes keyed by prompt hash for deterministic offline tests, and the official sample puzzle.

---

## 14. Key Trade-offs and Rejected Alternatives

| Decision | Recommended | Rejected / deferred alternative | Why |
|---|---|---|---|
| Grid construction | Deterministic solver + validator | LLM writes grid directly | LLM geometry/numbering unreliable; checker strict; solver cheap |
| Answer source | Extracted from day's snapshot with code-verified provenance | Hand-picked word bank; general-knowledge clues | Violates "from that day's news"; provenance must be auditable |
| Self-improvement | Versioned bounded state (knobs + guidance + lessons) with code-applied patches | Free-form LLM rewriting its own code/prompts wholesale | Unauditable/unsafe/unbounded; hard to prove what changed; can break contracts/guardrails |
| Meta-improver edits | Whitelisted paths only; numeric bounds; fallback no-op | Unrestricted JSON patch | Prevents touching player/validator/targets; keeps pipeline alive on bad proposals |
| Player changes | Frozen hash-verified manifest | Letting player adapt or be tweaked between rounds | Violates "never changes"; destroys evidence |
| Player strategy | Sequential turns: one frozen call per attempt; the player chooses the next remaining clue using revealed crossing letters; no explicit right/wrong verdicts | Single call per persona returning all guesses up front (no letter reveals); or showing live right/wrong feedback | Crossing-letter play (D6) is more like a real crossword; explicit verdicts would leak answer feedback; up to 8 calls per persona per puzzle is managed with a cheaper player model and compact/prompt-cached views |
| Crossing letters | Revealed from correctly solved words only; sequential adaptive play (confirmed, D6) | No letter reveals (independent clues); revealing letters from wrong guesses | D6 chosen by the user for human-like crossword realism; only correct letters appear, and a missed word cannot be retried even after later crossings reveal helpful letters (documented limitation) |
| News source | Guardian Open Platform adapter (confirmed, D1) | NewsAPI / GDELT + scraper / Indian RSS | Needs dated archive + full body text reliably; Guardian fits; adapters keep options open |
| News storage | Local write-once snapshots, gitignored | Commit article bodies; fetch live every run | Reproducibility vs copyright; snapshots make creator/player consistent; README explains refetch |
| Difficulty control | Topic mix + headline/body basis mix + salience/wording, tracked per word | Only clue wording / only word length | Access × basis is the dominant information lever for three readers with different reading depth |
| Quality check | Deterministic rules + independent LLM judge + human spot-check | Checker only | Checker doesn't judge accuracy/fairness/enjoyment; judge + human cover the "would we enjoy it" bar |
| Proof of improvement | Held-out `v0` vs `v5` on the 3 final days | In-loop trajectory only / tuning player | Loop trajectory is in-sample; frozen player + unseen days gives real evidence |
| Evaluation baseline | Extra `v0` runs on final days (eval-only, no feedback) — confirmed, D3 | No baseline; or holding out many extra days | Baseline on the same days/player controls day variance; extra days cost budget |
| Infrastructure | Python CLI + filesystem | Web app + DB + queues | Not needed for Release 0.1; slows delivery; extension paths remain |
| Models | Two OpenCode Go models: creator + meta DeepSeek (`deepseek-v4.1-flash`); judge + frozen player Claude (`claude-haiku-5-5`; alt. for both roles: `glm-5.3-flash`) | One model for every role; three or four models; premium $15-allowance models | Two families keep the creator separate from both evaluation roles while holding the lineup to two models; creator+meta on DeepSeek V4.1 Flash uses the $100 allowance for the heavy workload; judge+player fit easily inside Claude's $15 allowance; single OpenAI-compatible endpoint |

---

## 15. Confirmed Decisions and Remaining Open Items

### 15.1 Confirmed Decisions (PRD §14.1)

| ID | Decision | Architectural effect |
|---|---|---|
| D1 | News source: The Guardian Open Platform API | `GuardianSource` adapter, section→topic mapping in config, write-once snapshot store |
| D2 | LLM provider: **OpenCode Go API** (`opencode-go`), OpenAI-compatible endpoint `https://opencode.ai/inference/go/openai/v1`; default cap **USD 20 list-price-equivalent** for the full `run-all` | `LLMClient` sends `Authorization`, stable `x-opencode-session`, custom `User-Agent`; usage ledger caps cumulative `opencode.list_cost` and records `opencode.allowance` per model; pinned model IDs per role; baseline and up to 8 sequential player calls per persona per puzzle included in the cap |
| D3 | Proof of improvement: evaluation-only `v0` baseline on the same three unseen final dates, never fed back | Baseline phase in `run-all`; held-out comparison in evaluation report; roughly +35% generation volume inside the cap |
| D4 | Runtime dates are config inputs (`release_date`, loop and final date lists); there are no fixed calendar deadlines | `config.py` validates the date plan; all dates are news publication dates, so the run can execute on one day; `release.yaml` holds placeholder dates until release time |
| D6 | Player crossing letters: letters from correctly solved words appear at crossings; play is sequential and adaptive | Access-controlled turn views with per-word revealed patterns; one solver call per attempt (≤ 8 per persona per puzzle); simulator reveals letters only on correct solves; `reveal_assisted_solves` metric; cost model updated (§12.4) |
| D7 | Model lineup — 2 models: creator + meta `deepseek-v4.1-flash`; judge + frozen player `claude-haiku-5-5` (alt. for both roles: `glm-5.3-flash`) | Four role configs mapped to two model IDs in `release.yaml`; creator/meta share DeepSeek with separate prompts/efforts; judge/player share the second family (Anthropic by default, GLM if the dev-date bake-off picks it, applied to both roles); player frozen before round 1; both families verified in the online smoke test |

### 15.2 Remaining Open Items (mirror of PRD §14.3)

Open preference (the current default is shown):

| ID | Item | Recommended default | Effect on architecture |
|---|---|---|---|
| Q2 | Tone / answer style preferences | Newsy-plain, concise, moderate wordplay, recognisable entities | `v0` clue style, judge rubric emphasis, quality bar |

---

*End of Architecture v1.0.*
