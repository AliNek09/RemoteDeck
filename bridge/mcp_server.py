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
    from .cli import handle, parser

    server = MCPServer("RemoteDeck")

    def call(*argv):
        try:
            return handle(
                parser().parse_args(
                    [
                        "--profile",
                        args.profile,
                        *([] if not args.ip else ["--ip", args.ip]),
                        *argv,
                    ]
                )
            )
        except SystemExit as exc:
            raise ValueError("RemoteDeck command failed") from exc

    @server.tool()
    def deck_status() -> dict:
        """Read paired Deck status."""
        return call("status")

    @server.tool()
    def deck_games() -> dict:
        """List installed Steam games."""
        return call("games")

    @server.tool()
    def deck_diagnose(target: str) -> dict:
        """Inspect an AppID, system or Decky."""
        return call("diagnose", target)

    @server.tool()
    def deck_observe():
        """Capture the Deck screen and focused application."""
        result = call("observe")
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
        return call(
            "mods",
            appid,
            path,
            "--source",
            source,
            "--version",
            version,
            "--build",
            build,
        )

    @server.tool()
    def deck_saves_scan(appid: str) -> dict:
        """Discover save paths."""
        return call("saves", "scan", appid)

    if args.allow_actions:

        @server.tool()
        def deck_launch(appid: str) -> dict:
            """Launch an installed game."""
            return call("launch", appid)

        @server.tool()
        def deck_stop(appid: str) -> dict:
            """Request the focused game to close."""
            return call("stop", appid, "--apply")

        @server.tool()
        def deck_click(appid: str, x: int, y: int, snapshot: str) -> dict:
            """Click a coordinate from a current observation."""
            return call("click", appid, str(x), str(y), "--from", snapshot, "--observe")

        @server.tool()
        def deck_key(appid: str, key: str, snapshot: str) -> dict:
            """Send a key from a current observation."""
            return call("key", appid, key, "--from", snapshot, "--observe")

        @server.tool()
        def deck_benchmark(run_id: str) -> dict:
            """Record an already prepared benchmark."""
            return call("benchmark", "record", run_id)

    if args.allow_writes:

        @server.tool()
        def deck_save_backup(appid: str) -> dict:
            """Back up saves of a closed game."""
            return call("saves", "backup", appid, "--apply")

        @server.tool()
        def deck_save_restore(backup_id: str) -> dict:
            """Restore a save backup after owner approval."""
            return call("saves", "restore", backup_id, "--apply")

        @server.tool()
        def deck_mods_apply(
            appid: str, path: str, source: str, version: str, build: str
        ) -> dict:
            """Apply a reviewed compatible mod overlay."""
            return call(
                "mods",
                appid,
                path,
                "--source",
                source,
                "--version",
                version,
                "--build",
                build,
                "--apply",
            )

    server.run(transport="stdio")
