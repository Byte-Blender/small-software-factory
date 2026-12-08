"""Coder subgraph tests with a scripted fake model (no network, no Docker)."""

from __future__ import annotations

from langchain_core.messages import AIMessage, ToolMessage

from factory.agents.coder import build_coder_graph, initial_coder_state
from factory.guardrails import Limits
from factory.tools import Workspace
from factory.tracing import Tracer


class FakeModel:
    """Minimal stand-in for a chat model with tool calling."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.tools = None
        self.calls = 0

    def bind_tools(self, tools):
        self.tools = tools
        return self

    def invoke(self, messages):
        self.calls += 1
        if not self.responses:
            return AIMessage(content="done (out of scripted responses)")
        return self.responses.pop(0)


def tool_call(name, args, call_id="call-1"):
    return {"name": name, "args": args, "id": call_id, "type": "tool_call"}


def make_graph(tmp_path, responses, limits=None):
    workspace = Workspace(tmp_path)
    (tmp_path / "notes.txt").write_text("hello world", encoding="utf-8")
    model = FakeModel(responses)
    tracer = Tracer(run_id="test", log_dir=tmp_path / "logs")
    graph = build_coder_graph(model, workspace, tracer, limits or Limits())
    return graph, model, tracer


def test_normal_tool_cycle_then_finish(tmp_path):
    responses = [
        AIMessage(content="", tool_calls=[tool_call("read_file", {"path": "notes.txt"})]),
        AIMessage(content="All done: the file says hello."),
    ]
    graph, _, _ = make_graph(tmp_path, responses)
    result = graph.invoke(
        initial_coder_state("t", "b"), config={"recursion_limit": 20}
    )
    tool_msgs = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert len(tool_msgs) == 1
    assert "hello world" in tool_msgs[0].content
    assert result["turn_count"] == 2
    assert not result.get("exit_reason")


def test_turn_limit_stops_loop(tmp_path):
    looping = [
        AIMessage(content="", tool_calls=[tool_call("list_dir", {"path": "."}, f"c{i}")])
        for i in range(10)
    ]
    graph, model, _ = make_graph(tmp_path, looping, Limits(max_turns=3))
    result = graph.invoke(
        initial_coder_state("t", "b"), config={"recursion_limit": 50}
    )
    assert result["turn_count"] == 3
    assert result["exit_reason"] == "turn_limit"
    assert model.calls == 3


def test_malformed_call_gets_one_correction(tmp_path):
    responses = [
        AIMessage(content="", tool_calls=[tool_call("read_file", {"wrong": "x"}, "bad-1")]),
        AIMessage(content="", tool_calls=[tool_call("read_file", {"wrong": "x"}, "bad-1")]),
        AIMessage(content="unreachable"),
    ]
    graph, model, _ = make_graph(tmp_path, responses)
    result = graph.invoke(
        initial_coder_state("t", "b"), config={"recursion_limit": 20}
    )
    assert result["exit_reason"] == "malformed_tool_call"
    # first bad call corrected, second one stopped the run
    assert model.calls == 2


def test_unknown_tool_is_treated_as_malformed(tmp_path):
    responses = [
        AIMessage(content="", tool_calls=[tool_call("delete_everything", {}, "u-1")]),
        AIMessage(content="", tool_calls=[tool_call("delete_everything", {}, "u-1")]),
    ]
    graph, _, _ = make_graph(tmp_path, responses)
    result = graph.invoke(
        initial_coder_state("t", "b"), config={"recursion_limit": 20}
    )
    assert result["exit_reason"] == "malformed_tool_call"


def test_tool_cannot_escape_workspace(tmp_path):
    responses = [
        AIMessage(content="", tool_calls=[tool_call("read_file", {"path": "../../secret.txt"})]),
        AIMessage(content="gave up"),
    ]
    graph, _, _ = make_graph(tmp_path, responses)
    result = graph.invoke(
        initial_coder_state("t", "b"), config={"recursion_limit": 20}
    )
    tool_msgs = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_msgs and "escapes the workspace" in tool_msgs[0].content


def test_write_then_read(tmp_path):
    responses = [
        AIMessage(content="", tool_calls=[tool_call("write_file", {"path": "out.txt", "content": "xyz"})]),
        AIMessage(content="", tool_calls=[tool_call("read_file", {"path": "out.txt"})]),
        AIMessage(content="done"),
    ]
    graph, _, _ = make_graph(tmp_path, responses)
    result = graph.invoke(
        initial_coder_state("t", "b"), config={"recursion_limit": 30}
    )
    assert (tmp_path / "out.txt").read_text() == "xyz"
    tool_msgs = [m for m in result["messages"] if isinstance(m, ToolMessage)]
    assert "xyz" in tool_msgs[-1].content
