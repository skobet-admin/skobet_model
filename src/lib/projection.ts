import { probOver, probUnder } from "./normal";
import type { PassYardsProjection, PassYardsProjectionInput, PropSide } from "./types";

/** League baselines used to center matchup / script features. */
export const LEAGUE = {
  passYpgAllowed: 220,
  passPlayRate: 0.58,
  impliedTeamTotal: 22.5,
  baseSigma: 52,
} as const;

/**
 * Interpretable NFL passing-yards projection.
 * Outputs a Normal(mu, sigma) used only to price P(over/under line).
 * Coefficients are deliberately transparent so you can hill-climb them later.
 */
export function projectPassYards(
  input: PassYardsProjectionInput,
  leaguePassYpgAllowed: number = LEAGUE.passYpgAllowed,
): PassYardsProjection {
  const baseline = input.seasonYpg;
  const form = 0.4 * (input.recentYpg - input.seasonYpg);
  const matchup = 0.35 * (input.oppPassYpgAllowed - leaguePassYpgAllowed);
  const script =
    18 * (input.teamPassPlayRate - LEAGUE.passPlayRate) +
    2.2 * (input.impliedTeamTotal - LEAGUE.impliedTeamTotal);
  const home = input.isHome ? 4.5 : -2.5;
  // Wind kills deep ball volume more than short game; soft linear until stronger weather model.
  const weather = input.windMph >= 15 ? -1.4 * (input.windMph - 12) : 0;

  const mu = baseline + form + matchup + script + home + weather;
  const sigma = Math.max(
    32,
    LEAGUE.baseSigma * 0.55 + input.recentStd * 0.55 + Math.abs(form) * 0.08,
  );

  return {
    mu: round1(mu),
    sigma: round1(sigma),
    components: {
      baseline: round1(baseline),
      form: round1(form),
      matchup: round1(matchup),
      script: round1(script),
      home: round1(home),
      weather: round1(weather),
    },
  };
}

export function modelProbForSide(
  projection: PassYardsProjection,
  line: number,
  side: PropSide,
): number {
  return side === "over"
    ? probOver(projection.mu, projection.sigma, line)
    : probUnder(projection.mu, projection.sigma, line);
}

function round1(n: number): number {
  return Math.round(n * 10) / 10;
}
