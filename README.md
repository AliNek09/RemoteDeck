# RemoteDeck

RemoteDeck is an **agent-ready toolkit for working on your Steam Deck from
your computer**. Pair your Deck once over your local network, open this
repository in Codex or another coding agent with terminal access, and describe
what you want done. The agent uses the same commands you can run yourself.

**Plug and play is the starting point.** RemoteDeck ships with SSH pairing,
Steam library inspection, file transfers, mod previews, backups, screenshots,
and input for focused apps. You bring the task, the game, and any files you
want to work with. When a task becomes routine, save it as a recipe. When you
need a new capability, have your agent build a plugin and install it from a
folder or ZIP. A plugin can call the built-in commands, so it can reuse the
connection and file tools without changes to RemoteDeck itself.

## What you can do

| If you want to… | What you can do with RemoteDeck |
| --- | --- |
| Figure out why a game stopped launching | Check the installed Steam build and Proton prefix, read an existing Proton log, and capture the error screen. |
| Try a mod without losing the original files | Inspect the mod overlay, check its expected build, apply it after closing the game, and roll back by transaction ID if needed. |
| Copy a save or configuration off the Deck | Download it with checksum verification or take a Deck-side snapshot before editing it. |
| See what the Deck is showing from your computer | Take a screenshot and send a key or click to the focused game. Capture a fresh frame after each action. |
| Repeat a task across sessions | Save a list of commands in a TOML recipe or install a plugin for something specific to your setup. |

## Get connected

| Controller | Launcher | Requirements |
| --- | --- | --- |
| Windows 11 | `.\deck.ps1` | PowerShell 7.4+, Python 3.11+ as `python.exe`, Windows OpenSSH client 9+ |
| WSL 2 | `./deck` | Python 3.11+ and Linux OpenSSH client 9+ in the distribution |
| Linux | `./deck` | Python 3.11+ and OpenSSH client 9+ |

Clone this repository or unpack the source ZIP. The controller needs `ssh`,
`scp`, `ssh-keygen`, and `ssh-keyscan` on PATH. The Deck uses its stock desktop
tools, NetworkManager, OpenSSH, and Python. On Linux or WSL, use `chmod +x deck`
if your extractor dropped the executable bit. On Windows, you can also run
`python.exe .\deck` with the same arguments.

1. Connect both devices to the same trusted LAN. In the Deck's Desktop Mode,
   find its IPv4 address in the network settings. The examples use
   `192.168.1.20` for the Deck, `192.168.1.10` for the computer, and
   `192.168.1.0/24` for their network. Substitute your own values. In PowerShell,
   use `.\deck.ps1` in place of `./deck` throughout this guide.
2. On the computer, create a profile and generate the Deck installer.

   ```sh
   ./deck profile init default --ip 192.168.1.20 --lan 192.168.1.0/24
   ./deck bootstrap --pc 192.168.1.10 --output deck-install.sh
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

For local delivery, `./deck serve --pc 192.168.1.10` gives you a one-time
download command to run in Konsole on the Deck. Compare the SHA-256 before
running the downloaded installer. The server expires after five minutes and
must bind to a LAN address owned by the controller. With default WSL 2 NAT,
use the manual transfer above.

## Use RemoteDeck with your agent

Open the repository in your coding agent on the **computer**. Point it to the
[agent guide](AGENTS.md), then name the profile, the game or path, and the
outcome you want. The agent runs RemoteDeck from its terminal. Confirm pairing
on the Deck yourself. After setup, you can start with a request like this:

> Use the default profile. Find Cyberpunk 2077, tell me the installed build and
> Proton prefix, and inspect the mod ZIP in my downloads. Show me which files it
> would replace. Stop after the preview.

You can also ask an agent to create a recipe or package a plugin for your own
workflow. The examples below show the commands the agent can use and what
you should expect to see.

## Daily workflows

The examples use Cyberpunk 2077's Steam AppID `1091500`. Use `./deck games`
and `./deck game "Game name"` to look up other installed Steam games and builds.

### Diagnose a game that stopped launching

Check that the Deck is reachable, then identify the installed build and its
Proton prefix. If the game already produced a Proton log, inspect its final
120 lines. If you need to generate a log, launch the game with
`PROTON_LOG=1 %command%` in its Steam Launch Options and reproduce the problem.

```sh
./deck doctor
./deck game 1091500
./deck logs 1091500 --lines 120
```

Use `./deck proton` to list installed Proton tools and known prefixes.
Use `./deck status` for SteamOS, session mode, storage, and battery details.

### Preview, install, and undo a mod

Use an unpacked overlay folder or a ZIP laid out relative to the game's install
folder. Replace `BUILD_ID` with the value from `game` and supply the real mod
version and source URL. First run the command in preview mode.

```sh
./deck game 1091500
./deck mods 1091500 ./downloads/my-mod.zip --build BUILD_ID --version 1.2.0 --source https://example.com/my-mod
```

Review the listed paths and confirm the mod supports that version of the game.
Close the game and repeat the same command with `--apply`. Save the transaction
ID, then launch the game and check the result. If you need to undo the change,
close the game again and use the transaction ID from the install or `history`.

```sh
./deck history
./deck rollback TRANSACTION_ID
```

### Back up or move a save or configuration file

Replace the example remote path with a file or directory you have located on
the Deck. Close the game or application that writes it before taking the copy.

```sh
./deck ls /home/deck
./deck pull /home/deck/Documents/game-config.ini ./game-config-copy.ini
./deck backup /home/deck/Documents/game-config.ini --to ./game-config-snapshot.ini
```

`pull` makes a verified copy at a new local path. `backup` records a snapshot on
the Deck, and `--to` also downloads a verified local copy. Restore a Deck-side
snapshot with `./deck restore BACKUP_ID`. To put an edited file back, use
`push` with the exact destination and keep the transaction ID in case you need
to undo the write.

```sh
./deck push ./game-config-copy.ini /home/deck/Documents/game-config.ini
```

Directory pushes overlay files into an existing destination. Transfers copy
regular files, skip empty directories, and reject symbolic links.

### Inspect the screen and send a focused input

Capture a frame and open it before sending input. If the intended game is
focused and the screen shows the prompt you want to confirm, send one key,
then capture again.

```sh
./deck screen
./deck key 1091500 Return
./deck screen
```

The command prints the path to the screenshot. By default it updates
`screen.png` in the active profile. For separate captures, provide fresh
filenames, such as `./deck screen before.png` and `./deck screen after.png`.
Use `click APPID X Y` for a coordinate in the focused app or `769` as the app ID
when the Gaming Mode Steam UI has focus. Screen capture uses Gamescope in
Gaming Mode and Spectacle in Desktop Mode. Desktop input requires X11.

### Verify the connection after setup

Run `./deck smoke` to check upload, download, checksum verification, and
rollback with temporary files in the Deck user's cache.

## Extend it for your setup

### Save a recipe for commands you already use

Put this example in your profile's `profile.toml`. It checks the connection and
collects Steam library details for a game you want to troubleshoot.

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

For your own use case, ask your agent to package a Python script and a
`plugin.toml`. For example, a plugin could collect several games' build IDs and
available logs into a local report, or generate a list of files to back up
before testing a mod. The agent can write it in a separate folder and give you
a ZIP to install. Review the plugin before enabling it. Plugins run on the
computer with your user permissions. See the
[plugin API and recipe guide](docs/extensions.md) for the package format and
how a plugin calls RemoteDeck.

## Access and recovery

An authorized SSH key provides access to the Deck user's files and processes.
Keep the private controller key private and use RemoteDeck on a trusted LAN.
The listener is restricted to the configured LAN and NetworkManager profile.
Avoid exposing either the SSH listener or the installer server to the internet.
If the Deck gets a new IP, use `./deck --ip NEW_IP doctor`. Always verify
changed host keys on the physical device.

Routine operations run as `deck`. For system maintenance that needs administrator
privileges, the owner runs the command locally in Konsole. The
[configuration and recovery guide](docs/configuration.md) covers profile
locations, transaction history, and how to stop or remove access.

[MIT licensed](LICENSE). RemoteDeck is an independent project.
