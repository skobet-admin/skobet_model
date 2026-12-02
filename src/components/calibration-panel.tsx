"use client";

import type { CalibrationBucket } from "@/lib/types";
import { formatPct } from "@/lib/odds";

export function CalibrationPanel({ buckets }: { buckets: CalibrationBucket[] }) {
  if (buckets.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Not enough settled sample bets to chart calibration yet.
      </p>
    );
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        Preferred-side hit rate vs model probability on the sample history.
        Buckets should track the diagonal before you trust EV.
      </p>
      <div className="space-y-3">
        {buckets.map((bucket) => {
          const predWidth = Math.min(100, bucket.predicted * 100);
          const obsWidth = Math.min(100, bucket.observed * 100);
          return (
            <div key={bucket.label} className="space-y-1.5">
              <div className="flex items-baseline justify-between gap-3 text-sm">
                <span className="font-medium">{bucket.label}</span>
                <span className="text-muted-foreground tabular-nums">
                  pred {formatPct(bucket.predicted)} · obs{" "}
                  {formatPct(bucket.observed)} · n={bucket.n}
                </span>
              </div>
              <div className="space-y-1">
                <div className="h-2 rounded-full bg-muted">
                  <div
                    className="h-2 rounded-full bg-foreground/30"
                    style={{ width: `${predWidth}%` }}
                    title="Predicted"
                  />
                </div>
                <div className="h-2 rounded-full bg-muted">
                  <div
                    className="h-2 rounded-full bg-emerald-700"
                    style={{ width: `${obsWidth}%` }}
                    title="Observed"
                  />
                </div>
              </div>
            </div>
          );
        })}
      </div>
      <div className="flex gap-4 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2 w-4 rounded-full bg-foreground/30" />
          Predicted
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="inline-block h-2 w-4 rounded-full bg-emerald-700" />
          Observed
        </span>
      </div>
    </div>
  );
}
