"""
python -m uvicorn dashboard_server:app --port 8000 
and 
cd dashboard && npm run dev 

dashboard_server.py — FastAPI app for the AXIOM dashboard (localhost only).

Read-only endpoints expose holdings / directives / screener / saved store.
POST /api/run/{command} streams progress over SSE: the handler runs in a worker
thread with stdout redirected into a queue, so every print() the engine already
emits becomes a `progress` event; the final structured dict is the `result` event.

A module-level lock rejects a second council-tier run with HTTP 409 while one is
in flight (single-user, single-GPU-of-attention assumption).

Run:  uvicorn dashboard_server:app --port 8000
"""

import io
import os
import json
import queue
import threading
import contextlib

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

import dash_api

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DIRECTIVES_FILE = os.path.join(SCRIPT_DIR, "axiom_directives.json")
SCREEN_FILE     = os.path.join(SCRIPT_DIR, "screen_candidates.json")
HOLDINGS_FILE   = os.path.join(SCRIPT_DIR, "holdings.csv")
DIST_DIR        = os.path.join(SCRIPT_DIR, "dashboard", "dist")

app = FastAPI(title="AXIOM Dashboard")

# Dev: Vite (5173) proxies /api → here, but allow direct cross-origin too.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Only one council-tier run at a time.
_COUNCIL_LOCK = threading.Lock()


def _mtime_info(path: str) -> dict:
    if not os.path.exists(path):
        return {"exists": False, "mtime": None, "age_days": None}
    mtime = os.path.getmtime(path)
    import time
    return {"exists": True, "mtime": mtime, "age_days": (time.time() - mtime) / 86400.0}


def _read_json(path: str):
    if not os.path.exists(path):
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            # parse_constant: data files written by the screen job can carry
            # literal NaN/Infinity (Python's encoder is lenient); FastAPI's
            # strict JSON encoder would 500 on them — map to null here.
            return json.load(f, parse_constant=lambda _c: None)
    except Exception:
        return None


# ─────────────────────────────────────────────
#  METADATA / READ-ONLY ENDPOINTS
# ─────────────────────────────────────────────
@app.get("/api/commands")
def get_commands():
    return {"commands": dash_api.registry_public(), "session": dash_api.SESSION.totals()}


@app.get("/api/holdings")
def get_holdings():
    import agent
    df = agent._read_holdings_rows()          # the ONLY csv read path (invariant)
    # via to_json so NaN (blank csv cells on option/cash rows) becomes null —
    # raw to_dict() hands NaN floats to the JSON encoder, which rejects them (500)
    rows = json.loads(df.to_json(orient="records")) if not df.empty else []
    return {"rows": rows, "file": _mtime_info(HOLDINGS_FILE)}


@app.get("/api/directives")
def get_directives():
    data = _read_json(DIRECTIVES_FILE) or {"directives": []}
    return {"directives": data.get("directives", []),
            "last_updated": data.get("last_updated"),
            "file": _mtime_info(DIRECTIVES_FILE)}


@app.get("/api/screen")
def get_screen():
    data = _read_json(SCREEN_FILE)
    return {"screen": data, "file": _mtime_info(SCREEN_FILE)}


# ─────────────────────────────────────────────
#  SAVED Q&A STORE
# ─────────────────────────────────────────────
@app.get("/api/saved")
def list_saved():
    return {"items": dash_api.load_saved(), "status": dash_api.saved_status()}


@app.post("/api/saved")
async def create_saved(request: Request):
    body = await request.json()
    entry = dash_api.add_saved(
        question=body.get("question", ""),
        card=body.get("card"),
        markdown=body.get("markdown", ""),
    )
    return {"entry": entry, "status": dash_api.saved_status()}


@app.delete("/api/saved/{item_id}")
def remove_saved(item_id: str):
    ok = dash_api.delete_saved(item_id)
    if not ok:
        raise HTTPException(status_code=404, detail="not found")
    return {"ok": True, "status": dash_api.saved_status()}


@app.post("/api/saved/{item_id}/pin")
def pin_saved(item_id: str):
    entry = dash_api.toggle_pin(item_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="not found")
    return {"entry": entry, "status": dash_api.saved_status()}


# ─────────────────────────────────────────────
#  RUN A COMMAND — SSE STREAM
# ─────────────────────────────────────────────
class _QueueWriter(io.TextIOBase):
    """File-like object: every written line is pushed onto a queue as a
    `progress` event. Buffers partial lines until a newline arrives."""
    def __init__(self, q: queue.Queue):
        self.q = q
        self._buf = ""

    def write(self, s: str) -> int:
        self._buf += s
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                self.q.put(("progress", line.rstrip()))
        return len(s)

    def flush(self):
        if self._buf.strip():
            self.q.put(("progress", self._buf.rstrip()))
            self._buf = ""


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@app.post("/api/run/{command}")
async def run_command(command: str, request: Request):
    cmd = dash_api.get_command(command)
    if cmd is None:
        raise HTTPException(status_code=404, detail=f"unknown command: {command}")
    try:
        params = await request.json()
    except Exception:
        params = {}

    is_council = cmd.get("cost_tier") == "council"
    if is_council and not _COUNCIL_LOCK.acquire(blocking=False):
        return JSONResponse(
            status_code=409,
            content={"detail": "a council-tier run is already in progress"})

    q: queue.Queue = queue.Queue()

    def worker():
        writer = _QueueWriter(q)
        try:
            with contextlib.redirect_stdout(writer):
                result = dash_api.run_command(command, params)
            writer.flush()
            q.put(("result", result))
        except Exception as exc:
            writer.flush()
            q.put(("error", {"detail": str(exc)}))
        finally:
            q.put((None, None))

    t = threading.Thread(target=worker, daemon=True)
    t.start()

    def stream():
        try:
            while True:
                event, data = q.get()
                if event is None:
                    break
                yield _sse(event, data)
            # report fresh session totals at the end
            yield _sse("session", dash_api.SESSION.totals())
        finally:
            if is_council and _COUNCIL_LOCK.locked():
                _COUNCIL_LOCK.release()

    return StreamingResponse(stream(), media_type="text/event-stream")


# ─────────────────────────────────────────────
#  STATIC FRONTEND (production build)
# ─────────────────────────────────────────────
if os.path.isdir(DIST_DIR):
    app.mount("/", StaticFiles(directory=DIST_DIR, html=True), name="static")
