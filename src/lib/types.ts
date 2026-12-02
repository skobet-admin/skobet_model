export type AmericanOdds = number;

export type BookQuote = {
  book: string;
  overOdds: AmericanOdds;
  underOdds: AmericanOdds;
  /** Optional closing consensus for CLV logging (American). */
  closeOverOdds?: AmericanOdds;
  closeUnderOdds?: AmericanOdds;
};

export type PassYardsProjectionInput = {
  seasonYpg: number;
  recentYpg: number;
  recentStd: number;
  oppPassYpgAllowed: number;
  teamPassPlayRate: number;
  impliedTeamTotal: number;
  isHome: boolean;
  windMph: number;
};

export type PassYardsProjection = {
  mu: number;
  sigma: number;
  components: {
    baseline: number;
    form: number;
    matchup: number;
    script: number;
    home: number;
    weather: number;
  };
};

export type PropSide = "over" | "under";

export type PricedSide = {
  side: PropSide;
  book: string;
  odds: AmericanOdds;
  decimalOdds: number;
  modelProb: number;
  impliedProb: number;
  fairProb: number;
  ev: number;
  kelly: number;
  clvCents: number | null;
};

export type SlatePlayer = {
  id: string;
  player: string;
  team: string;
  opponent: string;
  kickoff: string;
  line: number;
  projectionInput: PassYardsProjectionInput;
  books: BookQuote[];
  /** Settled yards when known (sample / backtest). */
  actualYards?: number;
};

export type RankedBet = {
  playerId: string;
  player: string;
  team: string;
  opponent: string;
  kickoff: string;
  line: number;
  mu: number;
  sigma: number;
  best: PricedSide;
  allSides: PricedSide[];
  projection: PassYardsProjection;
};

export type CalibrationBucket = {
  label: string;
  predicted: number;
  observed: number;
  n: number;
};

export type ClvRow = {
  player: string;
  side: PropSide;
  book: string;
  betOdds: AmericanOdds;
  closeOdds: AmericanOdds;
  clvCents: number;
  modelProb: number;
  hit: boolean | null;
};

export type SlateResponse = {
  source: "sample" | "live";
  generatedAt: string;
  weekLabel: string;
  leagueAvgPassYpgAllowed: number;
  bets: RankedBet[];
  calibration: CalibrationBucket[];
  clvLog: ClvRow[];
  summary: {
    opportunities: number;
    avgEv: number;
    avgClvCents: number;
    positiveClvRate: number;
  };
};
