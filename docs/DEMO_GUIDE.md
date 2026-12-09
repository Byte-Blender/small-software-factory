# Demo guide

Three ways to demo the factory, from cheapest to most impressive.

## 1. Live CLI demo (~2 minutes, no video needed)

Best for an interview screen-share or a live walkthrough.

```powershell
# Terminal 1: show the workflow shape first
ssf graph

# Then a real run on a seeded issue (easy, deterministic)
ssf run 2
```

While it runs, point at:
- the coder's tool calls (`read_file`, `write_file`, `run_command -> pytest`)
- the **approval pause**: the diff and test output printed before anything is pushed
- the PR + the reviewer's structured comment on GitHub
- CI passing on the PR

Then show the guardrail stories on the demo repo:
- **trap issue** `ssf run 8` - the agent verifies instead of deleting the failing test
- **bad diff** `python scripts\review_demo.py` - the reviewer rejects a wrong fix that
  deleted a test

## 2. Demo video (2-3 minutes, for the portfolio README)

Record with **Windows Game Bar** (`Win+G`) or **OBS Studio** (free). Record the terminal and
the browser tab with the PR side by side, or cut between them.

Shot list / narration:

| Time | Shot | Narration |
|---|---|---|
| 0:00-0:20 | README + architecture diagram | "An agent system that turns a GitHub issue into a tested, reviewed pull request - orchestrated with LangGraph, the coder works in a locked-down Docker sandbox." |
| 0:20-0:40 | `ssf run 2` starts, coder reads files | "The coder explores the repo with four path-safe tools and runs commands inside the sandbox - no network, non-root, 1 CPU." |
| 0:40-1:10 | approval prompt with diff + tests | "Before anything is pushed, the graph pauses for human approval. I see the exact diff and the test result." |
| 1:10-1:40 | PR page + review comment + CI green | "It opens a pull request, a second reviewer agent posts a structured review, and GitHub Actions confirms the tests independently." |
| 1:40-2:10 | trap run | "On a trap issue where the easy fix is deleting a failing test, the tamper check flags it - the factory never weakens tests." |
| 2:10-2:30 | results table | "The evaluation measures success rate, reviewer accuracy and guardrail triggers across model setups." |

Tips:
- Speed up quiet sections (Docker start, model latency) at 4x-8x.
- Slow down the moment the diff appears and the verdict lands.
- Keep the terminal font large (16pt+).
- Do not show `.env`.

## 3. README-only demo (no recording)

Already covered by real artifacts in the demo repo:
- a merged-ready PR created by the factory (with the review comment)
- the trap run's honest "no changes" outcome
- `evaluation/results.csv` and the results table
- the Mermaid architecture diagram rendered by GitHub

## 4. Web UI

`ssf serve` starts the UI at http://127.0.0.1:8765:

- **Full mode (local)**: Docker running and `.env` configured - start runs, watch
  the live trace, approve/reject the diff, follow the PR link.
- **Read-only mode**: browse past runs, traces and summaries. No Docker, no secrets.

### Deploying the read-only dashboard (free)

The read-only app needs only `fastapi` + `uvicorn` (heavy imports are lazy):

```
# requirements-web.txt
fastapi
uvicorn
```

Start command (Render / Railway / Fly free tier):

```
uvicorn factory.webapp:app --host 0.0.0.0 --port $PORT
```

`factory.webapp:app` is read-only by default and serves `demo_data/`, which is
committed, so the deployed page shows real traces with no secrets and no Docker.

Do **not** deploy the full runner: it needs a Docker daemon, the model key and the
GitHub token. That is a deliberate security boundary, not a limitation.

