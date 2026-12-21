"""Capture Gamescope's composed image, not Xwayland's empty buffer."""

from pathlib import Path
import re

CAPTURE = r"""
set -eu
tmp=$(mktemp -d)
trap 'rm -f -- "$tmp/frame.png"; rmdir "$tmp"' EXIT
if systemctl --user is-active --quiet gamescope-session.target; then
    gamescopectl screenshot "$tmp/frame.png" 3 >/dev/null
else
    export DISPLAY=:0 DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
    if [[ -S $XDG_RUNTIME_DIR/wayland-0 ]]; then export WAYLAND_DISPLAY=wayland-0; fi
    timeout 8 spectacle -b -n -f -o "$tmp/frame.png" >/dev/null
fi
python3 - "$tmp/frame.png" <<'PY'
import sys,time,pathlib
p=pathlib.Path(sys.argv[1])
for i in range(100):
    if p.exists():
        data=p.read_bytes()
        if data.endswith(b"IEND\xaeB\x60\x82"):
            sys.stdout.buffer.write(data)
            break
    time.sleep(.04)
else:
    sys.exit("Timed out waiting for screenshot")
PY
"""

INPUT = r"""
set -eu
expected=$1
shift
if systemctl --user is-active --quiet gamescope-session.target; then
    app=$(DISPLAY=:0 xprop -root GAMESCOPE_FOCUSED_APP | awk '{print $NF}')
    [[ $app == "$expected" ]] || { echo "Focus changed: $app" >&2; exit 2; }
    if [[ $app == 769 ]]; then
        export DISPLAY=:0
    else
        export DISPLAY=:1
        id=$(xdotool getactivewindow)
        xprop -id "$id" WM_CLASS | grep -Fq "\"steam_app_$app\"" || { echo "Unexpected active window" >&2; exit 2; }
    fi
else
    [[ $expected == desktop ]] || exit 2
    if systemctl --user show-environment | grep -qx 'XDG_SESSION_TYPE=wayland'; then
        echo 'Desktop input requires X11' >&2
        exit 2
    fi
    export DISPLAY=:0
fi
exec xdotool "$@"
"""


def screen(dev, output=None):
    data = dev.run(["bash", "-c", CAPTURE], capture=True)
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or not data.endswith(
        b"IEND\xaeB\x60\x82"
    ):
        raise ValueError("Invalid screenshot")
    path = Path(output) if output else dev.state / "screen.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    if output:
        with path.open("xb") as f:
            f.write(data)
    else:
        path.write_bytes(data)
    return str(path)


def send(dev, app, key=None, point=None):
    if not re.fullmatch(r"\d+|desktop", app):
        raise ValueError("Specify the focused Steam AppID, 769 for Steam or desktop")
    if key:
        if not re.fullmatch(r"[A-Za-z0-9_+]+", key):
            raise ValueError("One X11 key combination only")
        argv = ["key", "--delay", "80", key]
    elif point and all(0 <= i < 16384 for i in point):
        argv = ["mousemove", *map(str, point), "sleep", "0.15", "click", "1"]
    else:
        raise ValueError("Invalid input")
    dev.run(["bash", "-c", INPUT, "deck", app, *argv])


def focus(dev):
    import json

    script = r"""
import json, subprocess, os
def run(*args):
    return subprocess.run(args, capture_output=True, text=True).stdout.strip()
gaming = subprocess.run(["systemctl","--user","is-active","--quiet","gamescope-session.target"]).returncode == 0
os.environ["DISPLAY"] = ":0"
app = run("xprop","-root","GAMESCOPE_FOCUSED_APP").split() if gaming else []
session = run("systemctl","--user","show-environment")
print(json.dumps({"mode": "gaming" if gaming else "desktop", "appid": app[-1] if app and app[-1].isdigit() else None, "window": run("xdotool","getactivewindow"), "backend": "gamescope" if gaming else ("wayland" if "XDG_SESSION_TYPE=wayland" in session else "x11")}))
"""
    return json.loads(dev.run(["python3", "-c", script], capture=True))


def observe(dev, ocr=False):
    import hashlib
    import json
    import struct
    import subprocess
    import time
    import uuid

    before = focus(dev)
    ident = uuid.uuid4().hex
    root = dev.state / "observations" / ident
    root.mkdir(parents=True, mode=0o700)
    path = Path(screen(dev, root / "screen.png"))
    after = focus(dev)
    data = path.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    result = {
        **after,
        "id": ident,
        "screen": str(path),
        "width": width,
        "height": height,
        "timestamp": time.time(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "coherent": before == after,
    }
    if ocr:
        try:
            result["ocr"] = subprocess.check_output(
                ["tesseract", str(path), "stdout"], text=True, timeout=30
            )
        except (OSError, subprocess.SubprocessError):
            result["ocr"] = None
    (root / "metadata.json").write_text(json.dumps(result), encoding="utf-8")
    return result


def previous(dev, ident):
    import json

    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        raise ValueError("Invalid snapshot ID")
    return json.loads(
        (dev.state / "observations" / ident / "metadata.json").read_text()
    )


def act(dev, a):
    import time

    old = previous(dev, a.snapshot) if a.snapshot else None
    if old:
        current = focus(dev)
        if (
            not old["coherent"]
            or time.time() - old["timestamp"] > 120
            or any(current[k] != old[k] for k in ("mode", "appid", "window", "backend"))
        ):
            raise ValueError("Observation stale; capture a new screen")
    if a.cmd == "click":
        if old and not (
            0 <= a.point[0] < old["width"] and 0 <= a.point[1] < old["height"]
        ):
            raise ValueError("Click outside observed screen")
        send(dev, a.appid, point=a.point)
    elif a.cmd == "key" and not a.hold_ms:
        send(dev, a.appid, key=a.key)
    else:
        if not re.fullmatch(r"\d+|desktop", a.appid):
            raise ValueError("Invalid AppID")
        if a.cmd == "key":
            if not re.fullmatch(r"[A-Za-z0-9_+]+", a.key) or not 0 < a.hold_ms <= 5000:
                raise ValueError("Invalid held key")
            # Xdotool releases the key in the same bounded command.
            argv = ["keydown", a.key, "sleep", str(a.hold_ms / 1000), "keyup", a.key]
        elif a.cmd == "type":
            if len(a.text) > 512 or any(ord(c) < 32 for c in a.text):
                raise ValueError("Expected short single-line text")
            argv = ["type", "--clearmodifiers", "--", a.text]
        elif a.cmd == "scroll":
            argv = [
                "click",
                "--repeat",
                str(a.steps),
                "4" if a.direction == "up" else "5",
            ]
        else:
            if not old or not all(
                0 <= n < (old["width"] if i % 2 == 0 else old["height"])
                for i, n in enumerate(a.points)
            ):
                raise ValueError(
                    "Drag requires a valid observation and screen coordinates"
                )
            x, y, x2, y2 = map(str, a.points)
            argv = [
                "mousemove",
                x,
                y,
                "mousedown",
                "1",
                "sleep",
                ".15",
                "mousemove",
                x2,
                y2,
                "sleep",
                ".15",
                "mouseup",
                "1",
            ]
        dev.run(["bash", "-c", INPUT, "deck", a.appid, *argv])
    return observe(dev) if a.observe else None


def wait_visual(dev, appid, changed, timeout):
    import time

    old = previous(dev, changed) if changed else None
    deadline = time.monotonic() + timeout
    while True:
        state = observe(dev) if old else focus(dev)
        if (old and state["sha256"] != old["sha256"]) or (
            appid and state["appid"] == appid
        ):
            return state
        if time.monotonic() >= deadline:
            return {**state, "timed_out": True}
        time.sleep(1)
