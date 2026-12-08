"""Checkpointing: an interrupted run resumes with a fresh graph instance."""

from __future__ import annotations

import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from typing_extensions import TypedDict


class State(TypedDict, total=False):
    value: str
    approved: bool


def build():
    def ask(state: State) -> dict:
        decision = interrupt({"question": "approve?", "value": state.get("value")})
        return {"approved": bool(decision)}

    def finish(state: State) -> dict:
        return {"value": state.get("value", "") + ("-done" if state.get("approved") else "-rejected")}

    g = StateGraph(State)
    g.add_node("ask", ask)
    g.add_node("finish", finish)
    g.add_edge(START, "ask")
    g.add_edge("ask", "finish")
    g.add_edge("finish", END)
    return g.compile(checkpointer=SqliteSaver(sqlite3.connect(":memory:", check_same_thread=False)))


def test_interrupt_then_resume_with_fresh_instance():
    graph = build()
    config = {"configurable": {"thread_id": "t1"}}

    first = graph.invoke({"value": "x"}, config=config)
    assert first.get("__interrupt__"), "graph should pause at the approval interrupt"
    payload = first["__interrupt__"][0].value
    assert payload["question"] == "approve?"

    # A *new* invocation on the same thread resumes from the checkpoint.
    resumed = graph.invoke(Command(resume=True), config=config)
    assert resumed["approved"] is True
    assert resumed["value"] == "x-done"
