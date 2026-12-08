# Build log

Running log of problems and fixes. This becomes the "lessons" section of the final README.

## Environment (checked)

- Python 3.12.3, pip 24.0 (via `python -m pip`), uv 0.13.13
- Git 2.54, GitHub CLI 2.83 logged in as `Byte-Blender`
- WSL2 + Ubuntu 22.04 (needed by Docker Desktop)
- Docker Desktop 4.102.0 installed via winget; engine 29.10.1
- 16 GB RAM, Intel i5-1335U, Intel Iris Xe (no discrete GPU) → local 7B models are CPU-only and slow

## Phase 2 - Coder agent ✅

- Hand-built cycle in `factory/agents/coder.py`: `model_call` -> conditional edge -> `tool_exec`
  -> back to `model_call`. Exits when the model stops requesting tools or a limit is hit.
- Own turn counter in state (cap 25), wall-clock cap (600s) and token budget are the real limits;
  LangGraph's `recursion_limit` is only a backstop.
- Tool-call validation: every call is checked against a pydantic schema; unknown tools and bad
  arguments get one error message and exactly one correction chance (per call id).
- Pass check: on issue #2 the coder found `low_stock`, fixed `<=` to `<`, added a boundary test,
  and finished with **11 passed** in the sandbox (10 turns).

## Phase 4/5 - Full graph, real PR ✅

- `ssf run 2` produced **PR #9** on the demo repo: branch pushed, PR opened, reviewer posted a
  structured `approve` comment. GitHub Actions CI passed on the PR in 19s.
- The approval interrupt fired and the run resumed from the checkpoint (auto-approved).
- Reviewer accuracy on a good vs bad diff: **2/2** - approved the correct fix, rejected the
  wrong fix that deleted a test (with the right reasons).

## Gemini quirks (openai-compatible endpoint)
- Model names: `gemini-2.5-flash` returns 404 on this endpoint; `gemini-3.5-flash` and
  `gemini-flash-lite-latest` work. Free-tier quotas are **per model**, so a 429 on one model
  does not mean another is exhausted.
- Gemini 3 models attach a `thought_signature` to function calls and require it echoed back.
  `langchain-openai` 1.8.x drops it. Fix (`factory/llm.py`): keep the signature in
  `AIMessage.additional_kwargs["tool_call_extra_content"]` and re-attach `extra_content` on send.
  Putting it inside `tool_calls` fails, because langchain-core validates those strictly.
- The endpoint rejects a trailing assistant message (prefill) when tools are bound. Send the
  issue as a `HumanMessage`.
- Free-tier rate limits are real: a coder run hit 429 mid-cycle. `invoke_with_retry` (tenacity,
  exponential backoff 5-90s, cap 6) handles it; a run that still fails should be resumed from
  its checkpoint.

## Phase 1 - Sandbox and tools ✅

**Delivered**
- `factory/sandbox.py`: start / exec / stop, network disabled, `--memory 512m`, 1 CPU,
  `pids_limit`, `cap_drop=ALL`, `no-new-privileges`, non-root `appuser` (uid 1000).
- `factory/tools.py`: list/read/write/run, with `resolve_in_workspace` rejecting absolute paths,
  `..` traversal, and symlinks that resolve outside the root.
- `sandbox/Dockerfile`: `python:3.11-slim`, git + pytest preinstalled, non-root.
- 20 factory unit tests (path safety, guardrails, GitHub client) — all pass on host.

**Pass check (run against the demo repo)**
- `pytest -q` inside the container → **10 passed**.
- `whoami` → `appuser`, `id` → uid 1000.
- Network socket connect → fails (network disabled).
- `../escape.txt`, `../../Windows/...`, `/etc/passwd` → all rejected.
- Tool writes to the bind-mounted workspace succeed as non-root on Docker Desktop (Windows).

**Problems and fixes**
1. `pip` not on PATH — use `python -m pip` (or the venv).
2. Shell's background job didn't see Docker on PATH after install — refresh PATH from the
   Machine/User environment variables, then `docker info` works.
3. `pytest -q` inside the container failed with `ModuleNotFoundError: inventory` — the `pytest`
   console script does not add the repo root to `sys.path` (unlike `python -m pytest`). Added a
   root `conftest.py` to the demo repo so both the sandbox and GitHub Actions import correctly.
4. A smoke-test artifact (`sandbox_write_test.txt`) was swept into the demo repo by `git add -A`;
   removed and pushed the deletion. Lesson: always commit with an explicit path list, or ignore
   run artifacts.
