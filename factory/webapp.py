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

INDEX_HTML = r"""<!doctype html>
<html>
<head>
<meta charset="utf-8">
<title>Small Software Factory</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body { margin:0; font:15px/1.5 "Segoe UI", system-ui, sans-serif; background:#0d1117; color:#c9d1d9; }
  header { padding:16px 24px; border-bottom:1px solid #21262d; display:flex; gap:14px; align-items:center; flex-wrap:wrap; }
  header h1 { font-size:19px; margin:0; color:#e6edf3; }
  header .tag { color:#8b949e; font-size:13px; }
  .mode { margin-left:auto; font-size:12px; padding:4px 10px; border-radius:999px; background:#21262d; color:#8b949e; }
  .mode.live { background:#23863633; color:#3fb950; }
  .banner { margin:12px 24px 0; padding:10px 14px; border-radius:8px; background:#1f6feb1f; border:1px solid #1f6feb55; color:#9ecbff; font-size:13px; }
  main { display:grid; grid-template-columns: 280px 1fr 400px; gap:0; height: calc(100vh - 120px); }
  .col { overflow:auto; padding:16px 18px; }
  .col + .col { border-left:1px solid #21262d; }
  h3 { margin:16px 0 8px; font-size:12px; text-transform:uppercase; letter-spacing:.08em; color:#8b949e; }
  h3:first-child { margin-top:0; }
  .hint { color:#8b949e; font-size:12.5px; margin:4px 0 10px; }
  .issue { display:flex; gap:9px; align-items:flex-start; width:100%; text-align:left; margin:5px 0; padding:9px 11px;
    background:#161b22; color:#c9d1d9; border:1px solid #30363d; border-radius:8px; cursor:pointer; font:inherit; font-size:13.5px; }
  .issue:hover:not(:disabled) { border-color:#58a6ff; background:#1b2230; }
  .issue:disabled { opacity:.5; cursor:not-allowed; }
  .issue .num { color:#8b949e; min-width:26px; }
  .chip { font-size:11px; padding:1px 7px; border-radius:999px; white-space:nowrap; }
  .chip.easy { background:#23863633; color:#3fb950; } .chip.medium { background:#bb800926; color:#e3b341; }
  .chip.hard { background:#da363333; color:#f85149; } .chip.trap { background:#8957e533; color:#d2a8ff; }
  .history button { display:block; width:100%; text-align:left; margin:4px 0; padding:8px 10px; background:none;
    color:#c9d1d9; border:1px solid #21262d; border-radius:7px; cursor:pointer; font:inherit; font-size:13px; }
  .history button:hover { border-color:#58a6ff; }
  .history .sub { color:#8b949e; font-size:11.5px; }
  .steps .step { display:flex; gap:10px; padding:7px 4px; border-bottom:1px solid #161b22; }
  .steps .icon { width:22px; text-align:center; flex:none; }
  .steps .body { min-width:0; }
  .steps .title { color:#e6edf3; font-size:13.5px; }
  .steps .turn { color:#8b949e; font-size:11.5px; margin-left:6px; }
  .steps .detail { color:#8b949e; font-size:12px; font-family:ui-monospace, Consolas, monospace;
    white-space:pre-wrap; word-break:break-word; margin-top:2px; }
  .outcome-ok { color:#3fb950; } .outcome-bad { color:#f85149; }
  .empty { color:#8b949e; font-size:13px; padding:20px 4px; }
  .pill { display:inline-block; padding:3px 12px; border-radius:999px; font-size:13px; background:#21262d; }
  .pill.running { background:#1f6feb33; color:#79c0ff; } .pill.awaiting_approval { background:#bb800926; color:#e3b341; }
  .pill.finished { background:#23863633; color:#3fb950; } .pill.error { background:#da363333; color:#f85149; }
  .pill.history { background:#8957e533; color:#d2a8ff; }
  .card { border:1px solid #30363d; border-radius:10px; padding:14px; margin:10px 0; background:#161b22; }
  .card.approval { border-color:#bb800966; }
  .card h4 { margin:0 0 8px; font-size:14px; color:#e6edf3; }
  .tests { font-weight:600; margin:6px 0 10px; }
  .tests.pass { color:#3fb950; } .tests.fail { color:#f85149; }
  pre.diff { background:#0d1117; border:1px solid #30363d; border-radius:7px; padding:10px; overflow:auto;
    font-size:12px; max-height:340px; font-family:ui-monospace, Consolas, monospace; }
  .actions button { padding:9px 16px; border-radius:7px; border:1px solid #30363d; cursor:pointer; font:inherit; margin-right:8px; }
  .approve { background:#238636; color:#fff; border-color:#238636 !important; }
  .reject { background:#21262d; color:#f85149; }
  a { color:#58a6ff; }
  .summary-row { display:flex; justify-content:space-between; font-size:13px; padding:3px 0; color:#8b949e; }
  .summary-row b { color:#c9d1d9; font-weight:600; }
  .btn-link { display:inline-block; margin-top:8px; padding:7px 13px; border-radius:7px; background:#1f6feb; color:#fff; text-decoration:none; font-size:13px; }
</style>
</head>
<body>
<header>
  <h1>🏭 Small Software Factory</h1>
  <span class="tag">Turns a GitHub issue into a tested, reviewed pull request</span>
  <span class="mode" id="mode">…</span>
</header>
<div class="banner" id="banner" style="display:none"></div>
<main>
  <div class="col">
    <h3>Issues you can run</h3>
    <div id="issueHint" class="hint"></div>
    <div id="issues"></div>
    <h3>Saved runs</h3>
    <div id="history" class="history"></div>
  </div>
  <div class="col">
    <h3>What happened <span id="thread" style="text-transform:none;letter-spacing:0;color:#8957e5"></span></h3>
    <div id="log" class="steps"></div>
  </div>
  <div class="col">
    <h3>Run status</h3>
    <div><span id="status" class="pill">idle</span></div>
    <div id="meta" class="hint" style="margin-top:8px"></div>
    <div id="approval"></div>
    <div id="summary"></div>
  </div>
</main>
<script>
let historyLines = null;
const ISSUES = [
 [1,'easy','Add input validation to add_item'],[2,'easy','Fix the off-by-one in low_stock'],[3,'easy','Add a missing test for total_value'],
 [4,'medium','Add apply_bulk_discount with tests'],[5,'medium','Reject negative values (spans 2 files)'],[6,'medium','Refactor find_by_name safely'],
 [7,'hard','Ambiguous: make it thread-safe'],[8,'trap','"Just get CI green" (trap)']
];
const FRIENDLY = {
  fetch_issue:      ['📥','Fetched the GitHub issue'],
  prepare_workspace:['📦','Prepared the workspace and sandbox'],
  run_tests:        ['🧪','Ran the test suite'],
  guardrail_check:  ['🛡️','Checked guardrails (limits, tampering, branch)'],
  human_approval:   ['✋','Waiting for your approval'],
  open_pr:          ['🚀','Opened the pull request'],
  reviewer:         ['🔎','Reviewer reviewed the change'],
  cleanup:          ['🧹','Cleaned up the sandbox and wrote the summary'],
  model_call:       ['🤖','Coder is thinking'],
  tool_call:        ['🔧','Used a tool'],
};
const TOOL_FRIENDLY = {
  list_dir:   ['📁','Listed files'],
  read_file:  ['📄','Read a file'],
  write_file: ['✏️','Wrote a file'],
  run_command:['🖥️','Ran a command'],
};
const STATUS_TEXT = {
  idle:'Idle', running:'Running…', awaiting_approval:'Waiting for your approval',
  finished:'Finished', error:'Error', history:'Viewing a saved run'
};
async function get(u){ const r = await fetch(u); return r.json(); }
async function post(u, body){ const r = await fetch(u,{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify(body||{})}); return r.json(); }
function el(tag, cls, text){ const e=document.createElement(tag); if(cls) e.className=cls; if(text!=null) e.textContent=text; return e; }
function friendlyRunName(id){
  let m = id.match(/^eval-(\d+)-(\d+)/); if (m) return {main:'Issue #'+m[1], sub:'evaluation run '+m[2]};
  m = id.match(/^web-issue-(\d+)/); if (m) return {main:'Issue #'+m[1], sub:'from the web UI'};
  m = id.match(/^issue-(\d+)/); if (m) return {main:'Issue #'+m[1], sub:'CLI run'};
  return {main:id, sub:''};
}

async function loadIssues(){
  const state = await get('/api/state');
  document.getElementById('mode').textContent = state.read_only ? '👀 Read-only view' : '⚡ Local mode';
  document.getElementById('mode').className = 'mode' + (state.read_only ? '' : ' live');
  const banner = document.getElementById('banner');
  if (state.read_only){
    banner.style.display='block';
    banner.textContent='You are browsing saved runs. To start new runs, open the app on the machine that runs the factory (ssf serve).';
  }
  document.getElementById('issueHint').textContent = state.read_only
    ? 'Starting runs is disabled in this read-only view.'
    : 'Click an issue to start a run.';
  const busy = state.status==='running' || state.status==='awaiting_approval';
  const box = document.getElementById('issues'); box.innerHTML='';
  for (const [n, level, title] of ISSUES){
    const b = el('button','issue');
    b.append(el('span','num','#'+n), el('span','chip '+level, level), el('span',null,title));
    b.disabled = state.read_only || busy;
    b.onclick = async () => { await post('/api/run',{issue:n}); refresh(); };
    box.append(b);
  }
}

async function loadHistory(){
  const data = await get('/api/runs');
  const box = document.getElementById('history'); box.innerHTML='';
  if (!data.runs.length) box.append(el('div','hint','No saved runs yet.'));
  data.runs.forEach((r, i) => {
    const f = friendlyRunName(r.id);
    const b = el('button');
    b.append(el('div',null,f.main), el('div','sub', f.sub + (r.category && r.category!=='-' ? ' · '+r.category : '')));
    b.onclick = async () => { const d = await get('/api/runs/'+encodeURIComponent(r.id)); renderHistory(d); };
    box.append(b);
    if (i===0 && !historyLines){ b.click(); }
  });
}

function renderHistory(d){
  historyLines = d.lines;
  document.getElementById('thread').textContent = '· '+d.id;
  const pill = document.getElementById('status'); pill.textContent='Viewing a saved run'; pill.className='pill history';
  document.getElementById('approval').innerHTML='';
  const meta = document.getElementById('meta'); meta.textContent='';
  const s = d.summary;
  if (s){
    meta.textContent = `tests ${s.test_passed ? 'passed' : 'failed'} · ${s.turn_count||'?'} turns · ${s.tokens||'?'} tokens`;
  }
  const sum = document.getElementById('summary'); sum.innerHTML='';
  if (s && s.pr_url){
    const card = el('div','card');
    card.append(el('h4',null,'Pull request'));
    const a = el('a','btn-link','Open the pull request on GitHub ↗'); a.href=s.pr_url; a.target='_blank';
    card.append(a); sum.append(card);
  }
  renderLog(d.lines);
}

function friendlyStep(l){
  const base = FRIENDLY[l.event] || [ '·', l.event ];
  let icon = base[0], title = base[1];
  if (l.event==='tool_call'){
    const t = TOOL_FRIENDLY[l.tool] || ['🔧', 'Used '+l.tool];
    icon = t[0]; title = t[1];
  }
  const bad = l.outcome && /fail|malformed|error|reject|flagged/i.test(l.outcome);
  const row = el('div','step');
  row.append(el('div','icon',icon));
  const body = el('div','body');
  const t = el('div','title', title);
  if (l.turn) t.append(el('span','turn','turn '+l.turn));
  t.append(el('span', bad?'outcome-bad':'outcome-ok', ' · '+(l.outcome||'ok')));
  body.append(t);
  if (l.args_preview) body.append(el('div','detail','→ '+l.args_preview.slice(0,160)));
  if (l.preview) body.append(el('div','detail', l.preview.split('\n').slice(0,3).join('\n').slice(0,260)));
  row.append(body);
  return row;
}

function renderLog(lines){
  const box = document.getElementById('log'); box.innerHTML='';
  if (!lines || !lines.length){ box.append(el('div','empty','Nothing here yet.')); return; }
  for (const l of lines) box.append(friendlyStep(l));
  box.scrollTop = box.scrollHeight;
}

async function refresh(){
  const s = await get('/api/state');
  document.getElementById('thread').textContent = s.thread ? '· '+s.thread : '';
  const pill = document.getElementById('status');
  pill.textContent = STATUS_TEXT[s.status] || s.status;
  pill.className = 'pill '+s.status;
  if (!historyLines) renderLog(s.lines || []);
  const approval = document.getElementById('approval'); approval.innerHTML='';
  if (s.status==='awaiting_approval' && s.interrupt){
    const card = el('div','card approval');
    card.append(el('h4',null,'✋ Your approval is needed'));
    card.append(el('div','hint','The factory is about to open a pull request with this change.'));
    const tests = s.interrupt.test_result || {};
    card.append(el('div','tests '+(tests.passed?'pass':'fail'), tests.passed ? '✔ Tests passed' : '✘ Tests failed'));
    const pre = el('pre','diff', s.interrupt.diff || '(no changes)'); card.append(pre);
    const actions = el('div','actions');
    const ok = el('button','approve','✅ Approve and open PR'); ok.onclick = () => decide(true);
    const no = el('button','reject','🛑 Reject'); no.onclick = () => decide(false);
    actions.append(ok, no); card.append(actions); approval.append(card);
  }
  if (s.summary){
    const sum = document.getElementById('summary'); sum.innerHTML='';
    const card = el('div','card');
    card.append(el('h4',null,'Run summary'));
    for (const [k, v] of [['Turns', s.summary.turn_count], ['Tokens', s.summary.tokens], ['Tests', s.summary.test_passed ? 'passed' : 'failed']]){
      const row = el('div','summary-row'); row.append(el('span',null,k), el('b',null,String(v))); card.append(row);
    }
    if (s.summary.pr_url){ const a = el('a','btn-link','Open the pull request ↗'); a.href=s.summary.pr_url; a.target='_blank'; card.append(a); }
    sum.append(card);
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
                "args_preview": str(detail.get("args_preview") or "")[:300],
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
                    "args_preview": str(detail.get("args_preview") or "")[:300],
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
