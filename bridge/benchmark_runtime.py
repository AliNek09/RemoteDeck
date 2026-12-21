"""MangoHud control socket adapter, with an explicit start and stop."""

import re
import json
import socket
import struct
from pathlib import Path
from .worker import running, telemetry


def record(appid, run_id, seconds, cancelled=None):
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("Invalid benchmark ID")
    if not 5 <= seconds <= 600:
        raise ValueError("Duration out of range")
    pids = set(running(appid)["pids"])
    if not pids:
        raise ValueError("Launch the prepared game first")
    prefix = f"remotedeck-{run_id}-"
    names = [
        line.split()[-1]
        for line in Path("/proc/net/unix").read_text().splitlines()
        if line.split() and line.split()[-1].startswith("@" + prefix)
    ]
    candidates = [
        name
        for name in names
        if name[len(prefix) + 1 :].isdigit() and int(name[len(prefix) + 1 :]) in pids
    ]
    if len(candidates) != 1:
        raise ValueError(
            "MangoHud control socket missing or ambiguous; check prepared launch options"
        )
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as control:
        control.settimeout(5)
        control.connect("\0" + candidates[0][1:])
        pid, uid, _ = struct.unpack(
            "3i", control.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
        )
        if pid not in pids or uid != __import__("os").getuid():
            raise ValueError("MangoHud peer does not belong to the selected game")
        handshake = b""
        while b":MangoHudControlVersion=1;" not in handshake:
            block = control.recv(4096)
            if not block or len(handshake) > 8192:
                raise ValueError("Unsupported MangoHud control protocol")
            handshake += block
        root = Path.home() / ".cache/remotedeck-benchmarks" / run_id
        if not root.is_dir():
            raise ValueError("Prepare the benchmark first")
        marker = root / "recording"
        marker.touch(exist_ok=False)
        try:
            control.sendall(b":logging=1;")
            with (root / "samples.jsonl").open("x", encoding="utf-8") as stream:

                def sample(value):
                    stream.write(json.dumps(value) + "\n")
                    stream.flush()

                return telemetry(
                    seconds,
                    lambda: (
                        (root / "cancel").exists() or bool(cancelled and cancelled())
                    ),
                    sample,
                )
        finally:
            try:
                control.sendall(b":logging=0;")
            finally:
                marker.unlink(missing_ok=True)


def cancel(run_id):
    if not re.fullmatch(r"[a-f0-9]{32}", run_id):
        raise ValueError("Invalid benchmark ID")
    root = Path.home() / ".cache/remotedeck-benchmarks" / run_id
    if not (root / "recording").is_file():
        return {"cancelled": False, "reason": "No active recording"}
    (root / "cancel").touch()
    return {"cancelled": True}
