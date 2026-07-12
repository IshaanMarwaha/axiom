import { useEffect, useState } from "react"
import type { DirectivesResp } from "../types"
import { getDirectives } from "../api"

function ttlRemaining(expires_on?: string): string {
  if (!expires_on) return ""
  const days = Math.ceil(
    (new Date(expires_on).getTime() - Date.now()) / 86400000,
  )
  if (Number.isNaN(days)) return ""
  return days <= 0 ? "expired" : `${days}d left`
}

const STATUS_COLOR: Record<string, string> = {
  ACTIVE: "border-emerald-500/40 bg-emerald-500/10 text-emerald-300",
}

export function Directives() {
  const [data, setData] = useState<DirectivesResp | null>(null)
  const [err, setErr] = useState("")

  useEffect(() => {
    getDirectives().then(setData).catch((e) => setErr(String(e)))
  }, [])

  if (err) return <div className="text-sm text-rose-400">{err}</div>
  if (!data) return <div className="text-sm text-zinc-500">Loading…</div>

  const active = data.directives.filter((d) => d.status === "ACTIVE")
  const shown = active.length ? active : data.directives

  return (
    <div>
      <h2 className="mb-3 text-lg font-semibold text-zinc-100">
        Standing Directives
      </h2>
      {shown.length === 0 ? (
        <div className="text-sm text-zinc-500">No directives logged.</div>
      ) : (
        <div className="space-y-2">
          {shown.map((d) => (
            <div
              key={d.id}
              className="rounded-lg border border-zinc-800 bg-zinc-900/40 p-3"
            >
              <div className="flex items-center gap-2">
                <span className="font-semibold text-zinc-100">{d.ticker}</span>
                <span className="text-accent text-sm">{d.action}</span>
                <span
                  className={`rounded border px-2 py-0.5 text-xs ${
                    STATUS_COLOR[d.status] ||
                    "border-zinc-700 bg-zinc-800/40 text-zinc-400"
                  }`}
                >
                  {d.status}
                </span>
                <span className="text-xs text-zinc-500">{d.conviction}</span>
                <div className="flex-1" />
                {d.expires_on && (
                  <span className="text-xs text-zinc-500">
                    {ttlRemaining(d.expires_on)}
                  </span>
                )}
              </div>
              {d.one_liner && (
                <p className="mt-1.5 text-sm text-zinc-300">{d.one_liner}</p>
              )}
              {d.falsifier && (
                <p className="mt-1 text-xs text-zinc-400">
                  <span className="text-rose-400">Falsifier: </span>
                  {d.falsifier}
                </p>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
