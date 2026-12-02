# Bot scoping notes

From the Dec 1, 2026 planning conversation (America/Denver).

## Goal

Predictive betting helpers for NFL props, narrowed to **passing prop bets for quarterbacks**.

## Ideas raised, then scoped

1. **Expert-opinion bot** — scour platforms for aligned expert takes on props  
   → Kept, scoped to **QB passing props**.

2. **Matchup bot** — player rank vs defense rank vs that position (originally QB/WR/TE/RB + defense vs offense)  
   → Kept as **passer vs pass defense** only inside the same research agent (not a second chatting bot).

3. **Lines bot** — pull betting lines for an arbiter  
   → Kept as a **deterministic API job**, not an LLM.

4. **Arbiter** — final synthesis  
   → Kept as the second LLM agent.

## Architecture advice adopted

- Do **not** run three chatty analysis bots.
- One **Passing Research** agent (experts + matchups as two tools → one `research.json`).
- One **Lines** fetcher (code → `lines.json`).
- One **Arbiter** (reads only those artifacts → slate + summary/audio).
- Minimize inter-bot traffic via JSON handoffs.

Full prompts: [`bot-prompts.md`](./bot-prompts.md).
