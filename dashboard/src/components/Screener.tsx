import { useEffect, useState } from "react"
import type { ScreenResp } from "../types"
import { getScreen } from "../api"

export function Screener() {
  const [data, setData] = useState<ScreenResp | null>(null)
  const [err, setErr] = useState("")

  useEffect(() => {
    getScreen().then(setData).catch((e) => setErr(String(e)))
  }, [])

  if (err) return <div className="text-sm text-rose-400">{err}</div>
  if (!data) return <div className="text-sm text-zinc-500">Loading…</div>

  const s = data.screen
  const age = data.file.age_days

  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <h2 className="text-lg font-semibold text-zinc-100">Screener</h2>
        {s?.regime && (
          <span className="rounded border border-violet-500/40 bg-violet-500/10 px-2 py-0.5 text-xs text-violet-300">
            regime: {s.regime}
          </span>
        )}
        {age != null && (
          <span
            className={`text-xs ${
              age > 1 ? "text-amber-300" : "text-zinc-500"
            }`}
          >
            {age < 1 ? "fresh (<24h)" : `${Math.floor(age)}d old`}
          </span>
        )}
      </div>

      {!s ? (
        <div className="text-sm text-zinc-500">
          No screen_candidates.json yet. Run the screen_refresh job.
        </div>
      ) : (
        <>
          {s.council && s.council.length > 0 && (
            <div className="mb-4">
              <div className="mb-1 text-xs uppercase tracking-wide text-zinc-500">
                Council shortlist
              </div>
              <div className="flex flex-wrap gap-2">
                {s.council.map((t) => (
                  <span
                    key={t}
                    className="rounded border border-zinc-700 bg-zinc-800/40 px-2 py-0.5 text-sm text-zinc-200"
                  >
                    {t}
                  </span>
                ))}
              </div>
            </div>
          )}

          {s.tier1 && s.tier1.length > 0 && (
            <div className="overflow-auto rounded-lg border border-zinc-800">
              <table className="w-full text-sm">
                <thead className="bg-zinc-900 text-xs uppercase tracking-wide text-zinc-500">
                  <tr>
                    {Object.keys(s.tier1[0]).map((k) => (
                      <th key={k} className="px-3 py-2 text-left">
                        {k}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {s.tier1.map((row, i) => (
                    <tr key={i} className="border-t border-zinc-800/60">
                      {Object.values(row).map((v, j) => (
                        <td key={j} className="px-3 py-1.5 text-zinc-300">
                          {String(v)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  )
}
