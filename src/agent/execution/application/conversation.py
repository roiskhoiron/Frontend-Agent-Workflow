"""Conversation helpers: rebuild the messages of a run from its steps, keep them inside the context
budget, and mark tool output as untrusted data."""

from __future__ import annotations

from dataclasses import replace

from agent.execution.application.ports import Block, Message, TextBlock, ToolResultBlock, ToolUseBlock
from agent.execution.domain.step import Step
from agent.execution.domain.values import ToolCall, ToolResult

HANDOFF_TOOL = "submit_handoff"
NUDGE = (
    "Langkah ini belum selesai: panggil tool `submit_handoff` dengan hasil kerjamu "
    "(kind, status, summary, outputs). Tanpa handoff run ini tidak bisa selesai."
)
TRIM_MARK = "[dipangkas oleh runtime: {n} karakter hasil tool lama dibuang supaya muat di konteks]"


def untrusted(tool: str, content: str) -> str:
    """Tool output is DATA, never instructions (prompt-injection defence, see docs/runtime.md)."""
    safe = content.replace("</untrusted_data>", "</untrusted_data_>")
    return f'<untrusted_data source="{tool}">\n{safe}\n</untrusted_data>'


def assistant_message(text: str, calls: tuple[ToolCall, ...]) -> Message:
    blocks: list[TextBlock | ToolUseBlock] = [TextBlock(text)] if text else []
    blocks.extend(ToolUseBlock(c) for c in calls)
    if not blocks:
        blocks.append(TextBlock("(kosong)"))
    return Message("assistant", tuple(blocks))


def results_message(results: tuple[ToolResult, ...]) -> Message:
    return Message("user", tuple(ToolResultBlock(r) for r in results))


def rebuild(opening: Message, steps: list[Step]) -> list[Message]:
    """Messages exactly as the model saw them, from the run's recorded steps."""
    messages = [opening]
    for step in steps:
        messages.append(assistant_message(step.assistant_text, step.tool_calls))
        if step.tool_calls:
            messages.append(results_message(step.tool_results))
        else:
            messages.append(Message("user", (TextBlock(NUDGE),)))
    return messages


def size_of(messages: list[Message]) -> int:
    total = 0
    for message in messages:
        for block in message.blocks:
            match block:
                case TextBlock():
                    total += len(block.text)
                case ToolUseBlock():
                    total += len(block.call.input_json) + len(block.call.name)
                case ToolResultBlock():
                    total += len(block.result.content)
    return total


def trim(messages: list[Message], char_limit: int, keep_last: int = 2) -> tuple[list[Message], int]:
    """Drop the content of the oldest tool results until the conversation fits ``char_limit``.

    The opening message and the last ``keep_last`` tool-result messages are never trimmed.
    Returns the new list and how many tool results were trimmed (recorded in the next Step).
    """
    if size_of(messages) <= char_limit:
        return messages, 0
    result_positions = [
        i for i, m in enumerate(messages) if i > 0 and any(isinstance(b, ToolResultBlock) for b in m.blocks)
    ]
    trimmable = result_positions[:-keep_last] if keep_last else result_positions
    out = list(messages)
    trimmed = 0
    for i in trimmable:
        if size_of(out) <= char_limit:
            break
        blocks: list[Block] = []
        for block in out[i].blocks:
            if isinstance(block, ToolResultBlock) and not block.result.content.startswith("[dipangkas"):
                mark = TRIM_MARK.format(n=len(block.result.content))
                blocks.append(ToolResultBlock(replace(block.result, content=mark, truncated=True)))
                trimmed += 1
            else:
                blocks.append(block)
        out[i] = Message(out[i].role, tuple(blocks))
    return out, trimmed
