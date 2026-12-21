# First-time setup for agents

Set up RemoteDeck from the controller computer. Finish when the intended Deck
is paired, `doctor` confirms the connection, and `games` reads its Steam
library. The owner handles the steps that require the physical Deck.

## 1. Check the controller and the network

- Use `./deck` on Linux or WSL 2, or `.\deck.ps1` in PowerShell 7.4+ on
  Windows. Check Python 3.11+, OpenSSH client 9+, and that `ssh`, `scp`,
  `ssh-keygen`, and `ssh-keyscan` are on PATH. Use the
  [platform requirements](../README.md#get-connected) to diagnose a missing
  dependency.
- Determine the computer's LAN IPv4 address and subnet. Obtain the Deck's
  current IPv4 address from its Desktop Mode network settings or ask the
  owner to read it there. In WSL 2 NAT, use the Windows computer's LAN address
  for `--pc` and plan to transfer the installer manually. The internal WSL
  address is usually on a different network.
- Check whether the intended profile already exists using the
  [profile locations](configuration.md#configuration-and-recovery). If the
  owner already paired this Deck, try `doctor` with that profile. If only
  the Deck-side installation exists, locate the matching controller profile
  with the owner before attempting a new install.

## 2. Prepare the installer on the computer

Use the actual LAN addresses and subnet. The commands below use a named
profile `home`. Keep the same profile name in every command. In PowerShell,
replace `./deck` with `.\deck.ps1`.

```sh
./deck profile init home --ip DECK_IP --lan LAN_CIDR
./deck --profile home bootstrap --pc PC_IP --output deck-install.sh
```

Generate the installer in a local working location and keep it out of commits.
The bootstrap embeds the controller's public key. The private key stays in
the controller profile. Save the SHA-256 printed by `bootstrap`.

## 3. Hand off the physical steps

Give the owner the exact installer path and expected SHA-256 in one message.
Ask them to transfer the file to the Deck, for example by USB, then run
`sha256sum deck-install.sh` in Konsole from the download directory. After
comparing the full hash, they run `bash deck-install.sh` and return the
`SHA256:…` SSH host-key fingerprint shown on the Deck. Use that fingerprint
for pairing. It is distinct from the installer's checksum.

Keep setup on the trusted LAN. The bootstrap runs as the `deck` user.
Leave administrator commands and password entry to the owner on the device.

## 4. Pair and verify

```sh
./deck --profile home pair SHA256:FINGERPRINT_FROM_THE_DECK_SCREEN
./deck --profile home doctor
./deck --profile home games
```

Check that `doctor` reports the expected Deck address and active service.
A successful `games` call is sufficient for a new setup, including on a
Deck with no games installed. If the owner requested a live file check,
run `./deck --profile home smoke` to test transfer and rollback in a
temporary Deck cache directory. Report the profile name and what you
verified. Continue with the requested task using that profile.

## If setup stops

- **Deck asleep or unreachable** — ask the owner to wake it and check the
  network. To find a changed address, use `./deck --profile home locate`.
  If the new IP is known, use `./deck --profile home --ip NEW_IP doctor`.
- **Host-key mismatch** — stop and compare the fingerprint with the physical
  Deck. Keep the existing pin until the owner verifies the change.
- **Installer reports an existing service** — check the matching controller
  profile first. Use the [recovery guide](configuration.md#stop-and-remove-access)
  if the owner wants to replace the installation.

## Runtime upgrades

RemoteDeck deploys its versioned user runtime on the first operation after pairing. Existing keys and profiles remain valid. Run `doctor` to verify the active runtime and connection.


## Optional browser workspace

On a controller with a paired profile, install `requirements-ui.txt` and
start `deck ui` using the platform launcher. The browser workspace can also
generate an installer and verify the owner's fingerprint during first-time
setup. Keep the startup URL and its bearer token private. Select the installed
agent and test a read-only status request before authorizing modifications.
See [browser setup](ui.md).
