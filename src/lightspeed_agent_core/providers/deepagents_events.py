"""Translate native DeepAgents messages into public provider events."""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from typing import Any

from lightspeed_agent_core.execution_types import (
    ContentBlockStopEvent,
    ExecutionMode,
    ProviderEvent,
    StreamChunkType,
    TextDeltaEvent,
    ThinkingDeltaEvent,
    ToolCallEvent,
    stringify,
)


class DeepAgentsEventFormatter:
    """Shape public events from native messages for one query."""

    def __init__(self, *, mode: ExecutionMode) -> None:
        self._mode = mode
        self._thinking = False
        self._pending_tool_call_chunk: Any | None = None

    def flush_tool_calls(self) -> list[ProviderEvent]:
        """Emit buffered calls once at a message or execution boundary."""
        chunk = self._pending_tool_call_chunk
        self._pending_tool_call_chunk = None
        return self._tool_calls_to_provider_events(chunk) if chunk is not None else []

    def format_ai_message(self, msg: Any) -> tuple[list[ProviderEvent], str]:
        """Return ordered public events and the text delta for a native AI message."""
        is_chunk = msg.type == "AIMessageChunk"
        final_chunk = is_chunk and getattr(msg, "chunk_position", None) == "last"
        events: list[ProviderEvent] = []
        pending = self._pending_tool_call_chunk
        if is_chunk:
            chunks = getattr(msg, "tool_call_chunks", []) or []
            if chunks or (pending is not None and final_chunk):
                current = type(msg)(
                    content="",
                    tool_call_chunks=chunks,
                    chunk_position="last" if final_chunk else None,
                )
                self._pending_tool_call_chunk = current if pending is None else pending + current
            if final_chunk:
                events.extend(self.flush_tool_calls())
        elif pending is not None:
            if getattr(msg, "tool_calls", None):
                # The complete message supersedes the buffered chunks; emit only its calls.
                self._pending_tool_call_chunk = None
            else:
                events.extend(self.flush_tool_calls())

        message_events, text = self._ai_message_to_provider_events(
            msg, include_tool_calls=not is_chunk
        )
        events.extend(self._format_reasoning_events(message_events, final_chunk=final_chunk))
        return events, text

    def _format_reasoning_events(
        self, events: Iterable[ProviderEvent], *, final_chunk: bool = False
    ) -> Iterator[ProviderEvent]:
        """Preserve event order, including explicit block stops in batch mode only."""
        for event in events:
            if self._thinking and event.type == "text_delta":
                if self._mode == "batch":
                    yield ContentBlockStopEvent()
                self._thinking = False
            if self._mode == "batch" or not isinstance(event, ContentBlockStopEvent):
                yield event
            if event.type == "thinking_delta":
                self._thinking = True
            elif event.type in ("content_block_stop", StreamChunkType.TOOL_CALL):
                self._thinking = False
        if final_chunk and self._thinking:
            if self._mode == "batch":
                yield ContentBlockStopEvent()
            self._thinking = False

    @staticmethod
    def _tool_calls_to_provider_events(msg: Any) -> list[ProviderEvent]:
        """Map complete parsed tool calls to provider events."""
        return [
            ToolCallEvent(
                name=tc.get("name", ""),
                input=json.dumps(tc.get("args", {})),
                call_id=tc.get("id", ""),
            )
            for tc in msg.tool_calls or []
        ]

    def _ai_message_to_provider_events(
        self,
        msg: Any,
        *,
        include_tool_calls: bool = True,
    ) -> tuple[list[ProviderEvent], str]:
        """Return provider events and the accumulated text delta for one native AI message."""
        events: list[ProviderEvent] = (
            self._tool_calls_to_provider_events(msg) if include_tool_calls else []
        )
        text_delta = ""

        for block in getattr(msg, "content_blocks", []):
            btype = block["type"] if isinstance(block, dict) else getattr(block, "type", "")
            if btype == "reasoning":
                reasoning = (
                    block.get("reasoning", "")
                    if isinstance(block, dict)
                    else getattr(block, "reasoning", "")
                )
                if reasoning:
                    events.append(ThinkingDeltaEvent(thinking=reasoning))
            elif btype == "text":
                text = (
                    block.get("text", "") if isinstance(block, dict) else getattr(block, "text", "")
                )
                if text:
                    events.append(TextDeltaEvent(text=text))
                    text_delta += text

        if not getattr(msg, "content_blocks", None) and msg.content:
            content = msg.content if isinstance(msg.content, str) else stringify(msg.content)
            if content and not msg.tool_calls:
                events.append(TextDeltaEvent(text=content))
                text_delta += content

        if any(event.type == "thinking_delta" for event in events) and (
            msg.type != "AIMessageChunk" or getattr(msg, "chunk_position", None) == "last"
        ):
            events.append(ContentBlockStopEvent())

        return events, text_delta
