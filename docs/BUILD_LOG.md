# Build log

Running log of problems and fixes. This becomes the "lessons" section of the final README.

## Environment (checked)

- Python 3.12.3, pip 24.0 (via `python -m pip`), uv 0.13.13
- Git 2.54, GitHub CLI 2.83 logged in as `Byte-Blender`
- WSL2 + Ubuntu 22.04 (needed by Docker Desktop)
- Docker Desktop 4.102.0 installed via winget; engine 29.10.1
- 16 GB RAM, Intel i5-1335U, Intel Iris Xe (no discrete GPU) → local 7B models are CPU-only and slow

## Phase 1 — Sandbox and tools ✅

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
