import {
  americanToDecimal,
  americanToImpliedProb,
  clvCents,
  expectedValue,
  kellyFraction,
  multiplicativeDevig,
} from "./odds";
import { modelProbForSide, projectPassYards } from "./projection";
import { SAMPLE_HISTORY, SAMPLE_SLATE, SAMPLE_WEEK_LABEL } from "./sample-data";
import type {
  CalibrationBucket,
  ClvRow,
  PricedSide,
  PropSide,
  RankedBet,
  SlatePlayer,
  SlateResponse,
} from "./types";

const MIN_EV_DEFAULT = 0.01;

function pricePlayer(
  player: SlatePlayer,
  leaguePassYpgAllowed: number,
): RankedBet {
  const projection = projectPassYards(player.projectionInput, leaguePassYpgAllowed);
  const sides: PricedSide[] = [];

  for (const quote of player.books) {
    const fair = multiplicativeDevig(quote.overOdds, quote.underOdds);
    for (const side of ["over", "under"] as PropSide[]) {
      const odds = side === "over" ? quote.overOdds : quote.underOdds;
      const closeOdds =
        side === "over" ? quote.closeOverOdds : quote.closeUnderOdds;
      const modelProb = modelProbForSide(projection, player.line, side);
      const fairProb = side === "over" ? fair.over : fair.under;
      const ev = expectedValue(modelProb, odds);
      const kelly = kellyFraction(modelProb, odds) * 0.25; // quarter-Kelly shown

      sides.push({
        side,
        book: quote.book,
        odds,
        decimalOdds: americanToDecimal(odds),
        modelProb,
        impliedProb: americanToImpliedProb(odds),
        fairProb,
        ev,
        kelly,
        clvCents: closeOdds != null ? clvCents(side, odds, closeOdds) : null,
      });
    }
  }

  sides.sort((a, b) => b.ev - a.ev);
  const best = sides[0];

  return {
    playerId: player.id,
    player: player.player,
    team: player.team,
    opponent: player.opponent,
    kickoff: player.kickoff,
    line: player.line,
    mu: projection.mu,
    sigma: projection.sigma,
    best,
    allSides: sides,
    projection,
  };
}

function buildCalibration(history: SlatePlayer[]): CalibrationBucket[] {
  const points: { p: number; hit: boolean }[] = [];

  for (const row of history) {
    if (row.actualYards == null) continue;
    const projection = projectPassYards(row.projectionInput);
    for (const side of ["over", "under"] as PropSide[]) {
      const p = modelProbForSide(projection, row.line, side);
      const hit =
        side === "over" ? row.actualYards > row.line : row.actualYards < row.line;
      // Only keep the side the model preferred that week to avoid double-counting.
      if (p >= 0.5) points.push({ p, hit });
    }
  }

  const edges = [0.5, 0.55, 0.6, 0.65, 0.7, 1.01];
  const buckets: CalibrationBucket[] = [];
  for (let i = 0; i < edges.length - 1; i++) {
    const lo = edges[i];
    const hi = edges[i + 1];
    const inBucket = points.filter((pt) => pt.p >= lo && pt.p < hi);
    if (inBucket.length === 0) continue;
    const observed = inBucket.filter((pt) => pt.hit).length / inBucket.length;
    const predicted = inBucket.reduce((s, pt) => s + pt.p, 0) / inBucket.length;
    buckets.push({
      label: `${Math.round(lo * 100)}–${Math.round(hi * 100)}%`,
      predicted,
      observed,
      n: inBucket.length,
    });
  }
  return buckets;
}

function buildClvLog(history: SlatePlayer[]): ClvRow[] {
  const rows: ClvRow[] = [];
  for (const player of history) {
    const projection = projectPassYards(player.projectionInput);
    const quote = player.books[0];
    if (!quote) continue;

    const candidates: PricedSide[] = (["over", "under"] as PropSide[]).map((side) => {
      const odds = side === "over" ? quote.overOdds : quote.underOdds;
      const closeOdds =
        side === "over" ? quote.closeOverOdds : quote.closeUnderOdds;
      const modelProb = modelProbForSide(projection, player.line, side);
      return {
        side,
        book: quote.book,
        odds,
        decimalOdds: americanToDecimal(odds),
        modelProb,
        impliedProb: americanToImpliedProb(odds),
        fairProb: modelProb,
        ev: expectedValue(modelProb, odds),
        kelly: 0,
        clvCents: closeOdds != null ? clvCents(side, odds, closeOdds) : null,
      };
    });

    const best = candidates.sort((a, b) => b.ev - a.ev)[0];
    if (!best || best.ev < 0 || best.clvCents == null) continue;
    const closeOdds =
      best.side === "over" ? quote.closeOverOdds : quote.closeUnderOdds;
    if (closeOdds == null) continue;

    const hit =
      player.actualYards == null
        ? null
        : best.side === "over"
          ? player.actualYards > player.line
          : player.actualYards < player.line;

    rows.push({
      player: player.player,
      side: best.side,
      book: best.book,
      betOdds: best.odds,
      closeOdds,
      clvCents: best.clvCents,
      modelProb: best.modelProb,
      hit,
    });
  }
  return rows.sort((a, b) => b.clvCents - a.clvCents);
}

export function buildSlateResponse(options?: {
  players?: SlatePlayer[];
  history?: SlatePlayer[];
  source?: "sample" | "live";
  weekLabel?: string;
  minEv?: number;
}): SlateResponse {
  const players = options?.players ?? SAMPLE_SLATE;
  const history = options?.history ?? SAMPLE_HISTORY;
  const minEv = options?.minEv ?? MIN_EV_DEFAULT;
  const leaguePassYpgAllowed =
    players.reduce((s, p) => s + p.projectionInput.oppPassYpgAllowed, 0) /
      Math.max(players.length, 1) || 220;

  const ranked = players
    .map((p) => pricePlayer(p, leaguePassYpgAllowed))
    .filter((b) => b.best.ev >= minEv)
    .sort((a, b) => b.best.ev - a.best.ev);

  const clvLog = buildClvLog(history);
  const positiveClv = clvLog.filter((r) => r.clvCents > 0);
  const avgClv =
    clvLog.length === 0
      ? 0
      : clvLog.reduce((s, r) => s + r.clvCents, 0) / clvLog.length;

  return {
    source: options?.source ?? "sample",
    generatedAt: new Date().toISOString(),
    weekLabel: options?.weekLabel ?? SAMPLE_WEEK_LABEL,
    leagueAvgPassYpgAllowed: Math.round(leaguePassYpgAllowed * 10) / 10,
    bets: ranked,
    calibration: buildCalibration(history),
    clvLog,
    summary: {
      opportunities: ranked.length,
      avgEv:
        ranked.length === 0
          ? 0
          : ranked.reduce((s, b) => s + b.best.ev, 0) / ranked.length,
      avgClvCents: Math.round(avgClv * 10) / 10,
      positiveClvRate: clvLog.length === 0 ? 0 : positiveClv.length / clvLog.length,
    },
  };
}
