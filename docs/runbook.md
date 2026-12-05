# QB passing props runbook

Two model stages and one odds job. They pass JSON files only. Research and lines may run at the same time. The Arbiter starts only after both files validate.

Not betting advice.

## Artifacts

For NFL week `2026-W13`, write everything under `artifacts/2026-W13/`:

| File | Stage | Required identity |
|------|--------|-------------------|
| `research.json` | Passing Research | `week_id`, `season`, `generated_at` |
| `lines.json` | Lines job | `week_id`, `season`, `generated_at`, plus `pulled_at` |
| `slate.json` | Arbiter | `week_id`, `season`, `generated_at` |
| `summary.md` | Arbiter | Expert summary, Matchup summary, Combined slate |
| `audio_script.txt` | Arbiter | Optional. Plain sentences, no URLs |

Schemas: `schemas/v1/research.schema.json`, `schemas/v1/lines.schema.json`, `schemas/v1/slate.schema.json` (`schema_version` `1.0`).

Failures land beside the artifact and do not leave a successful file behind:

- `research.error.json`
- `lines.error.json`
- `arbiter.error.json`

## NFL week labels

`week_id` is an NFL week, not an ISO calendar week. `2026-W13` is regular-season Week 13 of the 2026 NFL season: Thursday Dec 3 through Monday Dec 7, 2026. It is not ISO week 49.

The window is Thursday 00:00 through Tuesday 00:00 in `America/New_York` (Thursday, Friday, Saturday, Sunday, and Monday). A Monday night kickoff that is already Tuesday in UTC still belongs to that NFL week. Tuesday and Wednesday are in neither adjacent week.

How the dates are chosen:

1. `config/nfl_calendar.json` stores one date per season: the Thursday of Week 1. For 2026 that is `2026-09-10`.
2. Weeks 1–21 start every seven days after that Thursday. Week 13 therefore starts on Dec 3, 2026.
3. Week 22 is the Super Bowl. It starts 14 days after Week 21, skipping the bye week. That bye is not a numbered week.
4. Labels: W01–W18 regular season, W19 wild card, W20 divisional, W21 conference championships, W22 Super Bowl. W00 and W23 or higher, including ISO numbers such as W49, fail closed.

To update a new season, set `seasons.<year>.week1_thursday` to that season's Week 1 Thursday (it must be a Thursday) before the first lines pull. If the season is missing, or the date is not a Thursday, the lines job stops and does not call the odds API. The same file's `timezone` is the zone used to cut the windows; leave it as `America/New_York`.

The lines job lists events once, then requests odds only for events whose `commence_time` falls inside the requested window. Other weeks on that list are not fetched and are not stamped with this `week_id`. If the window cannot be determined, or a listed event has no `commence_time`, the job fails closed before those odds calls.

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

| Variable | Who reads it |
|----------|----------------|
| `ODDS_API_KEY` | Lines job only. Required for a live pull. |
| `ODDS_API_BASE_URL` | Lines job. Default `https://api.the-odds-api.com/v4`. |
| `ODDS_API_REGIONS` | Lines job. Default `us`. |
| `PASSING_PROPS_LLM_API_KEY` | Research and Arbiter. |
| `PASSING_PROPS_LLM_BASE_URL` | Research and Arbiter. OpenAI-compatible `/chat/completions` root, for example `https://api.openai.com/v1`. |
| `PASSING_PROPS_LLM_MODEL` | Research and Arbiter. |
| `PASSING_PROPS_MAX_AGE_HOURS` | Optional. Unset means no age cutoff. See gaps below. |

Do not put keys in the shell history of a shared machine if you can avoid it. The process reads them from the environment. They are not written into artifacts.

Operator files the prompts do not name (copy the examples in `config/` and replace them):

- `sources_allowlist.json` — `configured: true` and 3 to 5 source names
- `expert_corpus.json` — takes already retrieved from those sources
- `rank_tables.json` — passer ranks by `player_id`, pass-defense ranks by the opponent string on the slate
- `qb_slate.json` — starting or projected quarterbacks for this week

`python -m passing_props check-prompts` fails if `docs/prompts/` drifts from the fenced prompts in `docs/bot-prompts.md`.

## Order

Research and lines are independent. Run them together, or run either one alone. Run the Arbiter only after both artifacts exist and validate.

```bash
WEEK=2026-W13
SEASON=2026
OUT=artifacts/$WEEK

# 1 and 2 may run at the same time.
python -m passing_props research \
  --week-id "$WEEK" --season "$SEASON" \
  --qb-slate config/qb_slate.json \
  --ranks config/rank_tables.json \
  --corpus config/expert_corpus.json \
  --allowlist config/sources_allowlist.json \
  --out "$OUT/research.json"

python -m passing_props lines \
  --week-id "$WEEK" --season "$SEASON" \
  --out "$OUT/lines.json"

# 3 waits until both files are valid.
python -m passing_props arbiter \
  --research "$OUT/research.json" \
  --lines "$OUT/lines.json" \
  --out-dir "$OUT"
```

The same order as one process (research and lines in parallel, then the Arbiter):

```bash
python -m passing_props run \
  --week-id "$WEEK" --season "$SEASON" \
  --qb-slate config/qb_slate.json \
  --ranks config/rank_tables.json \
  --corpus config/expert_corpus.json \
  --allowlist config/sources_allowlist.json \
  --out-dir "$OUT"
```

If research or lines fails, `run` does not start the Arbiter.

Check a file without calling a model or the odds API:

```bash
python -m passing_props validate research "$OUT/research.json"
python -m passing_props validate lines "$OUT/lines.json"
python -m passing_props validate slate "$OUT/slate.json"
```

Exit code `0` is valid. Exit code `2` is fail-closed.

## Re-run one stage

Delete is unnecessary. Each stage removes its own output at the start and writes it again only after success.

- Bad or missing expert notes or ranks: fix the operator file, re-run `research` only.
- Odds API error, empty board, or a bad price: re-run `lines` only. Do not paste prices into `research.json`.
- Arbiter rejected a slate, or you want a fresh summary from the same two files: re-run `arbiter` only.
- Do not ask one stage to repair another stage's JSON.

A captured odds payload (not a made-up board) can be replayed without a key:

```bash
python -m passing_props lines \
  --week-id "$WEEK" --season "$SEASON" \
  --replay tests/fixtures/odds_replay.json \
  --out "$OUT/lines.json"
```

The replay shape is `{"events": [...], "odds": {"<event id>": {...}}}`. Live pulls still require `ODDS_API_KEY`.

## Failure modes

| What you see | What happened | What to do |
|--------------|----------------|------------|
| `ODDS_API_KEY is not set` | Lines refused to invent prices. | Export the key and re-run `lines`. |
| `Odds API HTTP ...` | The provider returned an error. The key is redacted. | Fix the key, plan, or network and re-run `lines`. |
| `not an NFL week` | `week_id` is an ISO week or another number outside W01–W22. | Pass the NFL week, for example `2026-W13`. |
| `week-1 Thursday` / `not a Thursday` | The season is missing from `config/nfl_calendar.json`, or Week 1 is not a Thursday. | Fix the calendar and re-run `lines`. No odds calls were made. |
| `No events commence inside` | The odds list has games, and none kick off in this NFL week. | Re-run `lines` with the week those games belong to. They were not stamped with the wrong id. |
| `no commence_time` | An event could not be placed in a week. | Re-run `lines` after the payload includes kickoff times. Odds for that board were not pulled. |
| `No QB passing quotes` | The pull succeeded and had no pass yards, pass TDs, or completions. | Confirm the plan includes player props. Re-run `lines`. Optional `--markets player_pass_yds` narrows the request. |
| `above max_events` | This week's games would have been cut off. | Raise or drop `--max-events` and re-run `lines`. |
| `not configured` | The allowlist file is still the example. | Name 3–5 sources and set `configured` true. Re-run `research`. |
| `does not match the tool results` | The research model added a fact the tools did not return. | Re-run `research`. No `research.json` is kept. |
| `called 'browse'` or any other tool name | Research may only call `expert_consensus` and `matchup_delta`. | Re-run `research`. |
| `Missing artifact` or `Invalid JSON` | The Arbiter stopped before calling a model. | Re-run the stage that should have written the file. |
| `failed schema validation` | A required field is missing or a market is outside QB passing props. | Fix that file. The lines sample in the prompt is missing `season` and `generated_at`; the slate sample is missing `season`. |
| `disagree on week_id or season` | The two inputs are different weeks. | Re-run the wrong stage with the same `--week-id` and `--season`. |
| `stale` | `PASSING_PROPS_MAX_AGE_HOURS` is set and `generated_at` is older than that. | Re-run that stage. |
| `not in lines.json` | The slate cited a price that is not in `lines.json`. | Re-run `arbiter`. Do not edit the line by hand. |
| `Audio script contains a URL` | The script is not TTS-safe. | Re-run `arbiter`. |
| Research/Arbiter env error | The model is not configured. | Set the three `PASSING_PROPS_LLM_*` variables. Lines does not use them. |

## Spec gaps that change how you run this

`docs/bot-prompts.md` has the full list. The ones that affect commands:

- Expert outlets, rank tables, and the QB list are not named. You supply those files. Tool A does not browse.
- `week_id` is an NFL week label such as `2026-W13`, not an ISO week. The odds API does not return that label. The lines job keeps events inside the Thursday–Monday window from `config/nfl_calendar.json` and does not stamp the rest of the list.
- No staleness window is defined. Leave `PASSING_PROPS_MAX_AGE_HOURS` unset to skip the age check, or set it when you want a cutoff.
- `consensus_score`, `matchup_score`, and `edge_proxy` formulas are assumptions documented in the spec gaps. `edge_proxy` is not recomputed.
- The Arbiter system prompt is unchanged. The runner asks the model for one JSON object with `slate`, `summary_markdown`, and optional `audio_script`.
