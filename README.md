# Steam Deck Bridge

Manage your own Steam Deck over a trusted local network from a terminal or a
coding agent such as Codex. Inspect installed games, transfer and back up files,
preview mod overlays, capture the screen and send input to a focused game.
Recipes and local plugins let you adapt it without editing the bridge.

## Requirements

| Controller | Launcher | Requirements |
| --- | --- | --- |
| Windows 11 | `.\deck.ps1` | PowerShell 7.4+, Python 3.11+ as `python.exe`, Windows OpenSSH client 9+ |
| WSL 2 | `./deck` | Python 3.11+ and Linux OpenSSH client 9+ in the distribution |
| Linux | `./deck` | Python 3.11+ and OpenSSH client 9+ |

The controller needs `ssh`, `scp`, `ssh-keygen` and `ssh-keyscan` on PATH.
The Deck uses its stock desktop tools, NetworkManager, OpenSSH and Python.
Unpack the distribution before running it. From Linux or WSL, run
`chmod +x deck` if the extractor dropped its executable bit. From PowerShell,
follow your normal execution policy for trusted local scripts. You can also use
`python.exe .\deck` with the same arguments. No Node.js or rsync is required.

## Pair your Deck

1. Put both devices on the same trusted LAN. In Desktop Mode, find the Deck's
   IPv4 address in the network settings. Substitute the addresses and subnet
   below for yours. In PowerShell, replace `./deck` with `.\deck.ps1`.
2. Create a profile and render the installer.

   ```sh
   ./deck profile init default --ip 192.168.1.20 --lan 192.168.1.0/24
   ./deck bootstrap --pc 192.168.1.10 --output deck-install.sh
   ```

3. Transfer `deck-install.sh` to the Deck (USB is sufficient). In the Deck's
   Konsole, run `sha256sum deck-install.sh` and compare the whole hash with the
   controller output. Once they match, run `bash deck-install.sh`. Read the
   SSH host-key fingerprint shown on the physical Deck.
4. Pair and verify the connection.

   ```sh
   ./deck pair SHA256:REPLACE_WITH_THE_FINGERPRINT_FROM_THE_DECK
   ./deck doctor
   ./deck games
   ```

As an alternative to USB, `./deck serve --pc 192.168.1.10` offers the installer
to the configured Deck address once for up to five minutes. Run its printed
`curl` command in Konsole and compare SHA-256 before running the download.
With WSL 2 default NAT, export the installer and transfer it manually. The
optional server needs a LAN address actually owned by the controller. It does
not change firewalls or WSL networking.

## Daily use

| Command after the launcher | Purpose |
| --- | --- |
| `doctor`, `status`, `games`, `game APPID`, `proton` | Connection, system and Steam library inspection |
| `ls /home/deck`, `logs APPID` | List files and read an existing Proton log |
| `pull /home/deck/file fresh-local-path` | Download to a new destination and verify hashes |
| `push local-file /home/deck/file` | Upload with a journal and backup of overwritten files |
| `backup /home/deck/file`, `restore ID` | Save and restore a Deck-side snapshot |
| `history`, `rollback ID` | Inspect transactions and undo a specific change |
| `mods APPID PATH --source URL --version VERSION --build BUILD_ID` | Preview a ZIP or directory overlay. Close the game and add `--apply` to install |
| `screen`, `key APPID Return`, `click APPID X Y` | Capture a frame and interact with a focused app |
| `smoke` | Verify transfer, editing and rollback in a unique Deck cache directory |

Directory push overlays files into an existing destination directory. Empty
directories and symbolic links are outside the transfer format. `backup --to`
also makes a verified controller download. Keep the source closed and quiescent
for both operations. Screenshot defaults to `screen.png` in the profile
directory. Gaming Mode uses Gamescope. Desktop capture uses Spectacle,
and Desktop input requires X11. Use `769` for the focused Gaming Mode Steam UI.

Open the project in Codex and use its [agent guide](AGENTS.md). See
[configuration and recovery](docs/configuration.md) and
[plugins and recipes](docs/extensions.md).

## Access and recovery

An authorized SSH key provides access to the Deck user's files and processes.
Keep the private controller key private. The Deck listener is limited to the
installed LAN and selected NetworkManager profile. Do not port-forward the
listener or expose the installer server to the internet. If the IP changes,
use `./deck --ip NEW_IP doctor`. Always verify changed host keys on the device.

Routine operations run as `deck`. If an unrelated OS maintenance task needs
administrator privileges, the owner runs it in Konsole on the Deck. The bridge
has no administrator request command.

MIT licensed. This is an independent project.
