import assert from "node:assert/strict";

// Lightweight sanity checks without a test runner.
// Mirrors the core formulas in src/lib for CI-less local verification.

function americanToDecimal(odds) {
  return odds > 0 ? 1 + odds / 100 : 1 + 100 / Math.abs(odds);
}

function expectedValue(modelProb, americanOdds) {
  return modelProb * americanToDecimal(americanOdds) - 1;
}

function normalCdf(x) {
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const d = 0.3989422804014327 * Math.exp((-x * x) / 2);
  const p =
    d *
    t *
    (0.319381530 +
      t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))));
  return x > 0 ? 1 - p : p;
}

function probOver(mu, sigma, line) {
  return 1 - normalCdf((line - mu) / sigma);
}

assert.equal(americanToDecimal(-110).toFixed(4), "1.9091");
assert.ok(expectedValue(0.55, -110) > 0);
assert.ok(Math.abs(probOver(260, 50, 260) - 0.5) < 0.01);
assert.ok(probOver(280, 50, 260) > 0.6);

console.log("check-model: ok");
