# NewsWeave

NewsWeave is a self-improving daily news crossword engine. It turns one day of news into a playable 9×9 mini crossword — exactly 8 connected words, with every clue and answer taken from that day's articles — and improves its own creator by watching how a frozen three-persona player plays.

## What it does

- **Creates a crossword from a day's news:** 8 connected words on a 9×9 grid, grounded in Guardian articles from that date, with every word, clue, source and basis checked by code and an independent judge.
- **Plays it as three readers:** `sports_fan`, `entertainment_fan` and `current_affairs_fan`. Each reads full articles only for their specialty topic; everything else is headline-only. They play one word at a time, see crossing letters from words they have already solved, and give up after 3 / 4 / 6 misses in a row.
- **Improves automatically over 5 rounds:** after each played puzzle the meta-improver reads the player diagnostics, computes a reward (each persona should solve 5 or 6 of 8), and updates a versioned creator state through bounded patches. The player is frozen and never changes; a code-written improvement log records every round.
- **Runs on 3 unseen final dates:** the final creator (`v5`) generates, plays and validates three new puzzles (last date = day before submission), writes the final JSON files, and runs the `v0` baseline on the same dates for an honest comparison.

## How it works

1. **News snapshot** — Guardian articles for a date are fetched once and frozen locally with provenance.
2. **Creator pipeline** — candidates are mined and verified, 8 words are selected for the current state's topic/body-basis policy, laid out on the grid, and each clue is written from its source article. Deterministic checks and an independent judge reject weak or leaked clues and trigger rewrites or replacements.
3. **Frozen player** — the three personas play the puzzle with access-controlled views. Their plays, guesses and crossing-letter reveals are logged; no answers or unrevealed grid letters ever reach the player prompt.
4. **Scoring and self-improvement** — code computes solved counts, band hits/excess and `reward = band_hits − band_excess`, plus diagnostics for unsupported and reveal-assisted solves. The meta-improver proposes a bounded patch to the creator state (topic/body-basis targets, selection weights, clue style, retry budgets, guidance, lessons); code validates and applies it, hash-chains the new state (`v0` → `v5`), and records what changed.
5. **Final run and evaluation** — frozen `v5` runs on 3 unseen dates, producing `output/final-1..3.json` (with plays) validated by the untouched `check_puzzle.py`. A `v0` baseline runs on the same dates and a code-written report compares the two.

Only two models are used: `deepseek-v4.1-flash` for the creator and meta-improver, and `claude-haiku-5-5` for the clue judge and frozen player.

## Setup

Requires Python 3.11 and [uv](https://docs.astral.sh/uv/).

```powershell
uv sync
Copy-Item .env.example .env
```

Add keys to `.env`:

- `GUARDIAN_API_KEY` — Guardian Open Platform developer key
- `OPENCODE_API_KEY` — OpenCode Go API key

If `uv` is not on PATH, replace `uv run` with `python -m uv run` below.

## Usage

```powershell
uv run newsweave doctor

uv run newsweave loop --config configs/config.yaml --run-id release

uv run newsweave final --config configs/config.yaml --run-id release
```

The final command runs the `v0` baseline by default; add `--no-baseline` to skip it. All runtime snapshots, states and traces stay in local `data/` and `runs/` folders (gitignored); the submission outputs are `output/final-1.json`, `output/final-2.json`, `output/final-3.json`, `reports/improvement_log.md`, `reports/improvement_log.json`, `reports/eval_report.md`, `reports/eval_report.json` and `reports/checker_output.txt`.
