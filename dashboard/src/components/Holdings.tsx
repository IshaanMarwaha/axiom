import { useEffect, useState } from "react"
import type { HoldingsResp } from "../types"
import { getHoldings } from "../api"

function num(v: string | undefined): number | null {
  if (v == null || v === "" || v === "nan") return null
  const n = Number(v)
  return Number.isFinite(n) ? n : null
}

export function Holdings() {
  const [data, setData] = useState<HoldingsResp | null>(null)
  const [err, setErr] = useState("")

  useEffect(() => {
    getHoldings().then(setData).catch((e) => setErr(String(e)))
  }, [])

  if (err) return <div className="text-sm text-rose-400">{err}</div>
  if (!data) return <div className="text-sm text-zinc-500">Loading…</div>

  const age = data.file.age_days
  const staleness = !data.file.exists
    ? "holdings.csv not found"
    : age == null
    ? ""
    : `holdings.csv last edited ${age < 1 ? "today" : `${Math.floor(age)}d ago`}`

  return (
    <div>
      <div className="mb-3 flex items-center gap-3">
        <h2 className="text-lg font-semibold text-zinc-100">Holdings</h2>
        {staleness && (
          <span
            className={`rounded border px-2 py-0.5 text-xs ${
              age != null && age > 7
                ? "border-amber-500/40 bg-amber-500/10 text-amber-300"
                : "border-zinc-700 bg-zinc-800/40 text-zinc-400"
            }`}
          >
            {staleness}
          </span>
        )}
      </div>

      {data.rows.length === 0 ? (
        <div className="text-sm text-zinc-500">No holdings rows.</div>
      ) : (
        <div className="overflow-auto rounded-lg border border-zinc-800">
          <table className="w-full text-sm">
            <thead className="bg-zinc-900 text-xs uppercase tracking-wide text-zinc-500">
              <tr>
                <th className="px-3 py-2 text-left">Ticker</th>
                <th className="px-3 py-2 text-left">Sector</th>
                <th className="px-3 py-2 text-right">Qty</th>
                <th className="px-3 py-2 text-right">Mark</th>
                <th className="px-3 py-2 text-right">Mkt Value</th>
                <th className="px-3 py-2 text-right">Ret %</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((r, i) => {
                const ret = num(r.open_pnl_pct)
                return (
                  <tr key={i} className="border-t border-zinc-800/60">
                    <td className="px-3 py-1.5 font-medium text-zinc-100">
                      {r.ticker}
                    </td>
                    <td className="px-3 py-1.5 text-zinc-400">{r.sector}</td>
                    <td className="px-3 py-1.5 text-right text-zinc-300">
                      {r.quantity}
                    </td>
                    <td className="px-3 py-1.5 text-right text-zinc-300">
                      {r.mark_price}
                    </td>
                    <td className="px-3 py-1.5 text-right text-zinc-300">
                      {r.mkt_value}
                    </td>
                    <td
                      className={`px-3 py-1.5 text-right font-medium ${
                        ret == null
                          ? "text-zinc-500"
                          : ret >= 0
                          ? "text-emerald-400"
                          : "text-rose-400"
                      }`}
                    >
                      {ret == null ? "—" : `${ret >= 0 ? "+" : ""}${ret.toFixed(1)}%`}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
