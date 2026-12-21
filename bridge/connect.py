"""Pinned OpenSSH transport for one Steam Deck on the home LAN."""

import base64
import hashlib
import hmac
import os
from pathlib import Path
import re
import shlex
import subprocess
import tempfile
import time
from datetime import datetime

from .profiles import ROOT as ROOT, LEGACY as LOCAL, address, network

KEY = Path.home() / ".ssh/codex_steamdeck_ed25519"
PORT = 2022
ALIAS = "codex-steamdeck"
PATTERN = re.compile(
    r"^\[([\d :-]+)\] Received broadcast message from client \S+ \(steamdeck\): ([\d.]+):27036\s*$",
    re.I,
)


def latest(log, net, since=0):
    if not log.is_file():
        return None
    with log.open("rb") as stream:
        stream.seek(max(0, os.fstat(stream.fileno()).st_size - 1024 * 1024))
        lines = stream.read().decode(errors="replace").splitlines()
    for line in reversed(lines):
        match = PATTERN.match(line)
        if match:
            try:
                seen = datetime.fromisoformat(match[1]).timestamp()
                if seen >= since and -60 <= time.time() - seen <= 900:
                    return address(match[2], net)
            except ValueError:
                continue
    return None


def discover(manual, state, settings):
    net = network(settings["lan"])
    if manual:
        return address(manual, net)
    cached = state / "address"
    if settings.get("steam_log"):
        since = cached.stat().st_mtime if cached.is_file() else 0
        found = latest(Path(settings["steam_log"]).expanduser(), net, since)
        if found:
            return found
    return address(
        cached.read_text().strip() if cached.is_file() else settings["ip"], net
    )


def fingerprint(key):
    return "SHA256:" + base64.b64encode(
        hashlib.sha256(base64.b64decode(key, validate=True)).digest()
    ).decode().rstrip("=")


def locate(state, settings, key, subnet=None):
    """Recover the address of an already-paired Deck on its private LAN."""
    configured = network(settings["lan"])
    target = network(subnet) if subnet else configured
    if not target.subnet_of(configured) or target.num_addresses > 1024:
        raise ValueError(
            "Choose a subnet within the profile LAN with at most 1024 addresses"
        )
    pin = state / "known_hosts"
    if not pin.is_file():
        raise ValueError("Pair the Deck before searching for its address")
    fields = pin.read_text(encoding="ascii").split()
    if len(fields) != 3 or fields[:2] != [ALIAS, "ssh-ed25519"]:
        raise ValueError("Invalid host key pin")
    expected = fields[2]
    seen = fingerprint(expected)
    port = int(settings.get("port", PORT))
    if not 1024 <= port <= 65535:
        raise ValueError("Port must be in 1024..65535")

    hosts = [str(ip) for ip in target.hosts()]
    matches = set()
    for start in range(0, len(hosts), 128):
        batch = hosts[start : start + 128]
        scan = subprocess.run(
            ["ssh-keyscan", "-T", "2", "-p", str(port), "-t", "ed25519", "-f", "-"],
            input="\n".join(batch) + "\n",
            capture_output=True,
            text=True,
            timeout=20,
        )
        allowed = {f"[{ip}]:{port}": ip for ip in batch}
        for line in scan.stdout.splitlines():
            parts = line.split()
            if (
                len(parts) == 3
                and parts[1] == "ssh-ed25519"
                and parts[0] in allowed
                and hmac.compare_digest(parts[2], expected)
            ):
                matches.add(allowed[parts[0]])
    if not matches:
        raise ValueError(
            "Paired Deck not found. Check power, Wi-Fi and the selected subnet."
        )
    if len(matches) != 1:
        raise ValueError(
            "More than one address matches the pinned host key. Check the Deck locally."
        )
    device = Device(matches.pop(), key=key, state=state, port=port)
    if device.run(["id", "-un"], capture=True).strip() != b"deck":
        raise ValueError("Unexpected remote user")
    device.remember()
    return {"ip": device.ip, "port": port, "fingerprint": seen}


class Device:
    def __init__(self, ip, key=KEY, state=LOCAL, port=PORT, user="deck"):
        self.ip = ip
        self.key = key
        self.state = state
        self.pin = state / "known_hosts"
        self.port = int(port)
        if not 1024 <= self.port <= 65535:
            raise ValueError("Port must be in 1024..65535")
        self.host = f"{user}@{ip}"

    def candidate(self):
        scan = subprocess.run(
            ["ssh-keyscan", "-T", "4", "-p", str(self.port), "-t", "ed25519", self.ip],
            capture_output=True,
            text=True,
            timeout=10,
        )
        for line in scan.stdout.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[1] == "ssh-ed25519":
                return parts[2]
        raise ValueError(
            f"No SSH on {self.ip}:{self.port}. Check power, Wi-Fi and the codex-deck service."
        )

    def pair(self, expected):
        key = self.candidate()
        seen = fingerprint(key)
        if not hmac.compare_digest(seen, expected):
            raise ValueError(
                f"Host key mismatch. Compare with the Deck screen. Received {seen}"
            )
        entry = f"{ALIAS} ssh-ed25519 {key}\n"
        self.state.mkdir(parents=True, exist_ok=True)
        if self.pin.exists():
            if self.pin.read_text() != entry:
                raise ValueError(
                    "A different host key is pinned. Verify and archive the old pin before re-pairing."
                )
        else:
            with self.pin.open("x") as f:
                f.write(entry)
        self.run(["id", "-un"])
        self.remember()
        print("Steam Deck paired", self.ip, seen)

    def remember(self):
        with tempfile.NamedTemporaryFile(
            dir=self.state, mode="w", delete=False
        ) as file:
            path = Path(file.name)
            file.write(self.ip + "\n")
        try:
            path.replace(self.state / "address")
        finally:
            path.unlink(missing_ok=True)

    def options(self):
        if not self.pin.is_file():
            raise ValueError(
                "Pair using the SHA256 fingerprint shown on the Deck first."
            )
        if not self.key.is_file() or (
            os.name != "nt" and self.key.stat().st_mode & 0o077
        ):
            raise ValueError(f"Check the private key and its permissions: {self.key}")
        opts = ["-F", "none", "-i", str(self.key)]
        for option in (
            f"Port={self.port}",
            f"HostKeyAlias={ALIAS}",
            f'UserKnownHostsFile="{self.pin.absolute().as_posix().replace("%", "%%")}"',
            "GlobalKnownHostsFile=none",
            "StrictHostKeyChecking=yes",
            "UpdateHostKeys=no",
            "HostKeyAlgorithms=ssh-ed25519",
            "IdentitiesOnly=yes",
            "IdentityAgent=none",
            "BatchMode=yes",
            "ConnectTimeout=5",
            "ServerAliveInterval=10",
            "ServerAliveCountMax=3",
            "ClearAllForwardings=yes",
            "ForwardAgent=no",
            "PreferredAuthentications=publickey",
        ):
            opts.extend(["-o", option])
        return opts

    def run(self, argv, data=None, capture=False):
        if not argv:
            raise ValueError("No command supplied")
        command = 'export XDG_RUNTIME_DIR="/run/user/$(id -u)" && ' + shlex.join(argv)
        result = subprocess.run(
            ["ssh", *self.options(), "-T", self.host, command],
            input=data,
            stdout=subprocess.PIPE if capture else None,
        )
        if result.returncode:
            raise SystemExit(result.returncode)
        return result.stdout

    def exchange(self, method, **kwargs):
        from .session import Session

        if not hasattr(self, "_session"):
            self._session = Session(self)
        result = self._session.call(method, kwargs)
        if (
            not (self.state / "address").exists()
            or (self.state / "address").read_text().strip() != self.ip
        ):
            self.remember()
        return result

    def rpc(self, action, **kwargs):
        result, _ = self.exchange(action, **kwargs)
        return result

    def close(self):
        if hasattr(self, "_session"):
            self._session.close()

    def transfer(self, local, remote, pull=False):
        """Copy a single bundle over SFTP using simple local and remote names."""
        path = Path(local).absolute()
        target = f"{self.host}:{remote}"
        source, destination = (target, path.name) if pull else (path.name, target)
        subprocess.run(
            ["scp", *self.options(), "--", source, destination],
            cwd=path.parent,
            check=True,
        )

    def transfer_batch(self, items, *, pull=False):
        """Transfer regular files through one SFTP subprocess."""

        def quote(path):
            value = str(path)
            if any(ord(c) < 32 for c in value):
                raise ValueError("Control character in transfer path")
            return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

        lines = []
        for local, remote in items:
            local = Path(local).absolute().as_posix()
            source, target = (remote, local) if pull else (local, remote)
            lines.append(
                ("get " if pull else "put ") + quote(source) + " " + quote(target)
            )
        subprocess.run(
            ["sftp", *self.options(), "-b", "-", self.host],
            input=("\n".join(lines) + "\n").encode(),
            stdout=subprocess.DEVNULL,
            check=True,
        )

    def upload_batch(self, items):
        self.transfer_batch(items)

    def download_batch(self, items):
        self.transfer_batch(items, pull=True)
