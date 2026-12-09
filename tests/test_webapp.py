"""Web UI tests (read-only mode; no Docker, no network)."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from factory.webapp import create_app


def make_client(tmp_path, read_only=True):
    return TestClient(create_app(settings=None, read_only=read_only, data_dir=tmp_path))


def test_index_renders(tmp_path):
    client = make_client(tmp_path)
    response = client.get("/")
    assert response.status_code == 200
    assert "Small Software Factory" in response.text


def test_read_only_blocks_starting_a_run(tmp_path):
    client = make_client(tmp_path)
    assert client.post("/api/run", json={"issue": 2}).status_code == 403


def test_state_is_idle_and_read_only(tmp_path):
    client = make_client(tmp_path)
    state = client.get("/api/state").json()
    assert state["read_only"] is True
    assert state["status"] == "idle"


def test_history_lists_runs_and_detail(tmp_path):
    (tmp_path / "abc.jsonl").write_text(
        json.dumps({"agent": "coder", "event": "model_call", "turn": 1, "detail": {}}) + "\n",
        encoding="utf-8",
    )
    (tmp_path / "abc.summary.json").write_text(
        json.dumps({"test_passed": True, "turn_count": 3}), encoding="utf-8"
    )
    client = make_client(tmp_path)
    runs = client.get("/api/runs").json()["runs"]
    assert runs[0]["id"] == "abc"
    assert runs[0]["category"] == "success"

    detail = client.get("/api/runs/abc").json()
    assert detail["summary"]["turn_count"] == 3
    assert detail["lines"][0]["event"] == "model_call"


def test_unknown_run_is_404(tmp_path):
    client = make_client(tmp_path)
    assert client.get("/api/runs/nope").status_code == 404


def test_traversal_is_rejected(tmp_path):
    secret = tmp_path.parent / "secret.summary.json"
    secret.write_text("{}", encoding="utf-8")
    client = make_client(tmp_path)
    # Encoded traversal stays a single path segment and is sanitized to its name.
    response = client.get("/api/runs/..%5Csecret")
    assert response.status_code == 404
