# skobet_model

NFL **QB passing props** pipeline. Two model stages and one deterministic lines job. Stages hand off JSON files only.

Not betting advice.

| Stage | What it is | Output |
|-------|------------|--------|
| Passing Research | One model, two tools: expert consensus and passer-vs-pass-defense matchup | `research.json` |
| Lines | The Odds API (code). No model. | `lines.json` |
| Arbiter | One model. Reads only those two files. | `slate.json`, `summary.md`, optional `audio_script.txt` |

Research and lines may run at the same time. The Arbiter runs after both succeed. A missing or invalid artifact stops the stage. It does not invent lines, ranks, or quotes.

## Docs

- [`docs/bot-prompts.md`](docs/bot-prompts.md) — orchestrator, Passing Research, and Arbiter prompts, plus spec gaps
- [`docs/runbook.md`](docs/runbook.md) — commands, artifact paths, failure modes, how to re-run one stage
- [`docs/scoping.md`](docs/scoping.md) — why the pipeline is shaped this way
- [`docs/prompts/`](docs/prompts/) — the fenced prompts, byte-for-byte
- [`schemas/v1/`](schemas/v1/) — `research`, `lines`, `slate`, and fail-closed `error` schemas (`1.0`)

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
python -m passing_props check-prompts
```

See the runbook for week commands and environment variables. `ODDS_API_KEY` is only for the lines job. `PASSING_PROPS_LLM_*` is only for Research and the Arbiter.
