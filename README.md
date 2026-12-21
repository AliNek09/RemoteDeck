# RemoteDeck

![RemoteDeck — terminal connected to a Steam Deck](assets/remotedeck-cover.png)

RemoteDeck lets you work on your Steam Deck from your computer, using a
terminal or a coding agent. Pair it once over your local network to inspect
games, test mods, copy saves, and see what's on the Deck's screen.

Designed for agents with terminal and local file access, including Claude Code,
Codex, Qwen Code, and other compatible coding agents.

**Plug and play for your own workflows.** The starter kit handles SSH, file
transfers, backups, screenshots, and input. Reuse those commands in a TOML
recipe, or have your agent write a plugin and install it from a folder or ZIP.

## Use it with an agent

If the agent is setting up RemoteDeck for the first time, send it the
[first-time agent setup guide](docs/agent-install.md).

After pairing, open this repository in an agent with terminal access on your
computer and point it to [AGENTS.md](AGENTS.md). Give it a task like this:

> Use the default profile. Find my installed Cyberpunk 2077 build and Proton
> prefix, then preview the mod ZIP in Downloads. Show me the overlay paths
> and stop before applying it.

## Browser interface (0.3.0)

Open a local agent workspace with `./deck ui` or `.\deck.ps1 ui` after
installing the optional controller UI dependencies. Select your paired Deck
and agent, review tool calls and approve changes directly in the browser.
See [browser setup and AG-UI integration](docs/ui.md).

## Get connected

| Controller | Launcher | Requirements |
| --- | --- | --- |
| Windows 11 | `.\deck.ps1` | PowerShell 7.4+, Python 3.11+ as `python.exe`, Windows OpenSSH client 9+ |
| WSL 2 | `./deck` | Python 3.11+ and Linux OpenSSH client 9+ in the distribution |
| Linux | `./deck` | Python 3.11+ and OpenSSH client 9+ |

Clone the repository or unpack the source ZIP. Your computer needs `ssh`,
`scp`, `ssh-keygen`, and `ssh-keyscan` on PATH. If needed, run `chmod +x deck`
on Linux or WSL. On Windows, `python.exe .\deck` is also supported.

1. Connect both devices to the same trusted LAN. Find the values below and
   replace the placeholders in the commands. In PowerShell, use `.\deck.ps1`
   in place of `./deck`.

   - `DECK_IP` — the Deck's IPv4 address in its Desktop Mode network settings.
   - `PC_IP` — your computer's LAN IPv4 address. On Windows, including WSL 2
     NAT, get it from the active Windows network adapter with `ipconfig`.
     On Linux, use `ip -4 addr`.
   - `LAN_CIDR` — your LAN's network address and prefix length. Use the
     network that contains both addresses.

2. On the computer, create a profile and generate the Deck installer.

   ```sh
   ./deck profile init default --ip DECK_IP --lan LAN_CIDR
   ./deck bootstrap --pc PC_IP --output deck-install.sh
   ```

3. Transfer `deck-install.sh` to the Deck, for example by USB. In Konsole,
   run `sha256sum deck-install.sh` and compare the full hash with the value
   printed on the computer. Then run `bash deck-install.sh` and read the
   SSH fingerprint shown on the Deck.
4. Back on the computer, pair using that fingerprint and verify the connection.

   ```sh
   ./deck pair SHA256:REPLACE_WITH_THE_FINGERPRINT_FROM_THE_DECK
   ./deck doctor
   ./deck games
   ```

You can also use `./deck serve --pc PC_IP` for a five-minute,
one-use download. Run the printed command in Konsole and check the SHA-256
before running the installer. With default WSL 2 NAT, use manual transfer.

## RemoteDeck 0.2.5

Use `deck observe` before interacting with a focused game, then pass its
snapshot ID to `deck click APPID X Y --from ID --observe`. Launch and inspect
games with `deck launch APPID` and `deck game-status APPID`. For
troubleshooting, try `deck diagnose APPID` or `deck diagnose decky`.

Install agent skills with `deck skills install --agent codex` (also
`claude` and `qwen`). Optional MCP, performance measurement and save
workflows are documented in [the agent workflows guide](docs/workflows.md).

## Runtime architecture

Version 0.2.5 uses an on-demand, versioned Python runtime over the existing SSH
connection, a shared controller API, binary screen responses and batch SFTP.
See [architecture](docs/architecture.md) for extension and deployment details.

## Daily workflows

The examples use Cyberpunk 2077's Steam AppID `1091500`. Use `./deck games`
and `./deck game "Game name"` to look up other installed Steam games and builds.

### Diagnose a game that stopped launching

Check the connection, identify the build and Proton prefix, then read the log.
To generate a missing log, add `PROTON_LOG=1 %command%` in Steam Launch Options
and reproduce the problem.

```sh
./deck doctor
./deck game 1091500
./deck logs 1091500 --lines 120
```

`./deck proton` lists installed Proton tools. `./deck status` shows SteamOS,
session mode, storage, and battery.

### Preview, install, and undo a mod

Use a folder or ZIP laid out from the game's install root. Substitute the
installed build ID and the mod's actual version and source URL.

```sh
./deck game 1091500
./deck mods 1091500 ./downloads/my-mod.zip --build BUILD_ID --version 1.2.0 --source https://example.com/my-mod
```

Review the paths and confirm build compatibility. Close the game, run the same
command with `--apply`, and keep the transaction ID. Test the game. If you need
to undo the change, close it again and use that ID.

```sh
./deck history
./deck rollback TRANSACTION_ID
```

### Back up or move a save or configuration file

Close the app that writes the file and substitute its actual path.

```sh
./deck ls /home/deck
./deck pull /home/deck/Documents/game-config.ini ./game-config-copy.ini
./deck backup /home/deck/Documents/game-config.ini --to ./game-config-snapshot.ini
```

`pull` makes a verified local copy. `backup` saves a Deck-side snapshot you
can recover with `./deck restore BACKUP_ID`. With `--to` it also downloads
a copy. Use `push` to put an edited file back and keep its transaction ID.

```sh
./deck push ./game-config-copy.ini /home/deck/Documents/game-config.ini
```

Directory pushes overlay files into an existing destination. Transfers copy
regular files, skip empty directories, and reject symbolic links.

### Inspect the screen and send a focused input

Open the first screenshot and verify the focused game before sending a key.
Capture another frame to check the result.

```sh
./deck screen
./deck key 1091500 Return
./deck screen
```

`screen` prints the path to `screen.png` in your profile. Pass a new filename
to keep a separate capture. Use `click APPID X Y` for a focused app, or app ID
`769` for the focused Gaming Mode Steam UI. Desktop input requires X11.

Run `./deck smoke` to test transfer and rollback on temporary files in the
Deck user's cache.

## Extend it for your setup

### Save a recipe for commands you already use

Add this to your profile's `profile.toml` to repeat the diagnostics above.

```toml
[recipes.cyberpunk-check]
steps = [
  ["doctor"],
  ["game", "1091500"],
  ["proton"],
]
```

```sh
./deck recipe run cyberpunk-check
./deck recipe run cyberpunk-check --apply
```

The first command previews the steps. The second runs them in order and stops
at the first failure.

### Install a plugin for a new capability

Try the included health plugin. It collects Deck status and installed games.

```sh
./deck plugin install examples/health
./deck plugin enable health
./deck plugin run health report
```

For a custom plugin, ask your agent to package a Python entry point and
`plugin.toml`. For example, build a plugin that collects build IDs and logs
for several games into one local report. Review the code before enabling
it. Plugins run on your computer with your user permissions. See the
[plugin API](docs/extensions.md#plugin-api-v1) for the package format and
how to call RemoteDeck from a plugin.

## Access and recovery

The SSH key grants access to the `deck` user's files and processes. Keep it
private and use the connection on a trusted LAN. If the IP changes, run
`./deck locate` to find the already-paired Deck by its pinned SSH key.
Use `./deck --ip NEW_IP doctor` when you know the new address. Verify changed host keys on the physical Deck.
Run any required administrator commands yourself in Konsole on the Deck. See
[configuration and recovery](docs/configuration.md) to stop or remove access.

[MIT licensed](LICENSE). RemoteDeck is an independent project.
