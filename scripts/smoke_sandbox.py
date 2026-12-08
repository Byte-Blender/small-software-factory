"""Phase 1 smoke check: run the demo suite inside the sandbox and prove guardrails.

Usage: python scripts/smoke_sandbox.py <path-to-demo-repo>
"""

from __future__ import annotations

import sys

from factory.sandbox import Sandbox
from factory.tools import Workspace


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python scripts/smoke_sandbox.py <demo-repo-path>")
        return 2
    repo = sys.argv[1]

    sandbox = Sandbox(repo).start()
    try:
        print("== identity ==")
        print(sandbox.exec("whoami && id").stdout.strip())

        print("\n== network should be OFF ==")
        net = sandbox.exec(
            "python -c \"import socket; socket.create_connection(('1.1.1.1', 80), 3)\"",
            timeout=15,
        )
        print(f"exit={net.exit_code} (non-zero means network blocked)")
        print((net.stderr or net.stdout).strip()[:200])

        print("\n== pytest inside container ==")
        tests = sandbox.exec("pytest -q", timeout=120)
        print(tests.stdout.strip()[-600:])
        if tests.stderr.strip():
            print("stderr:", tests.stderr.strip()[-300:])

        print("\n== tool writes (ownership check) ==")
        ws = Workspace(repo, sandbox=sandbox)
        print(ws.write_file("sandbox_write_test.txt", "hello from tools").content)

        print("\n== path escapes must be rejected ==")
        for bad in ["../escape.txt", "../../Windows/System32/drivers/etc/hosts", "/etc/passwd"]:
            result = ws.read_file(bad)
            print(f"{bad!r:55} -> ok={result.ok} {result.content[:60]}")

        return 0 if tests.exit_code == 0 else 1
    finally:
        sandbox.stop()
        print("\n== sandbox stopped ==")


if __name__ == "__main__":
    raise SystemExit(main())
