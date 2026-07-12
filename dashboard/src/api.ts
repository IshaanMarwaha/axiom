import type {
  CommandSpec, RunResult, SessionTotals, SavedItem, SavedStatus,
  HoldingsResp, DirectivesResp, ScreenResp,
} from "./types"

async function j<T>(r: Response): Promise<T> {
  if (!r.ok) throw new Error((await r.text()) || `HTTP ${r.status}`)
  return r.json() as Promise<T>
}

export async function getCommands(): Promise<{ commands: CommandSpec[]; session: SessionTotals }> {
  return j(await fetch("/api/commands"))
}

export async function getHoldings(): Promise<HoldingsResp> {
  return j(await fetch("/api/holdings"))
}

export async function getDirectives(): Promise<DirectivesResp> {
  return j(await fetch("/api/directives"))
}

export async function getScreen(): Promise<ScreenResp> {
  return j(await fetch("/api/screen"))
}

export async function getSaved(): Promise<{ items: SavedItem[]; status: SavedStatus }> {
  return j(await fetch("/api/saved"))
}

export async function saveCard(payload: {
  question: string; card: unknown; markdown: string
}): Promise<{ status: SavedStatus }> {
  return j(await fetch("/api/saved", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(payload),
  }))
}

export async function deleteSaved(id: string): Promise<{ status: SavedStatus }> {
  return j(await fetch(`/api/saved/${id}`, { method: "DELETE" }))
}

export async function pinSaved(id: string): Promise<{ status: SavedStatus }> {
  return j(await fetch(`/api/saved/${id}/pin`, { method: "POST" }))
}

export interface RunCallbacks {
  onProgress: (line: string) => void
  onResult: (r: RunResult) => void
  onSession?: (s: SessionTotals) => void
  onError: (msg: string, status?: number) => void
}

// Streams an SSE run. Returns once the stream closes. Parses `event:`/`data:` frames.
export async function runCommand(
  command: string,
  params: Record<string, string>,
  cb: RunCallbacks,
): Promise<void> {
  const res = await fetch(`/api/run/${command}`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(params),
  })

  if (res.status === 409) {
    cb.onError("A council-tier run is already in progress.", 409)
    return
  }
  if (!res.ok || !res.body) {
    cb.onError((await res.text()) || `HTTP ${res.status}`, res.status)
    return
  }

  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ""

  const dispatch = (frame: string) => {
    let event = "message"
    const dataLines: string[] = []
    for (const line of frame.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim()
      else if (line.startsWith("data:")) dataLines.push(line.slice(5).trim())
    }
    if (!dataLines.length) return
    const data = JSON.parse(dataLines.join("\n"))
    if (event === "progress") cb.onProgress(data as string)
    else if (event === "result") cb.onResult(data as RunResult)
    else if (event === "session") cb.onSession?.(data as SessionTotals)
    else if (event === "error") cb.onError((data as { detail: string }).detail)
  }

  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buf.indexOf("\n\n")) !== -1) {
      const frame = buf.slice(0, idx)
      buf = buf.slice(idx + 2)
      if (frame.trim()) dispatch(frame)
    }
  }
}
