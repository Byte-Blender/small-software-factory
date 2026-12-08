# Small Software Factory

A free, end-to-end agent system that turns a **GitHub issue into a tested, reviewed pull request**.
Orchestrated with **LangGraph**; the coder works inside a **locked-down Docker sandbox**; a human
approves before the PR opens; a second **reviewer agent** posts a structured review; **GitHub Actions**
runs the tests — and **a human always merges**.

> Zero cost. No paid APIs. The model is swappable (Gemini free tier or local Ollama) via `.env`.

## Status

| Phase | Deliverable | State |
|---|---|---|
| 1 | Sandbox + 4 tools (path-safe) | ✅ **done** — tests run in-container, escapes rejected |
| 2 | Coder subgraph (model↔tool cycle) | ⏳ next |
| 3 | GitHub client (branch/push/PR) | 🟡 client written |
| 4 | Full graph + human approval | ⬜ |
| 5 | Reviewer + retry edge | ⬜ |
| 6 | Guardrails, checkpointing, tracing | 🟡 guardrails + tracing done |
| 7 | CI, evaluation, docs, demo | 🟡 demo repo + CI seeded |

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
