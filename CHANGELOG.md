# Changelog

## 0.3.1

- **Breaking:** a pin that is `None`, empty or not text is refused. Such a pin, as an
  unset environment value leaves it, raises `McpError` with
  `server_not_configured` when the policy is built, before any request. Spaces, tabs
  and line breaks alone count as empty. Before, a pin of `None` was dropped and the
  tool was offered unpinned. Pins that are not a mapping are refused too; before, an
  empty text, `0`, `False` and an empty list counted as no pins, and a list of pairs
  was read as a mapping. Pass a dict.
- A pin applies only to a tool with exactly that name, upper and lower case included.
  A pin whose name matches no trusted tool is not reported, so check the spelling.
  With `allowing_every_tool()`, a server can offer the same tool under another name,
  and the pin does not cover that one. Trust and pins are checked in `list_tools()`,
  not again in `call_tool()`, which asks the gate.
- **Breaking:** an object of your own given as `guard` has to accept `is_error`.
  `call_tool()` passes it on every call, and a `guard()` without it raises `TypeError`
  after the tool has run. Write
  `def guard(self, server, tool, text, *, is_error=False)`, and in a subclass of
  `ResultGuard` pass `is_error` on to `super().guard()`. Without that, error text is
  not cut and is refused over `max_bytes`.
- Frame header values now follow one rule, byte for byte the same as
  prism-mcp (PHP) and prism-mcp-ts: `&`, `<`, `>`, `"` and `'` become entities, control and
  line-separator characters become numeric references, and a lone surrogate
  becomes U+FFFD. Bidirectional controls (U+061C, U+200E, U+200F,
  U+202A-U+202E, U+2066-U+2069) become numeric references too. Ordinary tool
  and server names produce the same header as before.
- The single quote is written `&#039;`, as in the other two languages.
- **Behavior change:** the server's text in the result frame body is escaped.
  `&`, `<` and `>` become `&amp;`, `&lt;` and `&gt;`; carriage return, NUL and
  every other control character except tab and line feed, U+007F-U+009F,
  U+2028, U+2029 and the bidirectional controls become numeric references.
  Tab and line feed are kept, so multi-line text stays multi-line, and quotes
  are kept. A lone surrogate becomes U+FFFD in the body as in the header,
  on the success path as well as the error path.
  A consumer filter receives the server's text unescaped, and what it returns
  is made well-formed and escaped. The rule is the same in prism-mcp (PHP) and
  prism-mcp-ts.
- An `McpError` from `call_tool()` carries fixed text and numbers in
  its message: `tool_denied`, `result_too_large` and
  `mirrored_parameter_refused` name no server, tool or header. `McpError` has
  `server` and `tool` for the application's own logs. The code is on `code`, not in
  the message, and `protocol_failure` sets neither `server` nor `tool`.
- Error text from a tool call (`isError`) is framed with at most 2048 UTF-8
  bytes of it, cut on a whole character and followed by `[truncated]` when
  longer. A consumer filter gets the whole error text first, also over the result
  limit; what it returns is made well-formed, then cut, then escaped. Only your
  transport bounds how long the text is that the filter gets. With
  `frame_provenance=False` error text is cut too.
  `error_text()` applies the rule, and
  `ResultGuard.guard()` takes `is_error=True` for error text. An error result
  over the result limit is framed under this rule; a successful result over the
  limit is refused with `result_too_large`.
- A mirrored argument reaches its `Mcp-Param-*` header only when it has the
  declared type (`string`, `integer` or `boolean`); otherwise the call is
  refused with `mirrored_parameter_refused`. A value that is not plain printable
  ASCII, has a leading or trailing space, or starts with `=?` is sent as
  `=?base64?<base64 of its UTF-8>?=`, byte for byte as prism-mcp (PHP) and
  prism-mcp-ts send it. A null, array or object argument sends no header.
- A mirrored integer parameter accepts a finite whole float within 2^53 and
  sends its integer text (`-0.0` is sent as `0`). Fractions, NaN, infinities,
  booleans and larger floats are refused.
- A mirrored header name must be a complete HTTP token. A name that ends in a line
  feed is refused like any other invalid name.
- The limit for a result (`max_bytes`) counts the text before it is escaped, so the
  model can read more than the limit: 262,144 times `&` arrives as 1,311,189 bytes
  with its frame, when the server and the tool name have one letter each. Before, it
  was 262,613.
- README: limiting the size and time of an answer is your transport's work, and
  `aiohttp` and `requests` follow redirects unless told otherwise. The transport gives
  back the `result` of the answer, and raises when the answer holds a JSON-RPC `error`.
  What your transport, gate or filter raises passes through `call_tool()` unchanged.

## 0.3.0

- **Breaking:** empty trust allowlists raise before discovery, with a distinct
  message from missing trust. Wildcard empty-server discovery remains valid.
- Report missing explicitly configured tools through optional sync or async
  `on_diagnostic`, or a native `McpDiagnosticWarning`. Diagnostics contain only
  configured names; callback failures propagate without offering tools.
- **Behavior change:** increase the default result cap from 65,536 to 262,144
  UTF-8 bytes, matching PHP. Explicit limits and disabled limits retain their
  meaning; oversized success and error results are refused.
- **Breaking:** replace silently dropped nontext content with ordered omission
  markers. Forward text only from parts labelled `type: "text"`.
- **Breaking:** invalid mirrored annotations on explicitly trusted tools raise;
  wildcard exclusions remain inspectable through `excluded()`.
- **Breaking:** only absent or literal `False` `isError` reports success. All
  other present values, including `None`, report guarded tool failure.
- No HTTP transport, cache or mirrored header value encoding change.
