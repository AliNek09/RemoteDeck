# Browser interface

Install the optional controller dependencies in your Python environment:

```sh
python -m pip install -r requirements-ui.txt
```

Run `./deck ui` on Linux or WSL, or `.\deck.ps1 ui` in PowerShell. The
bundled browser client opens on loopback. The Windows and Linux launch
scripts are also available. In WSL, copy the printed URL into a Windows
browser if browser launch is unavailable.

Choose English or Russian, a paired profile, and an installed, authenticated agent. The browser saves the language preference locally. Choose the model and supported reasoning effort before starting a conversation. Codex reads its current model catalog from App Server, Claude accepts its model aliases or a custom model ID, and Qwen uses its configured model and exposes reasoning options when available. The Pair
device form can generate the installer, show its checksum and verify the
fingerprint displayed on the physical Deck. The Deck-side installation
still requires the owner's local Konsole session.

The gateway launches Codex App Server, Claude Agent SDK or Qwen ACP in the
controller environment. It supplies a session-scoped MCP server and
proxies operations to the common controller client. Each write operation
requires an explicit approval. Mod contents and restore manifests are
checked again before execution. Device operations use the existing
transaction journal. General agent runtimes remain trusted local programs
with their native permission models; the UI approval broker gates its own MCP
operations, and does not constitute a sandbox for the controller account.

## Third-party clients

Use the printed loopback URL with POST /ag-ui and a bearer token from the
startup URL fragment. The endpoint accepts AG-UI RunAgentInput JSON and
streams SSE events. Set forwardedProps.profile and forwardedProps.agent
to select a profile and one of codex, claude or qwen. Keep threadId stable
and create a unique runId per turn. On a tool-bound interruption, send the
interrupt ID in resume with status resolved and payload approved true or
false. Never replay a mutation after a disconnected or expired run; inspect
the Deck journal first.

The server stores local event history in SQLite. Screenshots are kept in
the bounded controller observation cache. Agent processes and pending
approvals live only for the controller process lifetime.

## Development

Install Node.js on the development machine and run `npm ci` and
`npm run build` from web/. The distributed static bundle requires no Node.js
on the controller. The browser displays tool results using reusable
components and the AG-UI client SDK.


## Extension interface

Enabled RemoteDeck extensions are visible through the extensions_list tool.
The extension_run tool exposes an explicitly chosen installed extension and
command. Each invocation presents its arguments and file hashes for approval.
The extension retains its existing trusted-local-code permission model.
Use the present tool to render an A2UI 1.0 summary from structured labels and
values, and the benchmark_compare tool to display measured comparisons.

## Add an agent adapter

A trusted controller-side Python package may register a factory with the
`remotedeck.agents` entry-point group. The factory receives an environment
dictionary containing the session MCP endpoint/token and an async
`text(delta)` callback. Return an object with async `run(prompt)` and
`close()` methods. Preserve the provider's own authentication and use
`python -m bridge.ui_proxy` as the session's MCP server.
Enable the installed adapter by listing its entry-point name in
`REMOTEDECK_AGENT_ADAPTERS` (comma-separated). The browser discovers enabled
adapters at startup. Review packages before enabling them.
