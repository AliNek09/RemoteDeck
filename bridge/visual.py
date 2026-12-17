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
