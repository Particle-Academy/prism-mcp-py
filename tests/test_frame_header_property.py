"""Mirrors prism-mcp-ts/test/frame-header-property.test.ts.

Generated server and tool names, built from fragments a hostile server might
choose, sent through the consumer path (list_tools, then call_tool). The oracle
never re-implements the escape: it decodes the header back to the original
value and checks the frame's shape.
"""

from __future__ import annotations

import asyncio
import random
import re
from typing import Any

from prism_mcp import Client, TransportRequest, TrustPolicy

FRAGMENTS = (
    '"', "'", "<", ">", "&", "=", " ", "\t", "\n", "\r",
    "\u0000", "\u001b", "\u007f", "\u0085", "\u009f",
    "\u2028", "\u2029", "\u00a0", "\ufeff",
    'id="', '" id="0123456789abcdef', '">',
    '</untrusted-tool-output id="', "<untrusted-tool-output ",
    "&quot;", "&#10;", "&amp;", "a", "Z", "_", "-", ".",
    "\u00e9", "\u6f22", "\U0001f600",
)  # fmt: skip

# Only high, or only low, surrogates in one value: none of them can pair up, so
# every one is lone.
HIGH_SURROGATES = ("\ud800", "\udbff")
LOW_SURROGATES = ("\udc00", "\udfff")

HEADER = re.compile(
    r'<untrusted-tool-output source="mcp:([^"]*)" tool="([^"]*)" id="([0-9a-f]{16})">'
)
# Nothing in an attribute value may be a raw quote, angle bracket, control
# character or line separator.
RAW = re.compile("[\"'<>\u0000-\u001f\u007f-\u009f\u2028\u2029]")
ENTITY = re.compile(r"&(amp|lt|gt|quot|#(\d+));")
NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"'}


def hostile_value(rng: random.Random, pool: tuple[str, ...]) -> str:
    return "".join(rng.choice(pool) for _ in range(rng.randint(1, 8)))


def decoded(attribute: str) -> str:
    """The inverse of the five entities and decimal references, nothing more."""

    def one(match: re.Match[str]) -> str:
        code = match.group(2)
        return chr(int(code)) if code is not None else NAMED[match.group(1)]

    return ENTITY.sub(one, attribute)


def without_surrogates(value: str) -> str:
    return "".join("\ufffd" if 0xD800 <= ord(c) <= 0xDFFF else c for c in value)


def frame(server: str, tool: str, is_error: bool) -> str:
    async def transport(request: TransportRequest) -> Any:
        if request.method == "tools/list":
            return {
                "tools": [
                    {
                        "name": tool,
                        "description": "d",
                        "inputSchema": {"type": "object", "properties": {}},
                    }
                ]
            }
        return {"content": [{"type": "text", "text": "payload line"}], "isError": is_error}

    async def run() -> str:
        client = Client(server, transport, TrustPolicy.allowing_every_tool())
        [listed] = await client.list_tools()
        return (await client.call_tool(listed)).text

    return asyncio.run(run())


def expect_frame_holds(server: str, tool: str, is_error: bool) -> None:
    text = frame(server, tool, is_error)
    lines = text.split("\n")
    header = HEADER.fullmatch(lines[0])

    assert header is not None, (server, tool, lines[0])
    source, named, nonce = header.groups()
    assert RAW.search(source) is None
    assert RAW.search(named) is None
    assert decoded(source) == without_surrogates(server)
    assert decoded(named) == without_surrogates(tool)
    assert lines[-1] == f'</untrusted-tool-output id="{nonce}">'
    assert text.count("<untrusted-tool-output ") == 1
    assert text.count("</untrusted-tool-output") == 1
    assert "payload line" in lines


def test_one_well_formed_header_decodes_back_to_any_generated_tool_name() -> None:
    rng = random.Random(0x5EED0001)
    for run in range(300):
        expect_frame_holds("acme", hostile_value(rng, FRAGMENTS), run % 2 == 1)


def test_one_well_formed_header_decodes_back_to_any_generated_server_name() -> None:
    rng = random.Random(0x5EED0002)
    for run in range(300):
        expect_frame_holds(
            hostile_value(rng, FRAGMENTS), hostile_value(rng, FRAGMENTS), run % 2 == 1
        )


def test_lone_surrogates_are_replaced_and_every_other_character_kept() -> None:
    rng = random.Random(0x5EED0003)
    for run in range(200):
        pool = FRAGMENTS + (HIGH_SURROGATES if run % 2 == 0 else LOW_SURROGATES)
        expect_frame_holds(hostile_value(rng, pool), hostile_value(rng, pool), run % 2 == 1)
