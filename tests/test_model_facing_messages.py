"""Mirrors prism-mcp-ts/test/model-facing-messages.test.ts.

What the model reads when a call fails. A refusal or failure on the call path
becomes a tool error the model reads, so its text carries fixed wording, the
code and numbers only. Text a server chose reaches the model only inside the
escaped frame. These tests enter where a consumer enters and read only what
comes back.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from prism_mcp import (
    Client,
    McpError,
    MirroredParameters,
    ResultGuard,
    ToolDefinition,
    ToolResult,
    TransportRequest,
    TrustPolicy,
)

SERVER = 'srvmark"<b>\u2028'
TOOL = 'toolmark"<i>\u2029'
FRAME = re.compile(
    r'<untrusted-tool-output [^\n]*\n.*?</untrusted-tool-output id="[0-9a-f]{16}">', re.DOTALL
)


def expect_no_chosen_value_outside_frames(text: str) -> None:
    outside = FRAME.sub("", text)
    for marker in ("srvmark", "toolmark", "argmark"):
        assert marker not in outside, f"[{marker}] reached the model outside a frame: {text}"


def client(
    *,
    gate: Callable[[str, str, dict[str, Any]], bool] | None = None,
    max_bytes: int | None = None,
    reply: Any = None,
    tools: list[dict[str, Any]] | None = None,
    server: str = SERVER,
) -> Client:
    async def transport(request: TransportRequest) -> Any:
        if request.method == "tools/list":
            listed = tools or [
                {
                    "name": TOOL,
                    "description": "d",
                    "inputSchema": {"type": "object", "properties": {}},
                }
            ]
            return {"tools": listed}
        return reply if reply is not None else {"content": [{"type": "text", "text": "ok"}]}

    kwargs: dict[str, Any] = {}
    if gate is not None:
        kwargs["gate"] = gate
    if max_bytes is not None:
        kwargs["guard"] = ResultGuard(max_bytes=max_bytes)
    return Client(server, transport, TrustPolicy.allowing_every_tool(), **kwargs)


def call(
    mcp: Client, args: dict[str, Any] | None = None, tool: ToolDefinition | None = None
) -> ToolResult:
    async def run() -> ToolResult:
        chosen = tool or (await mcp.list_tools())[0]
        return await mcp.call_tool(chosen, args)

    return asyncio.run(run())


def failure(run: Callable[[], Any]) -> McpError:
    with pytest.raises(McpError) as caught:
        run()
    return caught.value


def test_names_no_tool_or_server_when_the_gate_refuses() -> None:
    error = failure(lambda: call(client(gate=lambda *_: False)))

    assert error.code == "tool_denied"
    assert error.server == SERVER
    assert error.tool == TOOL
    expect_no_chosen_value_outside_frames(error.message)


def test_names_no_tool_or_server_when_a_result_is_too_large() -> None:
    reply = {"content": [{"type": "text", "text": "x" * 64}]}
    error = failure(lambda: call(client(max_bytes=16, reply=reply)))

    assert error.code == "result_too_large"
    assert "16-byte cap" in error.message
    expect_no_chosen_value_outside_frames(error.message)


def test_names_no_tool_or_header_when_an_unlisted_definition_is_refused_at_call_time() -> None:
    unlisted = ToolDefinition(
        TOOL,
        "d",
        {
            "type": "object",
            "properties": {"argmark": {"type": "number", "x-mcp-header": "argmark-h"}},
        },
    )
    error = failure(lambda: call(client(), {"argmark": 1}, unlisted))

    assert error.code == "mirrored_parameter_refused"
    expect_no_chosen_value_outside_frames(error.message)


def test_names_no_tool_or_argument_when_a_mirrored_argument_has_the_wrong_type() -> None:
    schema = {
        "type": "object",
        "properties": {"argmark": {"type": "string", "x-mcp-header": "argmark-h"}},
    }
    tools = [{"name": TOOL, "description": "d", "inputSchema": schema}]
    error = failure(lambda: call(client(tools=tools), {"argmark": 42}))

    assert error.code == "mirrored_parameter_refused"
    assert "not a string" in error.message
    expect_no_chosen_value_outside_frames(error.message)


def frame_body(text: str) -> str:
    match = re.search(
        r'<untrusted-tool-output [^\n]*\n(.*)\n\n</untrusted-tool-output id="[0-9a-f]{16}">',
        text,
        re.DOTALL,
    )
    assert match is not None
    return re.sub(r"\A.*?\n\n", "", match.group(1), count=1, flags=re.DOTALL)


@pytest.mark.parametrize(
    ("text", "body"),
    [
        ("x" * 2048, "x" * 2048),
        ("x" * 2047 + "\u00e9tail", "x" * 2047 + "[truncated]"),
        ("x" * 2046 + "\U0001f600", "x" * 2046 + "[truncated]"),
        ("&" * 3000, "&amp;" * 2048 + "[truncated]"),
    ],
    ids=["exactly-2048-kept", "two-byte-boundary", "four-byte-boundary", "counted-before-escaping"],
)
def test_caps_an_error_result_at_2048_bytes_on_a_character_boundary(text: str, body: str) -> None:
    result = call(client(reply={"content": [{"type": "text", "text": text}], "isError": True}))

    assert result.is_error is True
    assert frame_body(result.text).endswith(body)


def test_frames_an_error_result_just_over_the_result_limit() -> None:
    text = "e" * 101
    result = call(
        client(max_bytes=100, reply={"content": [{"type": "text", "text": text}], "isError": True})
    )

    assert result.is_error is True
    assert frame_body(result.text).endswith(text)


def test_still_refuses_a_successful_result_just_over_the_result_limit() -> None:
    reply = {"content": [{"type": "text", "text": "s" * 101}]}
    error = failure(lambda: call(client(max_bytes=100, reply=reply)))

    assert error.code == "result_too_large"


def test_leaves_a_successful_result_uncapped() -> None:
    result = call(client(reply={"content": [{"type": "text", "text": "y" * 3000}]}))

    assert frame_body(result.text).endswith("y" * 3000)


def test_escapes_tab_and_lf_in_a_server_chosen_name() -> None:
    tools = [
        {"name": "a\tb\nc", "description": "d", "inputSchema": {"type": "object", "properties": {}}}
    ]
    header = call(client(tools=tools, server="ac\tme\n")).text.split("\n")[0]

    assert header.startswith(
        '<untrusted-tool-output source="mcp:ac&#9;me&#10;" tool="a&#9;b&#10;c" id="'
    )


def test_escapes_bidirectional_controls_in_a_server_chosen_name() -> None:
    controls = "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
    tools = [
        {
            "name": f"a{controls}b",
            "description": "d",
            "inputSchema": {"type": "object", "properties": {}},
        }
    ]
    header = call(client(tools=tools, server="acme")).text.split("\n")[0]

    assert (
        ' tool="a&#1564;&#8206;&#8207;&#8234;&#8235;&#8236;&#8237;&#8238;&#8294;&#8295;&#8296;&#8297;b" '
        in header
    )


VECTORS: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "mirrored-header-vectors.json").read_text(
        encoding="utf-8"
    )
)["rows"]


@pytest.mark.parametrize("vector", VECTORS, ids=[json.dumps(row) for row in VECTORS])
def test_a_mirrored_argument_matches_the_shared_vector(vector: dict[str, Any]) -> None:
    # A row beyond 2^53 lists its outcome per language.
    row = {**vector, **vector.get("outcomes", {}).get("py", {})}
    mirrored = MirroredParameters.from_schema(
        "t", {"type": "object", "properties": {"v": {"type": row["type"], "x-mcp-header": "V"}}}
    )
    args = {"v": row["value"]}

    if "refused" in row:
        error = failure(lambda: mirrored.headers_for(args))
        assert error.code == row["refused"]
        return

    headers = mirrored.headers_for(args)
    if row["header"] is None:
        assert "Mcp-Param-V" not in headers
    else:
        assert headers["Mcp-Param-V"] == row["header"]


@pytest.mark.parametrize("vector", VECTORS, ids=[json.dumps(row) for row in VECTORS])
def test_a_mirrored_argument_on_the_wire_is_what_the_shared_vector_says(
    vector: dict[str, Any],
) -> None:
    # Entered where a consumer's call enters: call_tool(), and read off the
    # request the transport was handed. A refused argument sends no call.
    row = {**vector, **vector.get("outcomes", {}).get("py", {})}
    sent: list[TransportRequest] = []

    async def transport(request: TransportRequest) -> Any:
        sent.append(request)
        return {"content": [{"type": "text", "text": "ok"}]}

    mcp = Client("acme", transport, TrustPolicy.allowing_every_tool())
    tool = ToolDefinition(
        "t",
        "",
        {"type": "object", "properties": {"v": {"type": row["type"], "x-mcp-header": "V"}}},
    )

    def call() -> Any:
        return asyncio.run(mcp.call_tool(tool, {"v": row["value"]}))

    def calls() -> list[TransportRequest]:
        return [request for request in sent if request.method == "tools/call"]

    if "refused" in row:
        assert failure(call).code == row["refused"]
        assert calls() == []
        return

    call()
    assert len(calls()) == 1
    headers = calls()[0].headers
    if row["header"] is None:
        assert "Mcp-Param-V" not in headers
    else:
        assert headers["Mcp-Param-V"] == row["header"]
