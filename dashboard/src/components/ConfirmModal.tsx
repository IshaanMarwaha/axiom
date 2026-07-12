import type { CommandSpec } from "../types"

export function ConfirmModal({
  cmd,
  onConfirm,
  onCancel,
}: {
  cmd: CommandSpec
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60"
      onClick={onCancel}
    >
      <div
        className="w-[26rem] rounded-lg border border-zinc-700 bg-zinc-900 p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="text-sm font-semibold text-zinc-100">
          Run {cmd.label}?
        </div>
        <p className="mt-2 text-sm text-zinc-400">
          This is a <span className="text-amber-300 font-medium">council-tier</span>{" "}
          run — 7 reasoning seats plus a Chairman. Estimated cost{" "}
          <span className="text-accent font-medium">{cmd.est_cost}</span>. It will
          auto-log a directive.
        </p>
        <div className="mt-5 flex justify-end gap-2">
          <button
            onClick={onCancel}
            className="rounded border border-zinc-700 px-3 py-1.5 text-sm text-zinc-300 hover:bg-zinc-800"
          >
            Cancel
          </button>
          <button
            onClick={onConfirm}
            className="rounded bg-accent/20 border border-accent/40 px-3 py-1.5 text-sm font-medium text-accent hover:bg-accent/30"
          >
            Run council
          </button>
        </div>
      </div>
    </div>
  )
}
