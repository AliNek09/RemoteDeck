# Agent workflows

Run commands with `./deck` on Linux or WSL or ` .\deck.ps1` on Windows
PowerShell. Choose the owner profile with `--profile NAME`.

## Visual control and games

Use `observe` to obtain the current screen, dimensions, active app and snapshot
ID. Use `key`, `click`, `type`, `scroll` or `drag` with `--from ID` and
`--observe`. Text input is delivered as keyboard events; verify focus first.
Optional OCR requires Tesseract on the controller PATH. Desktop input is X11;
Wayland input needs a supported backend. `wait --focus APPID` or
`wait --changed ID` waits without clicking again. Image changes can include
animations. Use `launch APPID`, `game-status APPID`, `running`, and
`stop APPID --apply` for a focused game. Close confirmation dialogs visually.

## Benchmarks

Run `benchmark prepare APPID --label baseline --duration 90`. Save the existing
Steam launch options, insert the emitted environment fragment before the
existing command via Steam UI, then start the game. When the same test scene
is ready run `benchmark record RUN_ID` and `benchmark collect RUN_ID`.
Compare two runs using `benchmark compare ID1 ID2`. Restore launch options.
MangoHud must be available and generate CSV logs. Results are local; unsupported
metrics are null. Frame generation counters require independent measurement.

## Saves

Set explicit save locations in the controller profile if discovery is unavailable:

```toml
[saves."1091500"]
paths = ["/home/deck/path/to/saves"]
```

An installed Ludusavi CLI can supply candidate paths. Review `saves scan APPID`,
then `saves backup APPID` and close the game before adding `--apply`.
Use `saves list APPID` and `saves restore BACKUP_ID` to preview restoration.
Add `--apply` to restore recorded files and keep the returned transaction ID.

## MCP and skills

Run `python -m pip install -r requirements-mcp.txt` in a controller virtual
environment for optional MCP support. Configure an stdio MCP client with that
Python executable, absolute path to the `deck` launcher and arguments
`--profile NAME mcp`. Add `--allow-actions` for UI operations or
`--allow-writes` for reviewed file changes. The SSH identity is unchanged.

Install project skills using `skills install --agent codex`, `claude` or
`qwen`. Existing modified files are retained. Other agents can read the
standard skill files under `skills/` directly.

Use `saves backup APPID --apply --to NEW_DIRECTORY` to export a verified copy
of the immutable save snapshot to the controller. Each saved file is indexed
in its manifest.

Import an existing per-frame benchmark CSV with
`benchmark import APPID --file LOCAL_CSV --label NAME`. MangoHud logs and
Cyberpunk's frame-time export are supported; imported runs identify their source.

## Runtime update in 0.2.5

Existing pairings work with the new runtime. On first connection the
controller deploys the content-addressed archive in the Deck user's home.
The runtime exits on idle or disconnect. For image comparison install
`python -m pip install -r requirements-visual.txt` on the controller.
Use `type APPID TEXT --mode keys` for intentional keyboard-event input when
the optional clipboard provider is unavailable.

The benchmark preparation fragment now includes a unique MangoHud control
socket. Keep the existing launch options, apply the fragment through the Steam
UI, restart the game and use the record command once the test scene is ready.
`benchmark cancel RUN_ID` can request recording cancellation from another
controller invocation. Use collect to retrieve available logs after cancellation.
