"""Configuration loaded from the local `.env` file.

Secrets live only on the host. This module is never imported inside the
sandbox container, so keys never reach agent-controlled code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    github_token: str
    github_repo: str
    factory_branch_prefix: str = "factory/"

    @classmethod
    def load(cls, env_file: str | None = ".env") -> "Settings":
        if env_file:
            load_dotenv(env_file, override=False)

        def need(name: str) -> str:
            value = os.environ.get(name, "").strip()
            if not value:
                raise RuntimeError(
                    f"Missing required setting: {name}. Copy .env.example to .env and fill it in."
                )
            return value

        return cls(
            llm_base_url=need("LLM_BASE_URL"),
            llm_model=need("LLM_MODEL"),
            llm_api_key=need("LLM_API_KEY"),
            github_token=need("GITHUB_TOKEN"),
            github_repo=need("GITHUB_REPO"),
            factory_branch_prefix=os.environ.get("FACTORY_BRANCH_PREFIX", "factory/").strip()
            or "factory/",
        )

    def require_branch_prefix(self, branch: str) -> None:
        """Guardrail: refuse to push anywhere outside the factory namespace."""
        if not branch.startswith(self.factory_branch_prefix):
            raise ValueError(
                f"Refusing to operate on branch {branch!r}: it must start with "
                f"{self.factory_branch_prefix!r}."
            )
