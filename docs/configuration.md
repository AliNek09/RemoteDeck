# Configuration and recovery

A named controller profile is selected with `--profile NAME` before the
command. Its directory lives under `%LOCALAPPDATA%\SteamDeckBridge\profiles`
on Windows, or under `${XDG_CONFIG_HOME:-~/.config}/steam-deck-bridge/profiles`
on Linux and WSL. Keep WSL private keys on its Linux filesystem. Windows
OpenSSH checks key access permissions using Windows ACLs. RemoteDeck keeps
the original profile paths so existing installations can keep their keys
and settings after the project rename.

A minimal `profile.toml` looks like this.

```toml
ip = "192.168.1.20"
lan = "192.168.1.0/24"
port = 2022
allow_exec = false
# steam_log = "/absolute/path/to/Steam/logs/remote_connections.txt"
```

A manual `--ip` takes precedence over a recent entry in the optional Steam log
that is newer than the last successful connection, then the last successful
address, then the initial `ip` in the profile. PC and
Deck must use distinct addresses in the configured private IPv4 LAN. A port
change requires a matching Deck-side installation.

Set `allow_exec = true` only if you need raw commands as the Deck user.
Invoke them with `deck exec -- PROGRAM ARG...`. Supply `bash -lc` explicitly
if a shell expression is necessary. The setting is a CLI safeguard against
accidental use. It does not limit what the SSH key or a trusted plugin can do.

## Import an earlier checkout

From the earlier checkout, run
`./deck profile import-legacy home --ip DECK_IP --lan PRIVATE_CIDR`. It copies
the existing WSL identity and pin to the new profile without changing the
Deck service or its history. Verify with `./deck --profile home doctor`.
A checkout with the original `.local` pin and address can still use those
files when no named default profile exists. Transfer private keys between
operating systems only through a trusted local channel and protect each copy.

## Find a paired Deck after an address change

Run `./deck --profile home locate` when the saved IP no longer responds. The
command checks only the configured private LAN and SSH port, matches the
existing pinned host key, and saves the address after authenticating as
`deck`. The pin is never replaced. On a network larger than 1024 addresses,
specify a smaller CIDR within the profile LAN with `--subnet CIDR`.

Wake the Deck and connect it to the trusted network before searching. Run
`doctor` when the command finds a match.

## Mod and transfer recovery

The Deck-side transaction directory is `~/.local/state/codex-deck`.
Check `history` after a failed write. A transaction in `pending` can be
rolled back with its ID. Rollback stops if current file hashes conflict with
the recorded before/after states. Resolve conflicts before retrying.
A transfer interrupted before the journal was created may leave staging
data in its transaction directory. The CLI prints the ID before uploading.
Raw commands and plugin side effects do not automatically enter this journal.

## Stop and remove access

Run the following on the Deck as its normal user.

- Stop and disable autostart with `systemctl --user disable --now codex-deck.service`.
- Restart and enable autostart with `systemctl --user enable --now codex-deck.service`.
- Remove the service and its SSH material with `bash ~/.config/codex-deck/remove`.
  Game files and transaction history remain on the Deck.

The bootstrap refuses to overwrite an existing installation. If you perform
a fresh reinstall, it generates a new Deck host key. Check the new fingerprint
on the physical Deck before archiving the old controller pin and pairing again.
Sleep, network isolation, and a change of Steam session can interrupt connections.
