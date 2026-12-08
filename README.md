# Small Software Factory

A free, end-to-end agent system that turns a **GitHub issue into a tested, reviewed pull request**.
Orchestrated with **LangGraph**; the coder works inside a **locked-down Docker sandbox**; a human
approves before the PR opens; a second **reviewer agent** posts a structured review; **GitHub Actions**
runs the tests — and **a human always merges**.

> Zero cost. No paid APIs. The model is swappable (Gemini free tier or local Ollama) via `.env`.

## Architecture

```mermaid
graph TD;
	__start__([start]):::first
	fetch_issue(fetch_issue)
	prepare_workspace(prepare_workspace)
	coder(coder)
	run_tests(run_tests)
	guardrail_check(guardrail_check)
	human_approval(human_approval)
	open_pull_request(open_pull_request)
	reviewer(reviewer)
	cleanup_report(cleanup_report)
	__end__([end]):::last
	__start__ --> fetch_issue;
	fetch_issue --> prepare_workspace;
	prepare_workspace --> coder;
	coder --> run_tests;
	run_tests --> guardrail_check;
	guardrail_check -. cleanup .-> cleanup_report;
	guardrail_check -. approval .-> human_approval;
	human_approval -. cleanup .-> cleanup_report;
	human_approval -. pr .-> open_pull_request;
	open_pull_request -. cleanup .-> cleanup_report;
	open_pull_request -. reviewer .-> reviewer;
	reviewer -. cleanup .-> cleanup_report;
	reviewer -. retry once .-> coder;
	cleanup_report --> __end__;
	classDef default fill:#f9f9f9,stroke:#333;
	classDef first fill:#e6f4ea,stroke:#333;
	classDef last fill:#fde7e9,stroke:#333;
```

The coder itself is a nested hand-built cycle: `model_call -> tool_exec -> model_call`, exiting when the model stops requesting tools or a limit is hit.

## Status

| Phase | Deliverable | State |
|---|---|---|
| 1 | Sandbox + 4 tools (path-safe) | ✅ tests run in-container, escapes rejected |
| 2 | Coder subgraph (model↔tool cycle) | ✅ fixed issue #2 live (11 tests passing in sandbox) |
| 3 | GitHub client (branch/push/PR) | ✅ |
| 4 | Full graph + human approval | ✅ checkpoint/interrupt/resume tested |
| 5 | Reviewer + retry edge | ✅ unit + routing tested |
| 6 | Guardrails, checkpointing, tracing | ✅ |
| 7 | CI, evaluation, docs, demo | 🟡 CI + eval harness done; demo video pending |

## Quickstart

```powershell
# 1. environment
uv venv .venv --python 3.12
uv pip install --python .venv\Scripts\python.exe -e .
Copy-Item .env.example .env      # then fill LLM_API_KEY (+ optional GITHUB_TOKEN)

# 2. build the sandbox image (once)
docker build -t ssf-sandbox:latest sandbox

# 3. phase-1 smoke check against the demo repo
python scripts\smoke_sandbox.py ..\ssf-demo-inventory

# 4. factory tests
python -m pytest -q
```

## Using the factory

```powershell
# one issue -> (approval) -> pull request + review comment
ssf run 2

# skip the approval prompt (still no auto-merge)
ssf run 2 --auto-approve

# resume an interrupted run from its SQLite checkpoint (sandbox is recreated)
ssf resume issue-2-1765200000

# print the workflow as Mermaid
ssf graph
```

## Evaluation

```powershell
python evaluation\run_eval.py --repeats 3                 # all 8 issues, 3 runs each
python evaluation\run_eval.py --issues 1,2 --repeats 1    # quick subset
```

Writes `evaluation/results.csv` with success rate, turns, tokens, time and guardrail
triggers per run (runs in eval mode: no pull requests are opened).

## Limitations (v1)

- One language (Python), one demo repository.
- Sequential runs only; no parallelism (free-tier rate limits).
- No auto-merge: a human always merges, by design.
- The coder runs to completion inside one graph node, so an interrupt mid-coder
  resumes the whole coder node rather than a single turn.

## Demo repository

[`Byte-Blender/ssf-demo-inventory`](https://github.com/Byte-Blender/ssf-demo-inventory) — a small,
deliberately imperfect inventory service with 8 seeded issues (easy → medium → hard → trap).

## Layout

```
factory/
  config.py         # .env settings (secrets stay on the host)
  sandbox.py        # Docker sandbox lifecycle + exec
  tools.py          # list/read/write/run with path-escape protection
  guardrails.py     # limits + test-tampering check
  tracing.py        # one JSON line per event
  github_client.py  # issues, PRs, review comments (branch-prefix guard)
sandbox/Dockerfile  # non-root, no-network, capped resources
scripts/            # smoke checks
tests/              # factory's own unit tests
```

## Security model

- Agent logic runs **on the host**; only tool calls reach the container.
- The sandbox is **network-disabled**, **non-root**, and capped (1 CPU / 512 MB).
- `LLM_API_KEY` and `GITHUB_TOKEN` are **never mounted** into the container.
- The GitHub client refuses any branch not starting with `factory/`.
- The **tamper check** flags removed test functions, removed assertions, and added skip markers.
- No auto-merge: a human merges every PR.

## Build log

See [`docs/BUILD_LOG.md`](docs/BUILD_LOG.md).
