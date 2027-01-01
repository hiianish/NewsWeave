# NewsWeave

**A self-improving daily news crossword engine.** NewsWeave turns one day's news into a playable 9×9 mini crossword — exactly 8 connected words, every clue and answer drawn from that day's articles — and gets better at building them by watching how a frozen, three-persona player plays.

> Status: creator v0, the frozen player and the 5-round self-improvement loop are working. Working today: configuration, Guardian news snapshots, format/validator parity with `check_puzzle.py`, the OpenCode Go client, `newsweave draft` (candidate mining → selection → layout → clue writing → independent judging → repair), `newsweave play` (three sequential personas with crossing-letter reveals → schema-exact plays → official checker PASS), and `newsweave loop` (five dates → versioned creator state v0..v5, bounded meta-improver patches, code-written improvement log). Final unseen-day run and release pack are next.

## What is in this repo

| Path | What it is |
|---|---|
| `check_puzzle.py` | Official format checker — untouched, source of truth for puzzle validity |
| `sample_puzzle.json` | Official sample puzzle (passes the checker) |
| `src/newsweave/` | The package: config, LLM client, news snapshot store, validator, creator, CLI |
| `src/newsweave/prompts/` | **All LLM prompt templates** as Markdown files (`candidate_miner.md`, `clue_writer.md`, `clue_judge.md`, `meta_improver.md`, `player.md`, `smoke.md`) |
| `src/newsweave/schemas/` | **All Pydantic contracts** in one folder: `puzzle.py`, `news.py`, `llm.py`, `player.py`, `state.py`, `common.py` (re-exported from `__init__.py`) |
| `src/newsweave/creator/` | Creator pipeline: candidate mining, word selection, layout solver, grounded clue writer, independent judge, repair loop |
| `src/newsweave/player/` | Frozen player: personas, access-controlled turn views with crossing-letter reveals, sequential solver, deterministic simulator, hash-committed manifest |
| `src/newsweave/state/` | Creator state v0..v5: initial state, SHA-256 hash chain, bounded patch validator/applier, meta-improver |
| `src/newsweave/evaluation/` | Band metrics (`band_hits`, `band_excess`, `reward`), unsupported/reveal-assisted solve diagnostics, code-written improvement log |
| `src/newsweave/orchestrator.py` | `run_loop` (five-round self-improvement), `run_final` / `run_baseline` (three unseen dates → validated `final-1..3.json` + held-out comparison), evaluation report |
| `output/` | Final deliverables: `final-1.json`, `final-2.json`, `final-3.json` (spec-exact, with plays) |
| `reports/` | Code-written `improvement_log.md/.json`, `eval_report.md/.json`, `checker_output.txt`, one-page summary |
| `configs/config.yaml` | Runtime dates, model IDs, budgets |
| `configs/topics.yaml` | Guardian section → topic mapping (`sports`, `entertainment`, `current_affairs`, `other`) |
| `docs/PRD.md` | Product requirements (v0.2) |
| `docs/ARCHITECTURE.md` | Architecture recommendation (v0.2) |
| `tests/` | Offline tests (no API keys or network needed) |

## Setup

Prerequisites: Python 3.11 and [uv](https://docs.astral.sh/uv/) (`python -m pip install uv` if you don't have it).

```powershell
uv sync
Copy-Item .env.example .env
```

Then edit `.env` and fill in:

- `GUARDIAN_API_KEY` — free developer key from The Guardian Open Platform.
- `OPENCODE_API_KEY` — OpenCode Console API key (`oc_sk_…`) from a workspace with an active **OpenCode Go** subscription.

If `uv` is not on your PATH after installing it, use `python -m uv` in place of `uv` below.

## Commands

```powershell
# Offline health check: config, topic map, sample validator parity
uv run newsweave doctor

# Online smoke test (uses your keys; small request volume)
uv run newsweave doctor --online --date 2026-12-30

# Fetch + freeze one day's Guardian news into data/news/<date>/ (write-once snapshot)
uv run newsweave fetch --date 2026-12-30

# Run creator v0 on a snapshot and print the draft crossword (saves runs/drafts/<date>/draft.json)
uv run newsweave draft --date 2026-12-30

# Play the draft with the frozen three-persona player (saves played.json + traces,
# freezes/verifies runs/player/manifest.json, runs the official checker)
uv run newsweave play --date 2026-12-30

# Run the five-round self-improvement loop on the configured loop dates:
# generate -> validate -> play -> metrics -> meta patch -> v0..v5 states + improvement log
uv run newsweave loop --config configs/config.yaml --run-id release

# Run the final creator (v5) on the three unseen final dates, write output/final-1..3.json,
# run the official checker, and (by default) run the v0 baseline + held-out eval_report.
# Use --no-baseline to skip the evaluation-only baseline.
uv run newsweave final --config configs/config.yaml --run-id release

# Validate any puzzle file(s): local mirror rules + the original check_puzzle.py
uv run newsweave validate sample_puzzle.json

# Run the offline test suite
uv run pytest
```

## Today's design decisions (short)

- **News:** The Guardian Open Platform API (date-addressable archive with full article body text). Snapshots are write-once and local; raw article bodies are never committed.
- **LLM access:** OpenCode Go API at `https://opencode.ai/inference/go/openai/v1` (OpenAI-compatible), **two models**:
  - `opencode-go/deepseek-v4.1-flash` — creator + meta-improver.
  - `opencode-go/claude-haiku-5-5` — independent clue judge + frozen player.
- **Difficulty target:** every persona solves 5 or 6 of the 8 words. Crossing letters from correctly solved words are revealed to the player, which plays sequentially (up to 8 attempts per persona per puzzle).
- **Self-improvement:** after each played round, code computes `reward = band_hits - band_excess` per round (each persona should solve 5 or 6 of 8), plus unsupported/reveal-assisted solve diagnostics. The meta-improver (`deepseek-v4.1-flash`, separate prompt) proposes a bounded JSON patch to the mutable creator state (topic/body-basis targets, selection weights, clue style, retry budgets, guidance, lessons); code validates bounds and immutable fields, hash-chains the new state (`v0`→`v5`), and records every change in the code-written improvement log. One command runs all five rounds on five distinct news dates (not five calendar days); the frozen player never changes.

## Licence / data notes

- Raw Guardian article bodies and run snapshots (`data/news/`, `runs/`, `state/`) stay local and are gitignored.
- API keys live only in `.env` and are never committed.
