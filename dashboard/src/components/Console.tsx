import { useState } from "react"
import type { CommandSpec, RunResult, SessionTotals } from "../types"
import { runCommand, saveCard } from "../api"
import { CardView } from "./CardView"
import { ConfirmModal } from "./ConfirmModal"

const TIER_BADGE: Record<string, string> = {
  free: "text-emerald-400",
  cheap: "text-sky-400",
  council: "text-amber-400",
}

export function Console({
  cmd,
  onSession,
  onToast,
  onSaved,
}: {
  cmd: CommandSpec
  onSession: (s: SessionTotals) => void
  onToast: (msg: string, kind?: "info" | "error") => void
  onSaved: () => void
}) {
  const [values, setValues] = useState<Record<string, string>>({})
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState<string[]>([])
  const [result, setResult] = useState<RunResult | null>(null)
  const [confirm, setConfirm] = useState(false)
  const [saved, setSaved] = useState(false)

  const setVal = (k: string, v: string) => setValues((p) => ({ ...p, [k]: v }))

  const missingRequired = cmd.params.some(
    (p) => p.required && !(values[p.name] || "").trim(),
  )

  const doRun = async () => {
    setRunning(true)
    setProgress([])
    setResult(null)
    setSaved(false)
    await runCommand(cmd.name, values, {
      onProgress: (line) => setProgress((p) => [...p, line]),
      onResult: (r) => setResult(r),
      onSession: (s) => onSession(s),
      onError: (msg, status) =>
        onToast(status === 409 ? msg : `Run failed: ${msg}`, "error"),
    })
    setRunning(false)
  }

  const start = () => {
    if (cmd.cost_tier === "council") setConfirm(true)
    else doRun()
  }

  const save = async () => {
    if (!result) return
    const question =
      values.question || values.ticker || values.instruction || cmd.label
    const { status } = await saveCard({
      question,
      card: result.card,
      markdown: result.markdown,
    })
    setSaved(true)
    onSaved()
    onToast(`Saved (${status.count}/${status.cap})`)
  }

  return (
    <div className="space-y-4">
      <div>
        <div className="flex items-center gap-3">
          <h2 className="text-lg font-semibold text-zinc-100">{cmd.label}</h2>
          <span className={`text-xs font-medium ${TIER_BADGE[cmd.cost_tier]}`}>
            {cmd.cost_tier} · {cmd.est_cost}
          </span>
        </div>
        <p className="mt-1 text-sm text-zinc-400">{cmd.blurb}</p>
      </div>

      <div className="space-y-3 rounded-lg border border-zinc-800 bg-zinc-900/40 p-4">
        {cmd.params.length === 0 && (
          <p className="text-sm text-zinc-500">No parameters.</p>
        )}
        {cmd.params.map((p) =>
          p.type === "textarea" ? (
            <label key={p.name} className="block">
              <span className="text-xs text-zinc-400">{p.label}</span>
              <textarea
                rows={3}
                placeholder={p.placeholder}
                value={values[p.name] || ""}
                onChange={(e) => setVal(p.name, e.target.value)}
                className="mt-1 w-full resize-y rounded border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-accent"
              />
            </label>
          ) : (
            <label key={p.name} className="block">
              <span className="text-xs text-zinc-400">{p.label}</span>
              <input
                placeholder={p.placeholder}
                value={values[p.name] || ""}
                onChange={(e) => setVal(p.name, e.target.value)}
                className="mt-1 w-full rounded border border-zinc-700 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 outline-none focus:border-accent"
              />
            </label>
          ),
        )}
        <button
          onClick={start}
          disabled={running || missingRequired}
          className="rounded bg-accent/20 border border-accent/40 px-4 py-1.5 text-sm font-medium text-accent hover:bg-accent/30 disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {running ? "Running…" : "Run"}
        </button>
      </div>

      {(running || progress.length > 0) && (
        <div className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-3">
          <div className="mb-1 text-xs uppercase tracking-wide text-zinc-500">
            Progress
          </div>
          <div className="max-h-40 overflow-auto font-mono text-xs leading-relaxed text-zinc-400">
            {progress.map((l, i) => (
              <div key={i}>{l}</div>
            ))}
            {running && <div className="text-accent animate-pulse">▌</div>}
          </div>
        </div>
      )}

      {result && (
        <CardView
          card={result.card}
          markdown={result.markdown}
          onSave={save}
          saved={saved}
        />
      )}

      {confirm && (
        <ConfirmModal
          cmd={cmd}
          onCancel={() => setConfirm(false)}
          onConfirm={() => {
            setConfirm(false)
            doRun()
          }}
        />
      )}
    </div>
  )
}
