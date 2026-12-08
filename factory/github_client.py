"""Thin GitHub client: fetch issues, open PRs, post review comments.

Pushing commits is done with the host `git` binary (see ``workspace.py``); this
client never runs inside the sandbox. The token is scoped to a single repository
and the client refuses to touch any branch outside the factory prefix.
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import quote

from github import Auth, Github


@dataclass
class Issue:
    number: int
    title: str
    body: str


def make_branch_name(issue_number: int, prefix: str = "factory/", slug: str | None = None) -> str:
    if slug:
        clean = "".join(c if c.isalnum() or c in "-_" else "-" for c in slug.lower())
        clean = "-".join(filter(None, clean.split("-")))[:40]
        return f"{prefix}issue-{issue_number}-{clean}"
    return f"{prefix}issue-{issue_number}"


class GitHubClient:
    def __init__(self, token: str, repo_full_name: str, branch_prefix: str = "factory/"):
        if not token:
            raise ValueError("A GitHub token is required.")
        if "/" not in repo_full_name:
            raise ValueError("repo_full_name must be 'owner/repo'.")
        self.token = token
        self.repo_full_name = repo_full_name
        self.branch_prefix = branch_prefix
        self._gh = Github(auth=Auth.Token(token))
        self._repo = None  # lazy

    @property
    def repo(self):
        if self._repo is None:
            self._repo = self._gh.get_repo(self.repo_full_name)
        return self._repo

    # -- reads --------------------------------------------------------------
    def get_issue(self, number: int) -> Issue:
        issue = self.repo.get_issue(number)
        return Issue(number=issue.number, title=issue.title, body=issue.body or "")

    def default_branch(self) -> str:
        return self.repo.default_branch

    # -- guardrail ----------------------------------------------------------
    def _require_factory_branch(self, branch: str) -> None:
        if not branch.startswith(self.branch_prefix):
            raise ValueError(
                f"Refusing to operate on {branch!r}: must start with {self.branch_prefix!r}."
            )

    # -- writes -------------------------------------------------------------
    def open_pull_request(self, head: str, title: str, body: str, base: str | None = None):
        self._require_factory_branch(head)
        base = base or self.default_branch()
        pr = self.repo.create_pull(title=title, body=body, head=head, base=base)
        return pr.number, pr.html_url

    def post_review_comment(self, pr_number: int, body: str) -> None:
        pr = self.repo.get_pull(pr_number)
        pr.create_issue_comment(body)

    # -- git helper ---------------------------------------------------------
    def authenticated_clone_url(self) -> str:
        """URL with the token embedded for a host-side `git push`. Never log this."""
        return f"https://x-access-token:{quote(self.token, safe='')}@github.com/{self.repo_full_name}.git"
