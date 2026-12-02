# skobet_model

NFL **QB passing props** research + pricing workspace.

- **Yardline** — paper EV scanner for pass-yard props (projection → multi-book EV → CLV)
- **`docs/bot-prompts.md`** — Passing Research + Arbiter prompts (JSON handoffs; deterministic lines job)

Not betting advice. Edge on props is rare; this app exists to make the modeling loop honest.

---

## Yardline — NFL pass yards value scanner

Paper-trading tool for **NFL passing-yard** prop bets. It projects a Normal(μ, σ) for each QB, prices overs/unders against multi-book lines, and tracks **closing-line value** and calibration on a sample history.

## What it does

1. **Projection** — season form, recent YPG, opponent pass yards allowed, pass rate, implied team total, home/away, wind  
2. **Pricing** — American ↔ decimal, multiplicative de-vig, EV, quarter-Kelly  
3. **Board** — best +EV pass-yard side per QB  
4. **Validation tabs** — CLV log + calibration buckets on settled sample rows  

## Run locally

```bash
npm install
npm run dev
```

App: [http://127.0.0.1:3457](http://127.0.0.1:3457)

```bash
npm run check:model   # sanity checks on EV / Normal CDF
npm run build
```

## Live odds (optional)

Bind secret **`ODDS_API_KEY`** (The Odds API). When set, `/api/slate` merges live `player_pass_yds` quotes onto matching QB names in the feature sheet. Without it, the sample slate is used.

Projections still come from the local feature inputs in `src/lib/sample-data.ts` — swap those for real snap/dropback feeds next.

## Layout

| Path | Role |
|------|------|
| `src/lib/projection.ts` | Pass-yards μ / σ |
| `src/lib/odds.ts` | De-vig, EV, Kelly, CLV |
| `src/lib/price-slate.ts` | Ranked board + calibration |
| `src/lib/odds-api.ts` | Optional The Odds API merge |
| `src/app/api/slate/route.ts` | JSON slate endpoint |
| `src/components/scanner.tsx` | UI |

## Next upgrades

- Real weekly feature sheet (dropbacks, pressure, coverage)  
- Historical prop snapshots for walk-forward backtests  
- Injury / inactive gates before signals fire  
