import type { AmericanOdds, BookQuote, SlatePlayer } from "./types";
import { SAMPLE_SLATE } from "./sample-data";

type OddsApiOutcome = {
  name: string;
  description?: string;
  price: number;
  point?: number;
};

type OddsApiMarket = {
  key: string;
  outcomes: OddsApiOutcome[];
};

type OddsApiBookmaker = {
  key: string;
  title: string;
  markets: OddsApiMarket[];
};

type OddsApiEvent = {
  id: string;
  commence_time: string;
  home_team: string;
  away_team: string;
  bookmakers?: OddsApiBookmaker[];
};

const SPORT = "americanfootball_nfl";
const MARKET = "player_pass_yds";

function decimalToAmericanPrice(decimal: number): AmericanOdds {
  if (decimal >= 2) return Math.round((decimal - 1) * 100);
  return Math.round(-100 / (decimal - 1));
}

/**
 * Optional live odds merge via The Odds API.
 * Requires ODDS_API_KEY. Projections still come from the local feature sheet;
 * this only replaces book quotes when player names match.
 */
export async function maybeFetchLiveOdds(
  basePlayers: SlatePlayer[] = SAMPLE_SLATE,
): Promise<{ players: SlatePlayer[]; source: "sample" | "live"; note?: string }> {
  const apiKey = process.env.ODDS_API_KEY;
  if (!apiKey) {
    return {
      players: basePlayers,
      source: "sample",
      note: "ODDS_API_KEY not set — using sample multi-book lines.",
    };
  }

  try {
    const eventsUrl = new URL(
      `https://api.the-odds-api.com/v4/sports/${SPORT}/events`,
    );
    eventsUrl.searchParams.set("apiKey", apiKey);
    const eventsRes = await fetch(eventsUrl.toString(), { next: { revalidate: 60 } });
    if (!eventsRes.ok) {
      return {
        players: basePlayers,
        source: "sample",
        note: `Odds API events failed (${eventsRes.status}); sample slate retained.`,
      };
    }
    const events = (await eventsRes.json()) as OddsApiEvent[];
    if (!Array.isArray(events) || events.length === 0) {
      return {
        players: basePlayers,
        source: "sample",
        note: "No live NFL events returned; sample slate retained.",
      };
    }

    // Cap event odds calls to keep quota sane on a free/dev key.
    const slice = events.slice(0, 6);
    const quotesByPlayer = new Map<
      string,
      { line: number; books: BookQuote[]; kickoff: string; matchup: string }
    >();

    for (const event of slice) {
      const oddsUrl = new URL(
        `https://api.the-odds-api.com/v4/sports/${SPORT}/events/${event.id}/odds`,
      );
      oddsUrl.searchParams.set("apiKey", apiKey);
      oddsUrl.searchParams.set("regions", "us");
      oddsUrl.searchParams.set("markets", MARKET);
      oddsUrl.searchParams.set("oddsFormat", "american");
      const oddsRes = await fetch(oddsUrl.toString(), { next: { revalidate: 60 } });
      if (!oddsRes.ok) continue;
      const detail = (await oddsRes.json()) as OddsApiEvent;
      const bookmakers = detail.bookmakers ?? [];
      for (const book of bookmakers) {
        const market = book.markets.find((m) => m.key === MARKET);
        if (!market) continue;
        const byDesc = new Map<string, OddsApiOutcome[]>();
        for (const outcome of market.outcomes) {
          const key = (outcome.description ?? "").toLowerCase();
          if (!key) continue;
          const list = byDesc.get(key) ?? [];
          list.push(outcome);
          byDesc.set(key, list);
        }
        for (const [playerKey, outcomes] of byDesc) {
          const over = outcomes.find((o) => o.name.toLowerCase() === "over");
          const under = outcomes.find((o) => o.name.toLowerCase() === "under");
          if (!over || !under || over.point == null) continue;
          const existing = quotesByPlayer.get(playerKey) ?? {
            line: over.point,
            books: [],
            kickoff: event.commence_time,
            matchup: `${event.away_team} @ ${event.home_team}`,
          };
          existing.books.push({
            book: book.title,
            overOdds:
              typeof over.price === "number" && over.price > 50
                ? Math.round(over.price)
                : decimalToAmericanPrice(over.price),
            underOdds:
              typeof under.price === "number" && under.price > 50
                ? Math.round(under.price)
                : decimalToAmericanPrice(under.price),
          });
          quotesByPlayer.set(playerKey, existing);
        }
      }
    }

    let merged = 0;
    const players = basePlayers.map((player) => {
      const key = player.player.toLowerCase();
      const live = quotesByPlayer.get(key);
      if (!live || live.books.length === 0) return player;
      merged += 1;
      return {
        ...player,
        line: live.line,
        kickoff: live.kickoff,
        books: live.books,
      };
    });

    return {
      players,
      source: merged > 0 ? "live" : "sample",
      note:
        merged > 0
          ? `Merged live pass-yard lines for ${merged} sample QBs from The Odds API.`
          : "Live odds fetched but no name matches against the feature sheet; sample retained.",
    };
  } catch {
    return {
      players: basePlayers,
      source: "sample",
      note: "Odds API request error; sample slate retained.",
    };
  }
}
