"""Tests for the Gemini thought-signature compat shim."""

from __future__ import annotations

import langchain_openai.chat_models.base as base
from langchain_core.messages import AIMessage

from factory.llm import install_gemini_compat

SIGNATURE = {"google": {"thought_signature": "SIG-abc"}}
RAW_TOOL_CALL = {
    "id": "call_1",
    "type": "function",
    "function": {"name": "list_dir", "arguments": '{"path": "."}'},
    "extra_content": SIGNATURE,
}


def test_parse_stores_signature_in_additional_kwargs():
    install_gemini_compat()
    msg = base._convert_dict_to_message(
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [RAW_TOOL_CALL],
        }
    )
    assert msg.tool_calls[0]["name"] == "list_dir"
    assert msg.additional_kwargs["tool_call_extra_content"] == {"call_1": SIGNATURE}


def test_send_reattaches_signature():
    install_gemini_compat()
    msg = AIMessage(
        content="",
        tool_calls=[{"name": "list_dir", "args": {"path": "."}, "id": "call_1", "type": "tool_call"}],
        additional_kwargs={"tool_call_extra_content": {"call_1": SIGNATURE}},
    )
    out = base._convert_message_to_dict(msg)
    assert out["tool_calls"][0]["extra_content"] == SIGNATURE


def test_plain_tool_call_has_no_extra_content():
    install_gemini_compat()
    raw = {"id": "c2", "type": "function", "function": {"name": "x", "arguments": "{}"}}
    msg = base._convert_dict_to_message({"role": "assistant", "content": "", "tool_calls": [raw]})
    assert "tool_call_extra_content" not in msg.additional_kwargs
    out = base._convert_message_to_dict(msg)
    assert "extra_content" not in out["tool_calls"][0]
