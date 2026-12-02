"use client";

import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { formatAmerican, formatPct } from "@/lib/odds";
import type { ClvRow } from "@/lib/types";

export function ClvPanel({ rows }: { rows: ClvRow[] }) {
  if (rows.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No CLV rows in the sample history.
      </p>
    );
  }

  return (
    <div className="space-y-3">
      <p className="text-sm text-muted-foreground">
        Closing-line value on sample history signals. Positive cents means you
        beat the close — the early skill metric before ROI stabilizes.
      </p>
      <div className="overflow-x-auto rounded-lg border border-border">
        <Table>
          <TableHeader>
            <TableRow className="hover:bg-transparent">
              <TableHead>QB</TableHead>
              <TableHead>Side</TableHead>
              <TableHead>Bet</TableHead>
              <TableHead>Close</TableHead>
              <TableHead className="text-right">CLV¢</TableHead>
              <TableHead className="text-right">Model p</TableHead>
              <TableHead className="text-right">Result</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={`${row.player}-${row.side}-${row.book}`}>
                <TableCell className="font-medium">{row.player}</TableCell>
                <TableCell className="uppercase">{row.side}</TableCell>
                <TableCell className="tabular-nums">
                  {formatAmerican(row.betOdds)}
                  <span className="ml-1 text-xs text-muted-foreground">
                    {row.book}
                  </span>
                </TableCell>
                <TableCell className="tabular-nums">
                  {formatAmerican(row.closeOdds)}
                </TableCell>
                <TableCell
                  className={`text-right tabular-nums font-medium ${
                    row.clvCents > 0 ? "text-emerald-700" : "text-foreground"
                  }`}
                >
                  {row.clvCents >= 0 ? "+" : ""}
                  {row.clvCents}
                </TableCell>
                <TableCell className="text-right tabular-nums">
                  {formatPct(row.modelProb)}
                </TableCell>
                <TableCell className="text-right">
                  {row.hit == null ? "—" : row.hit ? "Hit" : "Miss"}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </div>
  );
}
