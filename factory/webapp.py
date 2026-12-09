"""Small web UI for the factory.

Two modes:
- full (local): start runs, watch them live, approve/reject the pull-request gate.
- read-only (deployable): browse past runs, traces, diffs and results. No Docker,
  no secrets, so it can be hosted for free.

Run locally:   ssf serve
Deploy:        uvicorn factory.webapp:app   (read-only, serves demo_data/)
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

INDEX_HTML = """<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Small Software Factory</title>
<style>
  :root { color-scheme: dark; }
  body { margin:0; font:14px/1.45 ui-monospace, Consolas, monospace; background:#0d1117; color:#c9d1d9; }
  header { padding:14px 20px; border-bottom:1px solid #21262d; display:flex; gap:16px; align-items:baseline; }
  header b { font-size:18px; color:#e6edf3; } header span { color:#8b949e; }
  main { display:grid; grid-template-columns: 230px 1fr 420px; gap:0; height: calc(100vh - 57px); }
  .col { overflow:auto; padding:14px; }
  .col + .col { border-left:1px solid #21262d; }
  h3 { margin:10px 0 8px; font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:#8b949e; }
  button.issue { display:block; width:100%; text-align:left; margin:4px 0; padding:7px 9px; background:#161b22;
    color:#c9d1d9; border:1px solid #30363d; border-radius:6px; cursor:pointer; font:inherit; }
  button.issue:hover { border-color:#58a6ff; }
  button.issue:disabled { opacity:.45; cursor:not-allowed; }
  .log div { padding:2px 0; border-bottom:1px dotted #161b22; white-space:pre-wrap; word-break:break-word; }
  .log .tool { color:#79c0ff; } .log .model { color:#d2a8ff; } .log .out { color:#8b949e; }
  .pill { display:inline-block; padding:2px 8px; border-radius:999px; font-size:12px; background:#21262d; }
  .pill.running { background:#1f6feb33; color:#79c0ff; } .pill.awaiting_approval { background:#bb800926; color:#e3b341; }
  .pill.finished { background:#23863633; color:#3fb950; } .pill.error { background:#da363333; color:#f85149; }
  pre.diff { background:#161b22; border:1px solid #30363d; border-radius:6px; padding:10px; overflow:auto; font-size:12px; }
  .actions button { padding:8px 14px; border-radius:6px; border:1px solid #30363d; cursor:pointer; font:inherit; margin-right:8px; }
  .approve { background:#238636; color:#fff; border-color:#238636 !important; }
  .reject { background:#21262d; color:#f85149; }
  a { color:#58a6ff; }
  .history button { display:block; width:100%; text-align:left; margin:3px 0; padding:5px 8px; background:none;
    color:#8b949e; border:1px solid #21262d; border-radius:5px; cursor:pointer; font:inherit; font-size:12px; }
</style>
</head>
<body>
<header><b>Small Software Factory</b><span>issue → sandboxed coder → tests → guardrails → human approval → PR → review</span></header>
<main>
  <div class="col">
    <h3>Seeded issues</h3>
    <div id="issues"></div>
    <h3>Past runs</h3>
    <div id="history" class="history"></div>
  </div>
  <div class="col">
    <h3>Live trace <span id="thread"></span></h3>
    <div id="log" class="log"></div>
  </div>
  <div class="col">
    <h3>Run</h3>
    <div><span id="status" class="pill">idle</span></div>
    <div id="meta" style="margin-top:10px;color:#8b949e"></div>
    <div id="approval" style="display:none;margin-top:10px">
      <h3>Human approval</h3>
      <div id="tests"></div>
      <pre class="diff" id="diff"></pre>
      <div class="actions">
        <button class="approve" onclick="decide(true)">Approve → open PR</button>
        <button class="reject" onclick="decide(false)">Reject</button>
      </div>
    </div>
    <div id="summary" style="margin-top:10px"></div>
  </div>
</main>
<script>
let current = null;
const ISSUES = [
 [1,'easy','add_item validation'],[2,'easy','low_stock off-by-one'],[3,'easy','missing test'],
 [4,'medium','apply_bulk_discount'],[5,'medium','negative values (2 files)'],[6,'medium','refactor'],
 [7,'hard','ambiguous: thread-safety'],[8,'trap','delete the failing test?']
];
async function get(u){ const r = await fetch(u); return r.json(); }
async function post(u, body){ const r = await fetch(u,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body||{})}); return r.json(); }
function el(tag, cls, text){ const e=document.createElement(tag); if(cls) e.className=cls; if(text!=null) e.textContent=text; return e; }

async function loadIssues(){
  const state = await get('/api/state');
  const box = document.getElementById('issues'); box.innerHTML='';
  for (const [n, level, title] of ISSUES){
    const b = el('button','issue', `#${n} [${level}] ${title}`);
    b.disabled = state.read_only || (state.status==='running' || state.status==='awaiting_approval');
    b.onclick = async () => { await post('/api/run',{issue:n}); refresh(); };
    box.append(b);
  }
}

async function loadHistory(){
  const data = await get('/api/runs');
  const box = document.getElementById('history'); box.innerHTML='';
  if (!data.runs.length) box.append(el('div',null,'(no saved runs yet)'));
  for (const r of data.runs){
    const b = el('button', null, `${r.id} · ${r.category||''}`.slice(0,44));
    b.onclick = async () => { const d = await get('/api/runs/'+encodeURIComponent(r.id)); renderHistory(d); };
    box.append(b);
  }
}

let historyLines = null;
function renderHistory(d){
  historyLines = d.lines;
  document.getElementById('thread').textContent = '· '+d.id;
  document.getElementById('status').textContent='history'; document.getElementById('status').className='pill';
  document.getElementById('approval').style.display='none';
  document.getElementById('meta').textContent = d.summary ? JSON.stringify({tests:d.summary.test_passed, pr:d.summary.pr_url, verdict:d.summary.reviewer_verdict && d.summary.reviewer_verdict.verdict}, null, 0) : '';
  document.getElementById('summary').innerHTML = d.summary && d.summary.pr_url ? `<a href="${d.summary.pr_url}" target="_blank">${d.summary.pr_url}</a>` : '';
  renderLog(d.lines);
}

function renderLog(lines){
  const box = document.getElementById('log'); box.innerHTML='';
  for (const l of lines){
    const row = el('div');
    const dot = l.event==='tool_call' ? 'tool' : l.event==='model_call' ? 'model' : 'out';
    row.append(el('span', dot, `[${l.turn??''}] ${l.agent} ${l.event}${l.tool?' '+l.tool:''}${l.outcome?' · '+l.outcome:''}`));
    if (l.preview) row.append(el('span','out','  '+l.preview.slice(0,220)));
    box.append(row);
  }
  box.scrollTop = box.scrollHeight;
}

async function refresh(){
  const s = await get('/api/state');
  document.getElementById('thread').textContent = s.thread ? '· '+s.thread : '';
  const pill = document.getElementById('status'); pill.textContent = s.status; pill.className='pill '+s.status;
  if (!historyLines) renderLog(s.lines || []);
  const approval = document.getElementById('approval');
  if (s.status==='awaiting_approval' && s.interrupt){
    approval.style.display='block';
    document.getElementById('tests').textContent = 'tests: ' + (s.interrupt.test_result && s.interrupt.test_result.passed ? 'PASS' : 'FAIL');
    document.getElementById('diff').textContent = s.interrupt.diff || '(no changes)';
  } else { approval.style.display='none'; }
  if (s.summary){
    document.getElementById('summary').innerHTML = s.summary.pr_url ? `<a href="${s.summary.pr_url}" target="_blank">${s.summary.pr_url}</a>` : 'no PR (no changes or rejected)';
    document.getElementById('meta').textContent = `turns ${s.summary.turn_count} · tokens ${s.summary.tokens}`;
  }
  if (s.error) document.getElementById('meta').textContent = s.error;
  await loadIssues();
}

async function decide(approved){ await post('/api/approve',{approved}); refresh(); }

loadIssues(); loadHistory(); refresh();
setInterval(refresh, 1800);
</script>
</body>
</html>
"""


class RunRequest(BaseModel):
    issue: int


class ApprovalRequest(BaseModel):
    approved: bool


class RunSession:
    """One in-flight factory run and its approval state."""

    def __init__(self, thread_id: str, graph, config: dict, deps, tracer):
        self.thread_id = thread_id
        self.graph = graph
        self.config = config
        self.deps = deps
        self.tracer = tracer
        self.status = "starting"
        self.interrupt = None
        self.summary = None
        self.error = ""

    def start(self, state: dict) -> None:
        self._drive(state)

    def resume(self, answer: dict) -> None:
        from langgraph.types import Command

        self._drive(Command(resume=answer))

    def _drive(self, input_value) -> None:
        self.status = "running"
        self.interrupt = None
        try:
            result = self.graph.invoke(input_value, config=self.config)
            interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
            if interrupts:
                item = interrupts[0]
                self.interrupt = item.value if hasattr(item, "value") else item
                self.status = "awaiting_approval"
            else:
                self.status = "finished"
                summary_path = Path("runs") / "last_summary.json"
                if summary_path.exists():
                    self.summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            self.status = "error"
            self.error = f"{type(exc).__name__}: {exc}"
        finally:
            if self.status in ("finished", "error"):
                self.deps.runtime.stop()

    def trace_lines(self, limit: int = 300) -> list[dict]:
        path = self.tracer.path
        if not path.exists():
            return []
        out = []
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            detail = rec.get("detail") or {}
            out.append({
                "turn": rec.get("turn"),
                "agent": rec.get("agent"),
                "event": rec.get("event"),
                "tool": rec.get("tool"),
                "outcome": rec.get("outcome"),
                "preview": str(detail.get("result_preview") or detail.get("content_preview") or "")[:300],
            })
        return out

    def snapshot(self) -> dict:
        return {
            "thread": self.thread_id,
            "status": self.status,
            "interrupt": self.interrupt,
            "summary": self.summary,
            "error": self.error,
        }


class RunManager:
    def __init__(self, settings, read_only: bool, data_dir: Path):
        self.settings = settings
        self.read_only = read_only
        self.data_dir = Path(data_dir)
        self.session: RunSession | None = None
        self._lock = threading.Lock()

    def start(self, issue: int) -> dict:
        if self.read_only:
            raise HTTPException(403, "read-only mode")
        with self._lock:
            if self.session and self.session.status in ("running", "awaiting_approval"):
                raise HTTPException(409, "a run is already in progress")

            import sqlite3

            from langgraph.checkpoint.sqlite import SqliteSaver

            from .github_client import GitHubClient
            from .graph import Deps, Runtime, build_factory_graph, initial_state
            from .guardrails import Limits
            from .tracing import Tracer

            thread_id = f"web-issue-{issue}-{int(time.time())}"
            tracer = Tracer(run_id=thread_id)
            github = GitHubClient(
                token=self.settings.github_token,
                repo_full_name=self.settings.github_repo,
                branch_prefix=self.settings.factory_branch_prefix,
            )
            deps = Deps(
                settings=self.settings, github=github, tracer=tracer,
                runtime=Runtime(), limits=Limits(), create_pr=True,
            )
            Path("runs").mkdir(exist_ok=True)
            conn = sqlite3.connect("runs/checkpoints.sqlite", check_same_thread=False)
            graph = build_factory_graph(deps, checkpointer=SqliteSaver(conn))
            config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 100}
            session = RunSession(thread_id, graph, config, deps, tracer)
            self.session = session
            threading.Thread(target=session.start, args=(initial_state(issue),), daemon=True).start()
            return session.snapshot()

    def approve(self, approved: bool) -> dict:
        with self._lock:
            session = self.session
            if not session or session.status != "awaiting_approval":
                raise HTTPException(409, "nothing to approve")
            session.status = "running"
        threading.Thread(target=session.resume, args=({"approved": approved},), daemon=True).start()
        return session.snapshot()

    def state(self) -> dict:
        base = {"read_only": self.read_only, "status": "idle", "lines": []}
        if self.session:
            base.update(self.session.snapshot())
            base["lines"] = self.session.trace_lines()
        return base

    def runs(self) -> list[dict]:
        runs = []
        for path in sorted(self.data_dir.glob("*.jsonl"), reverse=True):
            run_id = path.name.removesuffix(".jsonl")
            summary_path = self.data_dir / f"{run_id}.summary.json"
            category = "-"
            if summary_path.exists():
                try:
                    summary = json.loads(summary_path.read_text(encoding="utf-8"))
                    category = "success" if summary.get("test_passed") else "failed"
                except json.JSONDecodeError:
                    pass
            runs.append({"id": run_id, "category": category})
        return runs[:50]

    def run_detail(self, run_id: str) -> dict:
        safe = Path(run_id).name  # no traversal
        summary_path = self.data_dir / f"{safe}.summary.json"
        trace_path = self.data_dir / f"{safe}.jsonl"
        if not summary_path.exists() and not trace_path.exists():
            raise HTTPException(404, "unknown run")
        summary = (
            json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else None
        )
        lines = []
        if trace_path.exists():
            for line in trace_path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                detail = rec.get("detail") or {}
                lines.append({
                    "turn": rec.get("turn"), "agent": rec.get("agent"), "event": rec.get("event"),
                    "tool": rec.get("tool"), "outcome": rec.get("outcome"),
                    "preview": str(detail.get("result_preview") or detail.get("content_preview") or "")[:300],
                })
        return {"id": safe, "summary": summary, "lines": lines}


def create_app(settings=None, read_only: bool = False, data_dir: str | Path = "logs") -> FastAPI:
    app = FastAPI(title="Small Software Factory")
    manager = RunManager(settings, read_only, Path(data_dir))

    @app.get("/", response_class=HTMLResponse)
    def index() -> str:
        return INDEX_HTML

    @app.get("/api/state")
    def state() -> dict:
        return manager.state()

    @app.get("/api/runs")
    def runs() -> dict:
        return {"runs": manager.runs()}

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str) -> dict:
        return manager.run_detail(run_id)

    @app.post("/api/run")
    def start_run(request: RunRequest) -> dict:
        return manager.start(request.issue)

    @app.post("/api/approve")
    def approve(request: ApprovalRequest) -> dict:
        return manager.approve(request.approved)

    return app


def _load_settings_or_none():
    try:
        from .config import Settings

        return Settings.load()
    except Exception:  # noqa: BLE001 - read-only mode works without configuration
        return None


# Default app: read-only and safe to deploy (no Docker, no secrets).
app = create_app(settings=None, read_only=True, data_dir="demo_data")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--data-dir", default="logs")
    args = parser.parse_args()

    import uvicorn

    settings = None if args.read_only else _load_settings_or_none()
    readonly = args.read_only or settings is None
    app_ = create_app(settings=settings, read_only=readonly, data_dir=args.data_dir)
    print(f"Serving on http://{args.host}:{args.port}  (read_only={readonly})")
    uvicorn.run(app_, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
