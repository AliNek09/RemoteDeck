#!/usr/bin/env bash
# Steam Deck Bridge. Run as deck in Desktop Mode.
set -euo pipefail
umask 077
export LC_ALL=C
die() { echo "ERROR: $*" >&2; exit 1; }
[[ $(id -un) == deck && $HOME == /home/deck ]] || die "Run as deck on Steam Deck"
for c in ip ssh-keygen sshd nmcli systemctl awk sha256sum python3; do
    command -v "$c" >/dev/null || die "$c missing"
done
dir="$HOME/.config/codex-deck"
unit="$HOME/.config/systemd/user/codex-deck.service"
pc=@PC@
lan=@LAN@
port=@PORT@
[[ ! -L $dir && ! -L $unit && ! -L $(dirname "$unit") ]] || die "Unexpected symlink in install paths"
in_lan() {
    python3 -c 'import ipaddress,sys; n=ipaddress.IPv4Network(sys.argv[1]); a=ipaddress.IPv4Address(sys.argv[2]); sys.exit(a not in n or a in (n.network_address,n.broadcast_address))' "$lan" "$1"
}
key='restrict @KEY@'
route=$(ip -4 route get "$pc")
dev=$(awk '{for(i=1;i<NF;i++) if($i=="dev"){print $(i+1);exit}}' <<< "$route")
addr=$(awk '{for(i=1;i<NF;i++) if($i=="src"){print $(i+1);exit}}' <<< "$route")
[[ -n $addr && -n $dev ]] && in_lan "$addr" && [[ $addr != "$pc" ]] || die "Connect to your home Wi-Fi first"
uuid=$(nmcli -t -f UUID,DEVICE connection show --active | awk -F: -v dev="$dev" '$2==dev {print $1}')
[[ $uuid =~ ^[a-fA-F0-9-]{36}$ ]] || die "Cannot identify active network"
[[ ! -e $dir && ! -e $unit ]] || die "Bridge files already exist. Keep the current pairing or remove it locally before a fresh install."
mkdir -p "$(dirname "$unit")"
mkdir -m 700 "$dir"
unit_created=0
cleanup() {
    if (( unit_created )); then
        systemctl --user disable --now codex-deck.service >/dev/null 2>&1 || :
        rm -f -- "$unit"
        systemctl --user daemon-reload || :
    fi
    rm -f -- "$dir"/{owner,network,allowed,config,run,remove,host,host.pub}
    rmdir "$dir" || :
}
trap cleanup EXIT
trap 'exit 130' INT TERM
chmod 700 "$dir"
cd "$dir"
echo codex-deck-v1 > owner
echo "$uuid" > network
echo "$key" > allowed
if [[ ! -f host ]]; then ssh-keygen -q -t ed25519 -N '' -f host; fi
cat > config <<CFG
Port $port
AddressFamily inet
HostKey $dir/host
PidFile none
AllowUsers deck@$lan
AuthorizedKeysFile $dir/allowed
AuthenticationMethods publickey
PubkeyAuthentication yes
UsePAM no
PermitUserEnvironment no
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitEmptyPasswords no
PermitRootLogin no
DisableForwarding yes
PermitTTY no
PermitUserRC no
Subsystem sftp internal-sftp
CFG
sshd_bin=$(command -v sshd)
"$sshd_bin" -t -f "$dir/config" -o "ListenAddress=$addr"
cat > run <<'RUN'
#!/usr/bin/env bash
set -eu
export LC_ALL=C
dir="$HOME/.config/codex-deck"
uuid=$(cat "$dir/network")
child=
current=
stop() {
    if [[ -n $child ]]; then
        kill "$child" 2>/dev/null || :
        wait "$child" || :
        child=
    fi
    current=
}
trap stop EXIT
trap 'exit 0' TERM INT
home_address() {
    local device
    device=$(nmcli -t -f UUID,DEVICE connection show --active | awk -F: -v id="$uuid" '$1==id {print $2}')
    [[ -n $device ]] || return 1
    ip -o -4 addr show dev "$device" scope global | awk '{split($4,a,"/");print a[1];exit}'
}
exec 3< <(nmcli monitor)
while :; do
    addr=$(home_address || :)
    if [[ -z $addr ]] || ! python3 -c 'import ipaddress,sys; n=ipaddress.IPv4Network(sys.argv[1]); a=ipaddress.IPv4Address(sys.argv[2]); sys.exit(a not in n or a in (n.network_address,n.broadcast_address))' @LAN@ "$addr"; then
        addr=
    fi
    if [[ -n $child ]] && ! kill -0 "$child" 2>/dev/null; then
        wait "$child" || :
        exit 1
    fi
    if [[ $addr != "$current" ]]; then
        stop
        if [[ -n $addr ]]; then
            "$(command -v sshd)" -D -e -f "$dir/config" -o "ListenAddress=$addr" &
            child=$!
            current=$addr
        fi
    fi
    read -r -t 30 -u 3 _ || [[ $? -gt 128 ]] || exit 1
done
RUN
unit_created=1
cat > "$unit" <<'UNIT'
[Unit]
Description=Codex Steam Deck home SSH
[Service]
ExecStart=/usr/bin/bash %h/.config/codex-deck/run
Restart=on-failure
RestartSec=5s
NoNewPrivileges=yes
UMask=0077
[Install]
WantedBy=default.target
UNIT
cat > remove <<'REMOVE'
#!/usr/bin/env bash
set -eu
dir="$HOME/.config/codex-deck"
[[ $(cat "$dir/owner") == codex-deck-v1 ]] || exit 1
systemctl --user disable --now codex-deck.service
rm -f -- "$HOME/.config/systemd/user/codex-deck.service"
systemctl --user daemon-reload
cd "$dir"
rm -f -- allowed network config run host host.pub owner remove
rmdir "$dir"
REMOVE
systemctl --user daemon-reload
systemctl --user enable codex-deck.service
systemctl --user restart codex-deck.service
sleep 2
if ! systemctl --user is-active --quiet codex-deck.service || ! (echo >/dev/tcp/"$addr"/"$port") 2>/dev/null; then
    journalctl --user -u codex-deck.service -n 12 --no-pager
    die "SSH did not start"
fi
trap - EXIT INT TERM
echo "Steam Deck Bridge ready: $addr port $port"
ssh-keygen -lf host.pub
echo "Stop: systemctl --user disable --now codex-deck"
echo "Remove: bash ~/.config/codex-deck/remove"
