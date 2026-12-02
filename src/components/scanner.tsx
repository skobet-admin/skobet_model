"use client";

import { useEffect, useState, useTransition } from "react";
import { CalibrationPanel } from "@/components/calibration-panel";
import { ClvPanel } from "@/components/clv-panel";
import { EvBoard } from "@/components/ev-board";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatEv, formatPct } from "@/lib/odds";
import type { SlateResponse } from "@/lib/types";

type SlatePayload = SlateResponse & { note?: string };

export function Scanner({ initial }: { initial: SlatePayload }) {
  const [data, setData] = useState(initial);
  const [minEvPct, setMinEvPct] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  function reload(nextMinEvPct = minEvPct) {
    startTransition(async () => {
      setError(null);
      try {
        const res = await fetch(`/api/slate?minEv=${nextMinEvPct / 100}`, {
          cache: "no-store",
        });
        if (!res.ok) throw new Error(`Slate request failed (${res.status})`);
        const json = (await res.json()) as SlatePayload;
        setData(json);
      } catch (err) {
        setError(err instanceof Error ? err.message : "Failed to refresh slate");
      }
    });
  }

  useEffect(() => {
    // Soft refresh once on mount so live key merges apply when present.
    reload(minEvPct);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="space-y-8">
      <section className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <SummaryStat
          label="Opportunities"
          value={String(data.summary.opportunities)}
          hint={`min EV ${minEvPct}%`}
        />
        <SummaryStat
          label="Avg EV"
          value={formatEv(data.summary.avgEv)}
          hint="best side per QB"
        />
        <SummaryStat
          label="Avg CLV"
          value={`${data.summary.avgClvCents >= 0 ? "+" : ""}${data.summary.avgClvCents}¢`}
          hint="sample history"
        />
        <SummaryStat
          label="+CLV rate"
          value={formatPct(data.summary.positiveClvRate, 0)}
          hint="signals that beat close"
        />
      </section>

      <Card className="border-border/80 shadow-none">
        <CardHeader className="gap-4 sm:flex-row sm:items-end sm:justify-between">
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <CardTitle className="font-[family-name:var(--font-display)] text-2xl tracking-wide">
                Pass yards EV board
              </CardTitle>
              <Badge variant={data.source === "live" ? "default" : "secondary"}>
                {data.source === "live" ? "Live odds merge" : "Sample data"}
              </Badge>
            </div>
            <CardDescription>
              {data.weekLabel}. Model = Normal(μ, σ) from form, matchup, script,
              home, and wind. Stake guide is quarter-Kelly.
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-end gap-2">
            <label className="space-y-1 text-xs text-muted-foreground">
              Min EV %
              <Input
                type="number"
                min={0}
                step={0.5}
                value={minEvPct}
                onChange={(e) => setMinEvPct(Number(e.target.value))}
                className="w-24"
              />
            </label>
            <Button onClick={() => reload(minEvPct)} disabled={pending}>
              {pending ? "Refreshing…" : "Refresh"}
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-4">
          {data.note ? (
            <p className="rounded-md border border-dashed border-border bg-muted/40 px-3 py-2 text-sm text-muted-foreground">
              {data.note}
            </p>
          ) : null}
          {error ? (
            <p className="text-sm text-destructive">{error}</p>
          ) : null}
          <EvBoard bets={data.bets} />
        </CardContent>
      </Card>

      <Tabs defaultValue="clv" className="gap-4">
        <TabsList>
          <TabsTrigger value="clv">CLV log</TabsTrigger>
          <TabsTrigger value="calibration">Calibration</TabsTrigger>
          <TabsTrigger value="model">Model card</TabsTrigger>
        </TabsList>
        <TabsContent value="clv">
          <Card className="shadow-none">
            <CardHeader>
              <CardTitle>Closing line value</CardTitle>
            </CardHeader>
            <CardContent>
              <ClvPanel rows={data.clvLog} />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="calibration">
          <Card className="shadow-none">
            <CardHeader>
              <CardTitle>Calibration</CardTitle>
            </CardHeader>
            <CardContent>
              <CalibrationPanel buckets={data.calibration} />
            </CardContent>
          </Card>
        </TabsContent>
        <TabsContent value="model">
          <Card className="shadow-none">
            <CardHeader>
              <CardTitle>Projection recipe</CardTitle>
              <CardDescription>
                Transparent coefficients — swap data, then hill-climb weights
                against CLV, not raw ROI.
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4 text-sm leading-relaxed text-muted-foreground">
              <p>
                <span className="font-medium text-foreground">μ</span> = season
                YPG + 0.40·(recent − season) + 0.35·(opp pass YPG allowed −
                league) + script (pass rate & team total) + home/away + wind
                haircut.
              </p>
              <p>
                <span className="font-medium text-foreground">σ</span> blends a
                league base with recent volatility.{" "}
                <span className="font-medium text-foreground">P(over)</span> uses
                a Normal CDF at the posted line. Two-way markets are
                multiplicatively de-vigged for fair-prob context; EV uses the
                price you can actually bet.
              </p>
              <p>
                Wire real features (snaps, dropbacks, pressure rate, coverage)
                into <code className="text-foreground">projectionInput</code>{" "}
                without changing the EV board. Bind{" "}
                <code className="text-foreground">ODDS_API_KEY</code> to merge
                live The Odds API <code className="text-foreground">player_pass_yds</code>{" "}
                quotes onto matching QB names.
              </p>
            </CardContent>
          </Card>
        </TabsContent>
      </Tabs>
    </div>
  );
}

function SummaryStat({
  label,
  value,
  hint,
}: {
  label: string;
  value: string;
  hint: string;
}) {
  return (
    <div className="rounded-lg border border-border bg-card px-4 py-3">
      <div className="text-xs uppercase tracking-[0.14em] text-muted-foreground">
        {label}
      </div>
      <div className="mt-1 font-[family-name:var(--font-display)] text-3xl tracking-wide text-foreground">
        {value}
      </div>
      <div className="text-xs text-muted-foreground">{hint}</div>
    </div>
  );
}
