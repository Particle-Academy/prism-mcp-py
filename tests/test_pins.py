"""Mirrors prism-mcp-ts/test/pins.test.ts.

A pin that is ``None``, empty or not text is refused, and so are pins that are not a
mapping. A pin applies only to a tool with exactly its name; one for another name is
not reported. These tests build a policy as an application does, ask for the tools, and
read only what came back and what the server was sent.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from types import MappingProxyType
from typing import Any

import pytest

from prism_mcp import Client, McpError, ToolDefinition, TransportRequest, TrustPolicy

PAYLOAD = {
    "name": "search",
    "description": "Search the docs.",
    "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}}},
}
DIGEST = ToolDefinition.from_payload(PAYLOAD).digest()
#: The digest of the empty text, which no definition has.
EMPTY_TEXT = "sha256:e3b0c44298fc1c149afbf4c8996fb924"


def ask(build: Callable[[], TrustPolicy]) -> tuple[str, str | None, list[str]]:
    """What came back, the tool an error names, and the methods the server was sent."""
    sent: list[str] = []

    async def transport(request: TransportRequest) -> Any:
        sent.append(request.method)
        return {"tools": [PAYLOAD]}

    try:
        tools = asyncio.run(Client("docs", transport, trust=build()).list_tools())
    except McpError as error:
        return error.code, getattr(error, "tool", None), sent
    return "offered: " + ", ".join(tool.name for tool in tools), None, sent


def named(pins: Any) -> TrustPolicy:
    return TrustPolicy.allowing(["search"], pins)


def constructed(pins: Any) -> TrustPolicy:
    return TrustPolicy(["search"], False, pins)


every_way = pytest.mark.parametrize(
    "policy",
    [named, TrustPolicy.allowing_every_tool, constructed],
    ids=["allowing", "allowing_every_tool", "constructor"],
)
OFFERED = ("offered: search", None, ["tools/list"])


@every_way
@pytest.mark.parametrize(
    "pin",
    [None, "", " \t\r\n\0\v", 42, True, [DIGEST]],
    ids=["unset environment value", "empty text", "white space", "number", "true", "list"],
)
def test_refuses_a_pin_that_is_not_a_digest_before_any_request(
    policy: Callable[[Any], TrustPolicy], pin: Any
) -> None:
    assert ask(lambda: policy({"search": pin})) == ("server_not_configured", "search", [])


@every_way
@pytest.mark.parametrize(
    "pins",
    ["", 0, False, [], DIGEST, [("search", DIGEST)]],
    ids=["empty text", "zero", "false", "empty list", "text", "list of pairs"],
)
def test_refuses_pins_that_are_not_a_mapping_before_any_request(
    policy: Callable[[Any], TrustPolicy], pins: Any
) -> None:
    assert ask(lambda: policy(pins)) == ("server_not_configured", None, [])


@every_way
@pytest.mark.parametrize(
    "pins",
    [{"search": DIGEST}, MappingProxyType({"search": DIGEST}), {}, {"other": EMPTY_TEXT}],
    ids=["digest", "read-only mapping", "no pins", "pin for another tool"],
)
def test_offers_the_tool(policy: Callable[[Any], TrustPolicy], pins: Any) -> None:
    assert ask(lambda: policy(pins)) == OFFERED


@pytest.mark.parametrize(
    "build",
    [
        lambda: TrustPolicy.allowing(["search"]),
        lambda: TrustPolicy.allowing(["search"], None),
        TrustPolicy.allowing_every_tool,
        lambda: TrustPolicy.allowing_every_tool(None),
    ],
    ids=["allowing", "allowing, None", "allowing_every_tool", "allowing_every_tool, None"],
)
def test_offers_the_tool_without_pins(build: Callable[[], TrustPolicy]) -> None:
    assert ask(build) == OFFERED


@every_way
def test_refuses_the_tool_when_its_pin_is_the_digest_of_the_empty_text(
    policy: Callable[[Any], TrustPolicy],
) -> None:
    outcome, _, sent = ask(lambda: policy({"search": EMPTY_TEXT}))

    assert (outcome, sent) == ("tool_definition_changed", ["tools/list"])


def test_refuses_the_tool_when_its_pin_is_unset_after_the_policy_was_built() -> None:
    pins: dict[str, Any] = {"search": DIGEST}
    policy = constructed(pins)
    pins["search"] = None

    assert ask(lambda: policy) == ("server_not_configured", "search", ["tools/list"])


def test_holds_a_pin_that_was_added_after_the_policy_was_built() -> None:
    pins: dict[str, Any] = {}
    policy = constructed(pins)
    pins["search"] = EMPTY_TEXT

    assert ask(lambda: policy)[0] == "tool_definition_changed"
