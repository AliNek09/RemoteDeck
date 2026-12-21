# Working with a Steam Deck through this repository

For a new installation, follow the [first-time agent setup guide](docs/agent-install.md).

Use the owner's named profile. Start with `deck doctor`, then use `deck games`
and `deck game APPID` to resolve installed games and builds. The launcher is
`./deck` on Linux and WSL or `.\deck.ps1` in Windows PowerShell. Never accept a
new SSH host key without checking the fingerprint on the physical Deck.
Keep controller keys, screenshots, game data and operation outputs private.
If a paired Deck changes IP, use `deck locate` before asking the owner for
a new address.

Use unprivileged commands and touch only the game or files the owner requested.
Before applying a mod, verify its source, compatible build and contents. Close the
game before writing, preview the overlay, record the transaction ID, and verify
the result. Do not edit Steam-managed VDF files while Steam runs. The owner must
perform any administrator work locally. Never request or enter the owner's password.

For visual work, take a screenshot, verify focus, send one input, and take another
screenshot after significant actions. In Gaming Mode, the focused Steam UI
uses AppID 769. `deck key 769 ctrl+1` opens the Steam menu, and
`deck key 769 ctrl+2` toggles Quick Access (including Decky if installed). Stop on an unexpected payment, login or
deletion screen. Avoid writing to existing saves unless the task requires it.
Review third-party plugins before enabling them. See [the README](README.md).

For visual work prefer `deck observe` and use its snapshot ID with
`--from ID --observe`. Use `deck diagnose` for evidence, and the benchmark
and save workflows in [docs/workflows.md](docs/workflows.md).
