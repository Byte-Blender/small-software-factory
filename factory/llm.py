"""LLM construction plus a Gemini compatibility shim.

Gemini 3 models attach a ``thought_signature`` to each function call and require
it to be echoed back on the next turn. ``langchain-openai`` (1.8.x) drops unknown
fields when parsing tool calls and strips tool-call properties when sending.

We keep the signature out of ``tool_calls`` (langchain-core validates those
strictly) and instead:
  * on parse  -> store it in ``AIMessage.additional_kwargs["tool_call_extra_content"]``
  * on send   -> re-attach ``extra_content`` to the matching outgoing tool call

This is a documented workaround (see docs/BUILD_LOG.md). If upstream adds
support, delete the shim.
"""

from __future__ import annotations

import logging

import langchain_openai.chat_models.base as _base
import openai
from langchain_core.messages import AIMessage
from langchain_openai import ChatOpenAI
from tenacity import (
    before_log,
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

logger = logging.getLogger("ssf.llm")

_RETRYABLE = (
    openai.RateLimitError,
    openai.APIConnectionError,
    openai.APITimeoutError,
    openai.InternalServerError,
)

_EXTRA_KEY = "tool_call_extra_content"
_original_convert_dict_to_message = _base._convert_dict_to_message
_original_convert_message_to_dict = _base._convert_message_to_dict
_installed = False


def _convert_dict_to_message_keeping_extra(_dict):
    message = _original_convert_dict_to_message(_dict)
    if isinstance(message, AIMessage):
        extras = {
            raw.get("id"): raw["extra_content"]
            for raw in (_dict.get("tool_calls") or [])
            if isinstance(raw, dict) and raw.get("extra_content") and raw.get("id")
        }
        if extras:
            message.additional_kwargs[_EXTRA_KEY] = extras
    return message


def _convert_message_to_dict_reattaching_extra(message, *args, **kwargs):
    out = _original_convert_message_to_dict(message, *args, **kwargs)
    if isinstance(message, AIMessage) and message.tool_calls:
        extras = message.additional_kwargs.get(_EXTRA_KEY) or {}
        for tool_call in out.get("tool_calls") or []:
            extra = extras.get(tool_call.get("id"))
            if extra:
                tool_call["extra_content"] = extra
    return out


def install_gemini_compat() -> None:
    """Idempotently patch the two conversion functions."""
    global _installed
    if _installed:
        return
    _base._convert_dict_to_message = _convert_dict_to_message_keeping_extra
    _base._convert_message_to_dict = _convert_message_to_dict_reattaching_extra
    _installed = True


def make_chat_model(settings, temperature: float = 0) -> ChatOpenAI:
    """Build the chat model from settings (works for Gemini, Ollama, Groq)."""
    install_gemini_compat()
    return ChatOpenAI(
        model=settings.llm_model,
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        temperature=temperature,
    )


@retry(
    retry=retry_if_exception_type(_RETRYABLE),
    wait=wait_exponential(multiplier=2, min=5, max=90),
    stop=stop_after_attempt(6),
    before=before_log(logger, logging.WARNING),
    reraise=True,
)
def invoke_with_retry(model, payload):
    """Invoke a chat model with backoff on 429 / transient errors (retry cap 6)."""
    return model.invoke(payload)
