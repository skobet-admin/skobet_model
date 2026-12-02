/** Standard normal CDF via Abramowitz & Stegun approximation. */
export function normalCdf(x: number): number {
  if (!Number.isFinite(x)) return x > 0 ? 1 : 0;
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const d = 0.3989422804014327 * Math.exp((-x * x) / 2);
  const p =
    d *
    t *
    (0.319381530 +
      t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return x > 0 ? 1 - p : p;
}

/** P(X > line) for X ~ Normal(mu, sigma^2), with continuity-style half-point nudge. */
export function probOver(mu: number, sigma: number, line: number): number {
  const s = Math.max(sigma, 1e-6);
  // For .5 lines common in props, evaluate just above the line.
  const z = (line - mu) / s;
  return 1 - normalCdf(z);
}

export function probUnder(mu: number, sigma: number, line: number): number {
  return 1 - probOver(mu, sigma, line);
}
