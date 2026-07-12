import { useEffect, useState } from "react"
import type { CommandSpec, SessionTotals } from "./types"
import { getCommands } from "./api"
import { CommandMenu } from "./components/CommandMenu"
import { Console } from "./components/Console"
import { Holdings } from "./components/Holdings"
import { Directives } from "./components/Directives"
import { Saved } from "./components/Saved"
import { Screener } from "./components/Screener"

type View = "console" | "holdings" | "directives" | "saved" | "screener"

const VIEWS: { id: View; label: string }[] = [
  { id: "holdings", label: "Holdings" },
  { id: "directives", label: "Directives" },
  { id: "saved", label: "Saved" },
  { id: "screener", label: "Screener" },
]

interface Toast {
  msg: string
  kind: "info" | "error"
}

export default function App() {
  const [commands, setCommands] = useState<CommandSpec[]>([])
  const [session, setSession] = useState<SessionTotals | null>(null)
  const [view, setView] = useState<View>("console")
  const [selected, setSelected] = useState<string | null>(null)
  const [toast, setToast] = useState<Toast | null>(null)
  const [savedKey, setSavedKey] = useState(0)
  const [err, setErr] = useState("")

  useEffect(() => {
    getCommands()
      .then((r) => {
        setCommands(r.commands)
        setSession(r.session)
        if (r.commands.length) setSelected(r.commands[0].name)
      })
      .catch((e) => setErr(String(e)))
  }, [])

  const showToast = (msg: string, kind: "info" | "error" = "info") => {
    setToast({ msg, kind })
    setTimeout(() => setToast(null), 3500)
  }

  const selectCommand = (name: string) => {
    setSelected(name)
    setView("console")
  }

  const activeCmd = commands.find((c) => c.name === selected) || null

  return (
    <div className="flex h-full">
      {/* left rail */}
      <aside className="flex w-60 shrink-0 flex-col border-r border-zinc-800 bg-zinc-950/80">
        <div className="px-4 py-4">
          <div className="text-lg font-bold tracking-widest text-zinc-100">
            AXIOM
          </div>
          <div className="text-[11px] uppercase tracking-wide text-zinc-600">
            Dashboard v1
          </div>
        </div>

        <div className="px-3">
          <div className="mb-1 px-1 text-[11px] uppercase tracking-wide text-zinc-600">
            Commands
          </div>
          <CommandMenu
            commands={commands}
            active={view === "console" ? selected : null}
            onSelect={selectCommand}
          />
        </div>

        <div className="mt-4 px-3">
          <div className="mb-1 px-1 text-[11px] uppercase tracking-wide text-zinc-600">
            Views
          </div>
          <div className="space-y-0.5">
            {VIEWS.map((v) => (
              <button
                key={v.id}
                onClick={() => setView(v.id)}
                className={`block w-full rounded px-2.5 py-1.5 text-left text-sm transition-colors ${
                  view === v.id
                    ? "bg-zinc-800 text-zinc-100"
                    : "text-zinc-400 hover:bg-zinc-800/50 hover:text-zinc-200"
                }`}
              >
                {v.label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex-1" />
        {session && (
          <div className="border-t border-zinc-800 px-4 py-3 text-[11px] text-zinc-500">
            session · {session.queries} runs · ${session.cost.toFixed(4)}
          </div>
        )}
      </aside>

      {/* main */}
      <main className="flex-1 overflow-auto">
        <div className="mx-auto max-w-3xl px-6 py-6">
          {err && <div className="text-sm text-rose-400">{err}</div>}
          {view === "console" && activeCmd && (
            <Console
              cmd={activeCmd}
              onSession={setSession}
              onToast={showToast}
              onSaved={() => setSavedKey((k) => k + 1)}
            />
          )}
          {view === "holdings" && <Holdings />}
          {view === "directives" && <Directives />}
          {view === "saved" && <Saved refreshKey={savedKey} />}
          {view === "screener" && <Screener />}
        </div>
      </main>

      {toast && (
        <div
          className={`fixed bottom-5 right-5 z-50 rounded-lg border px-4 py-2.5 text-sm shadow-xl ${
            toast.kind === "error"
              ? "border-rose-500/40 bg-rose-500/10 text-rose-200"
              : "border-accent/40 bg-zinc-900 text-zinc-200"
          }`}
        >
          {toast.msg}
        </div>
      )}
    </div>
  )
}
