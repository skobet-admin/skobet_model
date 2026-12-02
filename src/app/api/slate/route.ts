import { NextResponse } from "next/server";
import { maybeFetchLiveOdds } from "@/lib/odds-api";
import { buildSlateResponse } from "@/lib/price-slate";

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url);
  const minEv = Number(searchParams.get("minEv") ?? "0.01");
  const live = await maybeFetchLiveOdds();
  const slate = buildSlateResponse({
    players: live.players,
    source: live.source,
    minEv: Number.isFinite(minEv) ? minEv : 0.01,
    weekLabel:
      live.source === "live"
        ? "Live odds merge · NFL pass yards"
        : undefined,
  });

  return NextResponse.json({
    ...slate,
    note: live.note,
  });
}
