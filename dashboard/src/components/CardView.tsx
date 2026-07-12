import { useState } from "react"
import type { Card } from "../types"

const CHIP_COLORS: Record<string, string> = {
  DECISION: "bg-accent/15 text-accent border-accent/30",
  CONVICTION: "bg-amber-500/15 text-amber-300 border-amber-500/30",
  HORIZON: "bg-sky-500/15 text-sky-300 border-sky-500/30",
  DIRECTION: "bg-violet-500/15 text-violet-300 border-violet-500/30",
  CONFIDENCE: "bg-violet-500/15 text-violet-300 border-violet-500/30",
  ALLOCATION: "bg-emerald-500/15 text-emerald-300 border-emerald-500/30",
}

export function CardView({
  card,
  markdown,
  onSave,
  saved,
}: {
  card: Card | null
  markdown: string
  onSave?: () => void
  saved?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)

  const copy = async () => {
    await navigator.clipboard.writeText(markdown)
    setCopied(true)
    setTimeout(() => setCopied(false), 1500)
  }

  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/60 overflow-hidden">
      <div className="p-4">
        {card ? (
          <>
            <div className="text-base font-semibold leading-snug text-zinc-100">
              {card.subject && (
                <span className="text-accent mr-2">{card.subject}</span>
              )}
              {card.conclusion || "(no conclusion parsed)"}
            </div>

            {card.why.length > 0 && (
              <ul className="mt-3 space-y-1.5">
                {card.why.map((w, i) => (
                  <li key={i} className="flex gap-2 text-sm text-zinc-300">
                    <span className="text-accent select-none">›</span>
                    <span>{w}</span>
                  </li>
                ))}
              </ul>
            )}

            {Object.keys(card.chips).length > 0 && (
              <div className="mt-3 flex flex-wrap gap-2">
                {Object.entries(card.chips).map(([k, v]) => (
                  <span
                    key={k}
                    className={`rounded border px-2 py-0.5 text-xs font-medium ${
                      CHIP_COLORS[k] || "bg-zinc-700/30 text-zinc-300 border-zinc-600/40"
                    }`}
                  >
                    {k} {v}
                  </span>
                ))}
              </div>
            )}

            {card.falsifier && (
              <div className="mt-3 text-xs text-zinc-400">
                <span className="text-rose-400 font-medium">Falsifier: </span>
                {card.falsifier}
              </div>
            )}
          </>
        ) : (
          <div className="text-sm text-zinc-400">
            No structured card — see the full output below.
          </div>
        )}
      </div>

      <div className="flex items-center gap-2 border-t border-zinc-800 px-4 py-2 text-xs">
        <button
          onClick={() => setOpen((o) => !o)}
          className="text-zinc-300 hover:text-accent transition-colors"
        >
          {open ? "▾ Hide full output" : "▸ Show full output"}
        </button>
        <div className="flex-1" />
        <button onClick={copy} className="text-zinc-400 hover:text-accent">
          {copied ? "copied ✓" : "copy"}
        </button>
        {onSave && (
          <button
            onClick={onSave}
            disabled={saved}
            className="text-zinc-400 hover:text-accent disabled:text-emerald-400 disabled:cursor-default"
          >
            {saved ? "saved ✓" : "save"}
          </button>
        )}
      </div>

      {open && (
        <pre className="max-h-[28rem] overflow-auto border-t border-zinc-800 bg-zinc-950/60 p-4 text-xs leading-relaxed text-zinc-300 whitespace-pre-wrap font-mono">
          {markdown}
        </pre>
      )}
    </div>
  )
}
