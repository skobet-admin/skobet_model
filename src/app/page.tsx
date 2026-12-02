import { Scanner } from "@/components/scanner";
import { buildSlateResponse } from "@/lib/price-slate";

export default function Home() {
  const initial = buildSlateResponse();

  return (
    <main className="relative flex-1 overflow-hidden">
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 -z-10"
        style={{
          background:
            "radial-gradient(1200px 500px at 10% -10%, color-mix(in oklab, var(--turf) 28%, transparent), transparent 60%), radial-gradient(900px 420px at 100% 0%, color-mix(in oklab, var(--chalk) 55%, transparent), transparent 55%), linear-gradient(180deg, var(--background), color-mix(in oklab, var(--turf) 6%, var(--background)))",
        }}
      />
      <div className="mx-auto flex w-full max-w-6xl flex-col gap-10 px-4 py-10 sm:px-6 lg:px-8 lg:py-14">
        <header className="max-w-3xl space-y-4">
          <p className="text-xs font-medium uppercase tracking-[0.22em] text-emerald-800">
            Yardline · NFL props
          </p>
          <h1 className="font-[family-name:var(--font-display)] text-5xl leading-[0.95] tracking-wide text-foreground sm:text-6xl">
            Pass yards
            <span className="block text-emerald-800">value scanner</span>
          </h1>
          <p className="max-w-2xl text-base text-muted-foreground sm:text-lg">
            Paper-trade NFL passing-yard overs/unders: project a distribution,
            price it against multi-book lines, and track closing-line value
            before you ever size a real stake.
          </p>
        </header>

        <Scanner initial={initial} />

        <footer className="border-t border-border pt-6 text-xs text-muted-foreground">
          Engineering tool for model development — not betting advice. Sample
          slate ships by default; bind ODDS_API_KEY to merge live pass-yard
          quotes from The Odds API.
        </footer>
      </div>
    </main>
  );
}
