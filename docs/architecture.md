# RemoteDeck architecture

RemoteDeck is a local-network controller for Steam Deck. The CLI and MCP
adapter use the same controller operations. Extensions may use
`bridge.client.RemoteDeck` as a context manager.

## Runtime and transport

The existing pinned SSH identity is used to start a user-owned Python zipapp.
The controller builds the archive deterministically from the shipped runtime
modules. The remote path is content-addressed; installation checks SHA-256.
The runtime is started on demand and exits on EOF or after 30 seconds of
inactivity. No additional system service or administrator permission is required.

An SSH session carries bounded JSON metadata and binary image payloads.
The GUI provider resolves the session and focused window before acting.
The controller stores recent observations under a bounded, managed cache.
Pillow on the controller enables pixel-based change detection.
Wayland input is reported unavailable when no compatible backend exists.

File overlays use a batched OpenSSH SFTP transfer. A staging plan lists changes
and records destination checksums before upload. The existing journal stores
backups and tracks pending modifications. Downloads use staged, verified files;
save exports address completed immutable backups. Prior transaction IDs remain valid.

## Measurement

MangoHud's per-run control socket uses explicit logging start and stop; the
runtime validates the peer process. The prepared launch fragment is applied
through Steam UI. The run duration bounds recording and sensor sampling.
Game-provided CSV exports can also be imported. Battery discharge is measured
using power or current and voltage. Missing frame-generation counters remain
unavailable. No generated frame rate is inferred from multiplier settings.

## Extensions

Existing extension manifests remain supported. Extensions can call the Python
client using their selected profile:

```python
from bridge.client import RemoteDeck

with RemoteDeck() as deck:
    print(deck.games())
    print(deck.observe())
```

The API uses the same authenticated transport and user permissions as the CLI.
MCP remains optional and runs on the controller. The agent skills describe
the focused observation, preview, apply and recovery workflow.
