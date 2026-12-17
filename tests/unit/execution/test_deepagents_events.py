"""Direct tests for translation of native DeepAgents messages."""

import json

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk

from lightspeed_agent_core.execution_types import (
    ContentBlockStopEvent,
    TextDeltaEvent,
    ThinkingDeltaEvent,
    ToolCallEvent,
)
from lightspeed_agent_core.providers.deepagents_events import (
    DeepAgentsEventFormatter,
)


def test_interleaved_text_reasoning_and_tool_call_chunks() -> None:
    """Partial tool calls are not published alongside text and reasoning."""
    first = AIMessageChunk(
        content=[{"type": "reasoning", "reasoning": "Inspecting"}],
        tool_call_chunks=[{"name": "lookup", "args": '{"key":', "id": "call-1", "index": 0}],
    )
    middle = AIMessageChunk(content="Checking.")
    last = AIMessageChunk(
        content=[{"type": "reasoning", "reasoning": "Ready"}],
        tool_call_chunks=[{"args": '"value"}', "index": 0}],
        chunk_position="last",
    )
    formatter = DeepAgentsEventFormatter(mode="batch")
    assert formatter.format_ai_message(first) == ([ThinkingDeltaEvent(thinking="Inspecting")], "")
    assert formatter.format_ai_message(middle) == (
        [ContentBlockStopEvent(), TextDeltaEvent(text="Checking.")],
        "Checking.",
    )
    assert formatter.format_ai_message(last) == (
        [
            ToolCallEvent(name="lookup", input=json.dumps({"key": "value"}), call_id="call-1"),
            ThinkingDeltaEvent(thinking="Ready"),
            ContentBlockStopEvent(),
        ],
        "",
    )
    assert formatter.flush_tool_calls() == []


def test_complete_message_replaces_pending_chunks() -> None:
    """A full message is authoritative when it repeats the pending call."""
    formatter = DeepAgentsEventFormatter(mode="chat")
    call = {"name": "lookup", "args": {}, "id": "call-1"}
    chunk = AIMessageChunk(content="", tool_call_chunks=[{**call, "args": "{}", "index": 0}])
    assert formatter.format_ai_message(chunk) == ([], "")
    assert formatter.format_ai_message(AIMessage(content="", tool_calls=[call])) == (
        [ToolCallEvent(name="lookup", input="{}", call_id="call-1")],
        "",
    )
    assert formatter.flush_tool_calls() == []
    assert formatter.format_ai_message(chunk) == ([], "")
    assert formatter.flush_tool_calls() == [
        ToolCallEvent(name="lookup", input="{}", call_id="call-1")
    ]
    assert formatter.flush_tool_calls() == []


def test_complete_message_preserves_tool_call_before_text() -> None:
    """Complete messages still publish parsed tool calls before their text."""
    message = AIMessage(
        content="Checking.",
        tool_calls=[{"name": "lookup", "args": {}, "id": "call-1"}],
    )
    assert DeepAgentsEventFormatter(mode="batch").format_ai_message(message) == (
        [
            ToolCallEvent(name="lookup", input="{}", call_id="call-1"),
            TextDeltaEvent(text="Checking."),
        ],
        "Checking.",
    )


@pytest.mark.parametrize("mode", ["batch", "chat"])
def test_reasoning_boundaries_across_chunks(mode) -> None:
    """Batch closes reasoning before text and at the final chunk; chat omits stops."""
    formatter = DeepAgentsEventFormatter(mode=mode)
    thinking = ThinkingDeltaEvent(thinking="Inspecting")
    text = TextDeltaEvent(text="Checking.")
    stop = [ContentBlockStopEvent()] if mode == "batch" else []
    reasoning = [{"type": "reasoning", "reasoning": "Inspecting"}]
    assert formatter.format_ai_message(AIMessageChunk(content=reasoning)) == ([thinking], "")
    assert formatter.format_ai_message(AIMessageChunk(content="Checking.")) == (
        [*stop, text],
        "Checking.",
    )
    assert formatter.format_ai_message(AIMessageChunk(content=reasoning)) == ([thinking], "")
    final = AIMessageChunk(content="", chunk_position="last")
    assert formatter.format_ai_message(final) == (stop, "")
    assert formatter.format_ai_message(final) == ([], "")
    assert formatter.format_ai_message(
        AIMessageChunk(content=reasoning, chunk_position="last")
    ) == ([thinking, *stop], "")
