import { useEffect, useState } from "react"
import type { SavedItem, SavedStatus } from "../types"
import { getSaved, deleteSaved, pinSaved } from "../api"
import { CardView } from "./CardView"

export function Saved({ refreshKey }: { refreshKey: number }) {
  const [items, setItems] = useState<SavedItem[]>([])
  const [status, setStatus] = useState<SavedStatus | null>(null)
  const [expanded, setExpanded] = useState<string | null>(null)

  const load = () =>
    getSaved().then((r) => {
      setItems(r.items)
      setStatus(r.status)
    })

  useEffect(() => {
    load()
  }, [refreshKey])

  const remove = async (id: string) => {
    await deleteSaved(id)
    load()
  }
  const pin = async (id: string) => {
    await pinSaved(id)
    load()
  }

  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <h2 className="text-lg font-semibold text-zinc-100">Saved</h2>
        {status && (
          <span className="text-xs text-zinc-500">
            {status.count}/{status.cap} · {status.pinned} pinned (pinned exempt)
          </span>
        )}
      </div>

      {items.length === 0 ? (
        <div className="text-sm text-zinc-500">Nothing saved yet.</div>
      ) : (
        <div className="space-y-2">
          {items.map((it) => (
            <div
              key={it.id}
              className="rounded-lg border border-zinc-800 bg-zinc-900/40"
            >
              <div className="flex items-center gap-2 p-3">
                <button
                  onClick={() => pin(it.id)}
                  title={it.pinned ? "Unpin" : "Pin"}
                  className={it.pinned ? "text-accent" : "text-zinc-600 hover:text-zinc-300"}
                >
                  ★
                </button>
                <button
                  onClick={() =>
                    setExpanded((e) => (e === it.id ? null : it.id))
                  }
                  className="flex-1 text-left"
                >
                  <div className="text-sm font-medium text-zinc-200">
                    {it.question}
                  </div>
                  {it.card?.conclusion && (
                    <div className="text-xs text-zinc-400">
                      {it.card.conclusion}
                    </div>
                  )}
                </button>
                <button
                  onClick={() => remove(it.id)}
                  className="text-xs text-zinc-500 hover:text-rose-400"
                >
                  delete
                </button>
              </div>
              {expanded === it.id && (
                <div className="border-t border-zinc-800 p-3">
                  <CardView card={it.card} markdown={it.markdown} />
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
