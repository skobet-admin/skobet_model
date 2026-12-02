# skobet_model

Scoping and prompts for an NFL **QB passing props** predictive-betting pipeline.

## Decisions (from scoping conversation)

- **Scope:** quarterback passing props only (not WR/TE/RB yet)
- **Shape:** 2 LLM agents + 1 deterministic lines fetcher (not an LLM)
- **Handoffs:** strict JSON files only — no bot-to-bot chat
- **Product UX:** can feel like one “passing bot”; stages stay separate for ablation

| Stage | Role |
|-------|------|
| Passing Research | One agent, two tools: expert consensus + passer-vs-pass-defense matchup → `research.json` |
| Lines job | Odds API code pull → `lines.json` |
| Arbiter | Reads only those two files → ranked slate + combined summary/audio script |

## Docs

- [`docs/bot-prompts.md`](docs/bot-prompts.md) — orchestrator, Passing Research, and Arbiter prompts

Not betting advice.
