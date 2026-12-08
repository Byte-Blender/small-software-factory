"""Verify setup: one test call to the model, one to the GitHub API.

Usage: python scripts/verify_setup.py
"""

from __future__ import annotations

import sys

from factory.config import Settings


def main() -> int:
    settings = Settings.load()

    print("== model ==")
    try:
        from langchain_openai import ChatOpenAI

        model = ChatOpenAI(
            model=settings.llm_model,
            base_url=settings.llm_base_url,
            api_key=settings.llm_api_key,
            temperature=0,
        )
        reply = model.invoke("Reply with exactly: READY")
        print(f"model     : {settings.llm_model}")
        print(f"reply     : {reply.content!r}")
        print("model     : OK")
    except Exception as exc:  # noqa: BLE001
        print(f"model     : FAILED -> {type(exc).__name__}: {exc}")
        return 1

    print("\n== github ==")
    try:
        from factory.github_client import GitHubClient

        client = GitHubClient(
            token=settings.github_token,
            repo_full_name=settings.github_repo,
            branch_prefix=settings.factory_branch_prefix,
        )
        print(f"repo      : {settings.github_repo} (default branch {client.default_branch()})")
        issue = client.get_issue(2)
        print(f"issue #2  : {issue.title}")
        print("github    : OK")
    except Exception as exc:  # noqa: BLE001
        print(f"github    : FAILED -> {type(exc).__name__}: {exc}")
        return 1

    print("\nAll setup checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
