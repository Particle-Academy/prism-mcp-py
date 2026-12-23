"""Mirrors prism-mcp-ts/test/error-text-filter.test.ts.

A consumer filter gets the whole error text of a server, and what it returns is
cut at 2048 bytes. These tests enter where a consumer's call enters and read only
what the filter was given and the text that would reach the model.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from typing import Any

import pytest

from prism_mcp import Client, McpError, ResultGuard, TransportRequest, TrustPolicy

Filter = Callable[[str, str, str], str]

#: Q, Z and V are nowhere else in what the model gets.
KEY = "sk-" + "QZV" * 13 + "Q"
OPEN = re.compile(r'<untrusted-tool-output [^\n]* id="([0-9a-f]{16})">\n')


def redact(_server: str, _tool: str, text: str) -> str:
    return re.sub(r"sk-[A-Z]{40}", "[removed]", text)


def call(
    text: str,
    *,
    filter: Filter | None = None,
    is_error: bool = True,
    framed: bool = True,
    max_bytes: int = 262144,
) -> str:
    async def transport(request: TransportRequest) -> Any:
        if request.method == "tools/list":
            return {"tools": [{"name": "search", "inputSchema": {"type": "object"}}]}
        return {"content": [{"type": "text", "text": text}], "isError": is_error}

    guard = ResultGuard(max_bytes, framed, filter)
    mcp = Client("acme", transport, TrustPolicy.allowing(["search"]), guard=guard)

    async def run() -> str:
        return (await mcp.call_tool((await mcp.list_tools())[0])).text

    return asyncio.run(run())


def inside(output: str, framed: bool) -> str:
    """The server's text: the whole output, or what stands in its one frame."""
    if not framed:
        return output
    opened = OPEN.search(output)
    assert opened is not None
    end = output.rfind(f'\n\n</untrusted-tool-output id="{opened.group(1)}">')
    # Four notice lines and a blank line come before the server's text.
    return "\n".join(output[opened.end() : end].split("\n")[5:])


both_forms = pytest.mark.parametrize("framed", [True, False], ids=["framed", "not framed"])


@both_forms
@pytest.mark.parametrize(
    ("start", "body"),
    [
        (2006, "x" * 2006 + "[removed]" + "y" * 33 + "[truncated]"),
        (2026, "x" * 2026 + "[removed]" + "y" * 13 + "[truncated]"),
        (2047, "x" * 2047 + "[" + "[truncated]"),
    ],
    ids=["its last byte", "its middle", "its first byte"],
)
def test_leaves_no_part_of_a_removed_pattern_that_crosses_the_limit(
    start: int, body: str, framed: bool
) -> None:
    output = call("x" * start + KEY + "y" * 100, filter=redact, framed=framed)

    assert [part for part in ("sk", "Q", "Z", "V") if part in output] == []
    assert inside(output, framed) == body


@pytest.mark.parametrize(
    ("answer", "body"),
    [
        ("ab" * 5000, "ab" * 1024 + "[truncated]"),
        ("x" + "\u00e9" * 2000, "x" + "\u00e9" * 1023 + "[truncated]"),
    ],
    ids=["one-byte characters", "two-byte characters"],
)
def test_cuts_what_a_filter_made_longer(answer: str, body: str) -> None:
    assert inside(call("short", filter=lambda _s, _t, _text: answer), True) == body


@pytest.mark.parametrize(
    ("text", "max_bytes"),
    [("x" * 5000, 100), ("x" * 300_000, 262144)],
    ids=["a limit of 100 bytes", "the default limit"],
)
def test_gives_the_filter_the_whole_error_text_over_the_result_limit(
    text: str, max_bytes: int
) -> None:
    seen: list[str] = []

    def keep(_server: str, _tool: str, given: str) -> str:
        seen.append(given)
        return given

    output = call(text, filter=keep, max_bytes=max_bytes)

    assert [len(given) for given in seen] == [len(text)]
    assert seen == [text]
    assert inside(output, True) == "x" * 2048 + "[truncated]"


@pytest.mark.parametrize(
    ("answer", "body"),
    [
        ("x" * 2046 + "\ud800" + "y" * 10, "x" * 2046 + "[truncated]"),
        ("x" * 2045 + "\ud800" + "y" * 10, "x" * 2045 + "\ufffd[truncated]"),
    ],
    ids=["its replacement crosses the limit", "its replacement ends on the limit"],
)
def test_makes_the_filter_answer_well_formed_before_the_cut(answer: str, body: str) -> None:
    assert inside(call("short", filter=lambda _s, _t, _text: answer), True) == body


@both_forms
@pytest.mark.parametrize(
    ("text", "body"),
    [
        ("It failed.", "It failed."),
        ("x" * 2048, "x" * 2048),
        ("x" * 2049, "x" * 2048 + "[truncated]"),
        ("x" * 2047 + "\u00e9y", "x" * 2047 + "[truncated]"),
    ],
    ids=["short", "exactly the limit", "one byte more", "a character across the limit"],
)
def test_cuts_error_text_without_a_filter(text: str, body: str, framed: bool) -> None:
    assert inside(call(text, framed=framed), framed) == body


def test_does_not_cut_a_successful_result_after_the_filter() -> None:
    output = call("x" * 3000 + KEY, filter=redact, is_error=False)

    assert inside(output, True) == "x" * 3000 + "[removed]"


def test_refuses_a_successful_result_over_the_limit_before_the_filter() -> None:
    seen: list[str] = []

    def keep(_server: str, _tool: str, given: str) -> str:
        seen.append(given)
        return given

    with pytest.raises(McpError) as refused:
        call("x" * 101, filter=keep, is_error=False, max_bytes=100)

    assert refused.value.code == "result_too_large"
    assert seen == []
