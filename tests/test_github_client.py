"""GitHub client tests that do not hit the network."""

from __future__ import annotations

import pytest

from factory.github_client import GitHubClient, make_branch_name


def make_client(prefix="factory/"):
    # Constructor is network-free (repo is lazy).
    return GitHubClient(token="dummy", repo_full_name="owner/repo", branch_prefix=prefix)


def test_branch_name_from_issue():
    assert make_branch_name(7) == "factory/issue-7"


def test_branch_name_with_slug():
    name = make_branch_name(7, slug="Fix Off-by-One!")
    assert name == "factory/issue-7-fix-off-by-one"


def test_refuses_non_factory_branch():
    client = make_client()
    with pytest.raises(ValueError):
        client.open_pull_request(head="main", title="x", body="y")


def test_require_factory_branch_ok():
    client = make_client()
    # Should not raise for a prefixed branch (no network call in this method).
    client._require_factory_branch("factory/issue-1")


def test_requires_token():
    with pytest.raises(ValueError):
        GitHubClient(token="", repo_full_name="owner/repo")


def test_requires_owner_repo_format():
    with pytest.raises(ValueError):
        GitHubClient(token="x", repo_full_name="not-a-repo")
