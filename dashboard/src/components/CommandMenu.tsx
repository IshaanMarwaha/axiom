import type { CommandSpec } from "../types"

const TIER_DOT: Record<string, string> = {
  free: "bg-emerald-400",
  cheap: "bg-sky-400",
  council: "bg-amber-400",
}

export function CommandMenu({
  commands,
  active,
  onSelect,
}: {
  commands: CommandSpec[]
  active: string | null
  onSelect: (name: string) => void
}) {
  return (
    <div className="space-y-0.5">
      {commands.map((c) => (
        <button
          key={c.name}
          onClick={() => onSelect(c.name)}
          className={`group relative flex w-full items-center gap-2 rounded px-2.5 py-1.5 text-left text-sm transition-colors ${
            active === c.name
              ? "bg-zinc-800 text-zinc-100"
              : "text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200"
          }`}
        >
          <span className={`h-1.5 w-1.5 rounded-full ${TIER_DOT[c.cost_tier]}`} />
          <span className="flex-1">{c.label}</span>

          {/* tooltip on hover/focus */}
          <span className="pointer-events-none absolute left-full top-0 z-20 ml-2 hidden w-64 rounded-md border border-zinc-700 bg-zinc-900 p-3 text-xs leading-relaxed text-zinc-300 shadow-xl group-hover:block group-focus:block">
            <span className="block font-medium text-zinc-100">{c.label}</span>
            <span className="mt-1 block text-zinc-400">{c.blurb}</span>
            <span className="mt-2 block text-accent">
              {c.cost_tier} · {c.est_cost}
            </span>
          </span>
        </button>
      ))}
    </div>
  )
}
