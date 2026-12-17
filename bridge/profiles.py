"""Controller-side configuration. Profiles are independent of the checkout."""

import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tomllib

ROOT = Path(__file__).resolve().parents[1]
LEGACY = ROOT / ".local"
PRIVATE = tuple(
    map(ipaddress.IPv4Network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
)


def base():
    if os.name == "nt":
        return (
            Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData/Local"))
            / "SteamDeckBridge"
        )
    return (
        Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        / "steam-deck-bridge"
    )


def slug(value):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", value):
        raise ValueError("Use a lowercase name with letters, digits and hyphens")
    return value


def network(value):
    net = ipaddress.IPv4Network(value)
    if net.prefixlen > 30 or not any(net.subnet_of(item) for item in PRIVATE):
        raise ValueError("Use a private IPv4 LAN CIDR with at least two usable hosts")
    return net


def address(value, net):
    ip = ipaddress.IPv4Address(value)
    if ip not in net or ip in (net.network_address, net.broadcast_address):
        raise ValueError(f"Address {ip} is not a usable host in {net}")
    return str(ip)


def directory(name):
    return base() / "profiles" / slug(name)


def profile(name):
    state = directory(name)
    config = state / "profile.toml"
    if (
        name == "default"
        and not config.is_file()
        and (LEGACY / "known_hosts").is_file()
    ):
        ip = ipaddress.IPv4Address((LEGACY / "address").read_text().strip())
        return LEGACY, dict(
            ip=str(ip),
            lan=str(ipaddress.IPv4Network(f"{ip}/24", strict=False)),
            port=2022,
            allow_exec=True,
            legacy=True,
        )
    with config.open("rb") as source:
        settings = tomllib.load(source)
    return state, settings


def initialize(name, ip, lan, port, legacy=False):
    ip = address(ip, network(lan))
    if not 1024 <= port <= 65535:
        raise ValueError("Port must be in 1024..65535")
    state = directory(name)
    state.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    state.mkdir(mode=0o700)
    try:
        if legacy:
            from .connect import KEY
            import shutil

            for source, target in (
                (KEY, "identity"),
                (KEY.with_suffix(".pub"), "identity.pub"),
                (LEGACY / "known_hosts", "known_hosts"),
            ):
                destination = state / target
                shutil.copyfile(source, destination)
                if os.name != "nt":
                    destination.chmod(0o600)
        else:
            subprocess.run(
                [
                    "ssh-keygen",
                    "-q",
                    "-t",
                    "ed25519",
                    "-N",
                    "",
                    "-f",
                    str(state / "identity"),
                ],
                check=True,
            )
        (state / "profile.toml").write_text(
            f"ip = {json.dumps(ip)}\nlan = {json.dumps(lan)}\nport = {port}\n"
            f"allow_exec = {'true' if legacy else 'false'}\n",
            encoding="utf-8",
        )
    except BaseException:
        import shutil

        shutil.rmtree(state)
        raise
    return {"profile": name, "config": str(state / "profile.toml")}


def launcher():
    return [sys.executable, str(ROOT / "deck")]
