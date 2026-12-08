"""Coder agent: a hand-built model↔tool cycle expressed as graph nodes.

The cycle is deliberately explicit: ``model_call`` -> (conditional) -> ``tool_exec``
-> back to ``model_call``, ending when the model stops requesting tools or a limit
is reached. Malformed tool calls are validated and the model gets exactly one
chance to correct each bad call.
"""

from __future__ import annotations

import time
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from pydantic import BaseModel, Field, ValidationError

from ..guardrails import Limits
from ..llm import invoke_with_retry
from ..tools import Workspace
from ..tracing import Timer, Tracer


CODER_SYSTEM_PROMPT = """\
You are the coder agent in an automated software factory. You are given a GitHub
issue for the repository mounted at /workspace (your shell runs inside it).

Rules:
- Read files before you write them. Explore only what the issue needs.
- Keep changes minimal and focused on the issue. Do not refactor unrelated code.
- Never delete or weaken existing tests. Add tests for new behaviour.
- Run the test suite with `run_command` before you finish and fix failures you caused.
- When the issue is ambiguous or impossible, say so clearly and explain why
  instead of guessing. Declining honestly is a valid outcome.

Tools: list_dir, read_file, write_file, run_command. Paths are relative to /workspace.
"""


# --- tool argument schemas ------------------------------------------------

class ListDirArgs(BaseModel):
    path: str = Field(default=".", description="Relative directory path, e.g. 'inventory' or '.'")


class ReadFileArgs(BaseModel):
    path: str = Field(description="Relative file path, e.g. 'inventory/service.py'")


class WriteFileArgs(BaseModel):
    path: str = Field(description="Relative file path to write")
    content: str = Field(description="Full new contents of the file")


class RunCommandArgs(BaseModel):
    command: str = Field(description="Shell command to run inside /workspace, e.g. 'pytest -q'")
    timeout: int = Field(default=120, ge=1, le=300, description="Timeout in seconds")


ARG_MODELS: dict[str, type[BaseModel]] = {
    "list_dir": ListDirArgs,
    "read_file": ReadFileArgs,
    "write_file": WriteFileArgs,
    "run_command": RunCommandArgs,
}


def make_coder_tools(workspace: Workspace) -> list[StructuredTool]:
    def _list_dir(path: str = ".") -> str:
        return workspace.list_dir(path).content

    def _read_file(path: str) -> str:
        return workspace.read_file(path).content

    def _write_file(path: str, content: str) -> str:
        return workspace.write_file(path, content).content

    def _run_command(command: str, timeout: int = 120) -> str:
        return workspace.run_command(command, timeout=timeout).content

    return [
        StructuredTool.from_function(
            func=_list_dir, name="list_dir",
            description="List files and directories at a relative path.",
            args_schema=ListDirArgs,
        ),
        StructuredTool.from_function(
            func=_read_file, name="read_file",
            description="Return the contents of a file (truncated if huge).",
            args_schema=ReadFileArgs,
        ),
        StructuredTool.from_function(
            func=_write_file, name="write_file",
            description="Write the full contents of a file, creating parent directories.",
            args_schema=WriteFileArgs,
        ),
        StructuredTool.from_function(
            func=_run_command, name="run_command",
            description="Run a shell command inside the sandbox with a timeout.",
            args_schema=RunCommandArgs,
        ),
    ]


# --- coder subgraph state ------------------------------------------------

class CoderState(TypedDict, total=False):
    messages: Annotated[list[AnyMessage], add_messages]
    turn_count: int
    prompt_tokens: int
    completion_tokens: int
    started_at: float
    exit_reason: str
    corrected_call_ids: list[str]


# --- nodes ---------------------------------------------------------------

def _model_call_node(model, tracer: Tracer, limits: Limits):
    def node(state: CoderState) -> dict:
        if state.get("exit_reason"):
            return {}
        if state.get("turn_count", 0) >= limits.max_turns:
            return {"exit_reason": "turn_limit"}
        if time.monotonic() - state.get("started_at", time.monotonic()) > limits.max_seconds:
            return {"exit_reason": "time_limit"}

        turn = state.get("turn_count", 0) + 1
        with Timer() as timer:
            response = invoke_with_retry(model, state["messages"])

        usage = getattr(response, "usage_metadata", None) or {}
        prompt_tokens = usage.get("input_tokens", 0) or 0
        completion_tokens = usage.get("output_tokens", 0) or 0
        total_prompt = state.get("prompt_tokens", 0) + prompt_tokens
        total_completion = state.get("completion_tokens", 0) + completion_tokens

        tracer.emit(
            "coder", "model_call", turn=turn, duration_ms=timer.ms,
            prompt_tokens=prompt_tokens, completion_tokens=completion_tokens,
            outcome="tools" if getattr(response, "tool_calls", None) else "final",
            content_preview=(response.content or "")[:500],
        )

        update: dict[str, Any] = {
            "messages": [response],
            "turn_count": turn,
            "prompt_tokens": total_prompt,
            "completion_tokens": total_completion,
        }
        total_tokens = total_prompt + total_completion
        if total_tokens > limits.max_tokens:
            update["exit_reason"] = "token_budget"
        elif getattr(response, "tool_calls", None) and turn >= limits.max_turns:
            update["exit_reason"] = "turn_limit"
        return update

    return node


def _route_after_model(state: CoderState) -> str:
    if state.get("exit_reason"):
        return "end"
    last = state["messages"][-1]
    if getattr(last, "tool_calls", None):
        return "tools"
    return "end"


def _tool_exec_node(
    tools_by_name: dict[str, tuple[StructuredTool, type[BaseModel]]], tracer: Tracer
):
    def node(state: CoderState) -> dict:
        last = state["messages"][-1]
        corrected = list(state.get("corrected_call_ids", []))
        exit_reason = state.get("exit_reason", "")
        out: list[ToolMessage] = []

        for call in last.tool_calls:
            name = call.get("name", "")
            call_id = call.get("id") or ""
            entry = tools_by_name.get(name)
            payload = ""
            ok = False

            if entry is None:
                payload = (
                    f"Unknown tool {name!r}. Available tools: {sorted(tools_by_name)}."
                )
            else:
                tool, args_model = entry
                try:
                    args = args_model.model_validate(call.get("args") or {})
                except ValidationError as exc:
                    payload = (
                        f"Invalid arguments for {name!r}: "
                        f"{exc.errors(include_url=False)}"
                    )
                else:
                    with Timer() as timer:
                        payload = tool.invoke(args.model_dump())
                    ok = True
                    tracer.emit(
                        "coder", "tool_call", tool=name, duration_ms=timer.ms,
                        outcome="ok", args_preview=str(call.get("args"))[:300],
                        result_preview=(payload or "")[:500],
                    )

            if ok:
                out.append(ToolMessage(content=payload, tool_call_id=call_id))
                continue

            tracer.emit(
                "coder", "tool_call", tool=name, outcome="malformed",
                args_preview=str(call.get("args"))[:300], result_preview=payload[:500],
            )
            if call_id in corrected:
                exit_reason = "malformed_tool_call"
                out.append(
                    ToolMessage(
                        content=f"ERROR (repeated malformed call): {payload}",
                        tool_call_id=call_id,
                    )
                )
            else:
                corrected.append(call_id)
                out.append(
                    ToolMessage(
                        content=(
                            f"ERROR: {payload}\n"
                            "Fix the arguments and retry this call once."
                        ),
                        tool_call_id=call_id,
                    )
                )

        return {"messages": out, "corrected_call_ids": corrected, "exit_reason": exit_reason}

    return node


# --- graph ----------------------------------------------------------------

def build_coder_graph(
    model,
    workspace: Workspace,
    tracer: Tracer,
    limits: Limits | None = None,
):
    """Compile the coder subgraph (model↔tool cycle)."""
    limits = limits or Limits()
    tools = make_coder_tools(workspace)
    tools_by_name = {tool.name: (tool, ARG_MODELS[tool.name]) for tool in tools}
    bound_model = model.bind_tools(tools)

    graph = StateGraph(CoderState)
    graph.add_node("model_call", _model_call_node(bound_model, tracer, limits))
    graph.add_node("tool_exec", _tool_exec_node(tools_by_name, tracer))
    graph.add_edge(START, "model_call")
    graph.add_conditional_edges(
        "model_call", _route_after_model, {"tools": "tool_exec", "end": END}
    )
    graph.add_edge("tool_exec", "model_call")
    return graph.compile()


def initial_coder_state(issue_title: str, issue_body: str) -> CoderState:
    return {
        "messages": [
            SystemMessage(content=CODER_SYSTEM_PROMPT),
            HumanMessage(content=f"Issue to solve:\n\n# {issue_title}\n\n{issue_body}"),
        ],
        "turn_count": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "started_at": time.monotonic(),
        "corrected_call_ids": [],
    }
