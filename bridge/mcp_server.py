"""Optional local MCP adapter; all operations share the CLI validation."""

import json
from pathlib import Path


def serve(args):
    try:
        from mcp.server import MCPServer
        from mcp.types import ImageContent, TextContent
    except ImportError as exc:
        raise ValueError(
            "Install optional MCP dependencies: python -m pip install -r requirements-mcp.txt"
        ) from exc
    import base64
    from .client import RemoteDeck

    client = RemoteDeck(args.profile, args.ip)
    from . import __version__

    server = MCPServer("RemoteDeck", version=__version__)

    @server.tool()
    def deck_status() -> dict:
        """Read paired Deck status."""
        return client.status()

    @server.tool()
    def deck_games() -> dict:
        """List installed Steam games."""
        return client.games()

    @server.tool()
    def deck_diagnose(target: str) -> dict:
        """Inspect an AppID, system or Decky."""
        return client.diagnose(target)

    @server.tool()
    def deck_observe():
        """Capture the Deck screen and focused application."""
        result = client.observe()
        return [
            TextContent(type="text", text=json.dumps(result)),
            ImageContent(
                type="image",
                mimeType="image/png",
                data=base64.b64encode(Path(result["screen"]).read_bytes()).decode(),
            ),
        ]

    @server.tool()
    def deck_mods_preview(
        appid: str, path: str, source: str, version: str, build: str
    ) -> dict:
        """Preview a game mod overlay."""
        return client.mods(appid, path, source, version, build)

    @server.tool()
    def deck_saves_scan(appid: str) -> dict:
        """Discover save paths."""
        return client.saves("scan", appid)

    if args.allow_actions:

        @server.tool()
        def deck_launch(appid: str) -> dict:
            """Launch an installed game."""
            return client.launch(appid)

        @server.tool()
        def deck_stop(appid: str) -> dict:
            """Request the focused game to close."""
            return client.stop(appid)

        @server.tool()
        def deck_click(appid: str, x: int, y: int, snapshot: str) -> dict:
            """Click a coordinate from a current observation."""
            return client.input("click", appid, snapshot, point=[x, y])

        @server.tool()
        def deck_key(appid: str, key: str, snapshot: str) -> dict:
            """Send a key from a current observation."""
            return client.input("key", appid, snapshot, key=key)

        @server.tool()
        def deck_benchmark(run_id: str) -> dict:
            """Record an already prepared benchmark."""
            return client.benchmark("record", run_id)

    if args.allow_writes:

        @server.tool()
        def deck_save_backup(appid: str) -> dict:
            """Back up saves of a closed game."""
            return client.saves("backup", appid, True)

        @server.tool()
        def deck_save_restore(backup_id: str) -> dict:
            """Restore a save backup after owner approval."""
            return client.saves("restore", backup_id, True)

        @server.tool()
        def deck_mods_apply(
            appid: str, path: str, source: str, version: str, build: str
        ) -> dict:
            """Apply a reviewed compatible mod overlay."""
            return client.mods(appid, path, source, version, build, True)

    try:
        server.run(transport="stdio")
    finally:
        client.close()
