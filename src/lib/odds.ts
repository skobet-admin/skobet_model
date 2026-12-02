import type { AmericanOdds, PropSide } from "./types";

export function americanToDecimal(odds: AmericanOdds): number {
  if (odds === 0) throw new Error("American odds cannot be 0");
  return odds > 0 ? 1 + odds / 100 : 1 + 100 / Math.abs(odds);
}

export function americanToImpliedProb(odds: AmericanOdds): number {
  if (odds > 0) return 100 / (odds + 100);
  return Math.abs(odds) / (Math.abs(odds) + 100);
}

export function decimalToAmerican(decimal: number): AmericanOdds {
  if (decimal <= 1) throw new Error("Decimal odds must be > 1");
  if (decimal >= 2) return Math.round((decimal - 1) * 100);
  return Math.round(-100 / (decimal - 1));
}

/** Multiplicative de-vig of a two-way market → fair probs that sum to 1. */
export function multiplicativeDevig(
  overOdds: AmericanOdds,
  underOdds: AmericanOdds,
): { over: number; under: number; overround: number } {
  const rawOver = americanToImpliedProb(overOdds);
  const rawUnder = americanToImpliedProb(underOdds);
  const total = rawOver + rawUnder;
  return {
    over: rawOver / total,
    under: rawUnder / total,
    overround: total - 1,
  };
}

export function expectedValue(modelProb: number, americanOdds: AmericanOdds): number {
  const decimal = americanToDecimal(americanOdds);
  return modelProb * decimal - 1;
}

/** Full Kelly fraction for a decimal-odds bet. */
export function kellyFraction(modelProb: number, americanOdds: AmericanOdds): number {
  const decimal = americanToDecimal(americanOdds);
  const b = decimal - 1;
  if (b <= 0) return 0;
  const q = 1 - modelProb;
  return Math.max(0, (modelProb * b - q) / b);
}

/** Positive = got a better number than the close (in American cents, approx). */
export function clvCents(
  side: PropSide,
  betOdds: AmericanOdds,
  closeOdds: AmericanOdds,
): number {
  // Convert both to implied fair-ish edge via decimal: higher decimal is better for bettor.
  const betDec = americanToDecimal(betOdds);
  const closeDec = americanToDecimal(closeOdds);
  // Express as cents relative to -110 / +100 scale roughly via American delta when same sign,
  // otherwise via 100 * (betDec - closeDec) as a portable proxy.
  if (Math.sign(betOdds) === Math.sign(closeOdds) || betOdds === closeOdds) {
    if (betOdds < 0 && closeOdds < 0) {
      // -120 vs -110 → +10 cents (better)
      return closeOdds - betOdds;
    }
    if (betOdds > 0 && closeOdds > 0) {
      // +120 vs +110 → +10 cents
      return betOdds - closeOdds;
    }
  }
  return Math.round(100 * (betDec - closeDec));
}

export function formatAmerican(odds: AmericanOdds): string {
  return odds > 0 ? `+${odds}` : `${odds}`;
}

export function formatPct(p: number, digits = 1): string {
  return `${(p * 100).toFixed(digits)}%`;
}

export function formatEv(ev: number): string {
  const pct = ev * 100;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}
