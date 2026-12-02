"use client";

import { Badge } from "@/components/ui/badge";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatAmerican, formatEv, formatPct } from "@/lib/odds";
import type { RankedBet } from "@/lib/types";

export function EvBoard({ bets }: { bets: RankedBet[] }) {
  if (bets.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No pass-yard sides clear the EV filter on this slate.
      </p>
    );
  }

  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <Table>
        <TableHeader>
          <TableRow className="hover:bg-transparent">
            <TableHead>QB</TableHead>
            <TableHead>Line</TableHead>
            <TableHead>Model μ / σ</TableHead>
            <TableHead>Best side</TableHead>
            <TableHead>Book</TableHead>
            <TableHead className="text-right">Model p</TableHead>
            <TableHead className="text-right">EV</TableHead>
            <TableHead className="text-right">¼ Kelly</TableHead>
            <TableHead className="text-right">CLV¢</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {bets.map((bet) => (
            <TableRow key={bet.playerId}>
              <TableCell>
                <div className="font-medium">{bet.player}</div>
                <div className="text-xs text-muted-foreground">
                  {bet.team} vs {bet.opponent}
                </div>
              </TableCell>
              <TableCell className="tabular-nums">{bet.line}</TableCell>
              <TableCell className="tabular-nums text-muted-foreground">
                {bet.mu.toFixed(1)} / {bet.sigma.toFixed(1)}
              </TableCell>
              <TableCell>
                <Badge
                  variant={bet.best.side === "over" ? "default" : "secondary"}
                  className="uppercase"
                >
                  {bet.best.side} {formatAmerican(bet.best.odds)}
                </Badge>
              </TableCell>
              <TableCell>{bet.best.book}</TableCell>
              <TableCell className="text-right tabular-nums">
                {formatPct(bet.best.modelProb)}
              </TableCell>
              <TableCell
                className={`text-right tabular-nums font-medium ${
                  bet.best.ev >= 0.03 ? "text-emerald-700" : "text-foreground"
                }`}
              >
                {formatEv(bet.best.ev)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {formatPct(bet.best.kelly, 2)}
              </TableCell>
              <TableCell className="text-right tabular-nums">
                {bet.best.clvCents == null
                  ? "—"
                  : `${bet.best.clvCents >= 0 ? "+" : ""}${bet.best.clvCents}`}
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
