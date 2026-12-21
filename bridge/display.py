"""SteamOS display operations run in one remote session."""

import os
import re
import subprocess
import tempfile
import time
import struct
import shutil
from pathlib import Path


def command(args, display=None, timeout=12):
    env = os.environ.copy()
    if env.get("XDG_RUNTIME_DIR"):
        env.setdefault(
            "DBUS_SESSION_BUS_ADDRESS", "unix:path=" + env["XDG_RUNTIME_DIR"] + "/bus"
        )
        if Path(env["XDG_RUNTIME_DIR"], "wayland-0").is_socket():
            env.setdefault("WAYLAND_DISPLAY", "wayland-0")
    if display:
        env["DISPLAY"] = display
    return subprocess.run(
        args, env=env, capture_output=True, text=True, timeout=timeout
    )


def focus():
    gaming = (
        command(
            ["systemctl", "--user", "is-active", "--quiet", "gamescope-session.target"]
        ).returncode
        == 0
    )
    session = command(["systemctl", "--user", "show-environment"]).stdout
    env = dict(line.split("=", 1) for line in session.splitlines() if "=" in line)
    if gaming:
        for socket in sorted(Path("/tmp/.X11-unix").glob("X*")):
            display = ":" + socket.name[1:]
            property = command(
                ["xprop", "-root", "GAMESCOPE_FOCUSED_APP", "GAMESCOPE_FOCUSED_WINDOW"],
                display,
            ).stdout
            app = re.search(r"GAMESCOPE_FOCUSED_APP.*=\s*(\d+)", property)
            window = re.search(r"GAMESCOPE_FOCUSED_WINDOW.*=\s*(\d+)", property)
            if not app or not window:
                continue
            aid, wid = app.group(1), window.group(1)
            target = display
            if aid != "769":
                for candidate in sorted(Path("/tmp/.X11-unix").glob("X*")):
                    screen = ":" + candidate.name[1:]
                    active = command(
                        ["xdotool", "getactivewindow"], screen
                    ).stdout.strip()
                    if (
                        active.isdecimal()
                        and f'"steam_app_{aid}"'
                        in command(["xprop", "-id", active, "WM_CLASS"], screen).stdout
                    ):
                        target, wid = screen, active
                        break
                else:
                    target = None
            return {
                "mode": "gaming",
                "appid": aid,
                "window": wid,
                "backend": "gamescope",
                "display": target,
            }
        raise ValueError("Gamescope focus unavailable")
    display = env.get("DISPLAY")
    backend = "wayland" if env.get("XDG_SESSION_TYPE") == "wayland" else "x11"
    window = (
        command(["xdotool", "getactivewindow"], display).stdout.strip()
        if display and backend == "x11"
        else None
    )
    return {
        "mode": "desktop",
        "appid": None,
        "window": window,
        "backend": backend,
        "display": display,
    }


def capture(state):
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "screen.png"
        if state["mode"] == "gaming":
            args = ["gamescopectl", "screenshot", str(path), "3"]
        else:
            args = ["spectacle", "-b", "-n", "-f", "-o", str(path)]
        result = command(args, state["display"])
        if result.returncode:
            raise ValueError(result.stderr.strip() or "Screen capture failed")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if path.exists():
                data = path.read_bytes()
                if data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(
                    b"IEND\xaeB\x60\x82"
                ):
                    return data
            time.sleep(0.04)
        raise ValueError("Screen capture incomplete")


def geometry(state):
    if not state["display"]:
        return None
    value = command(["xdotool", "getdisplaygeometry"], state["display"]).stdout.split()
    return (
        [int(x) for x in value]
        if len(value) == 2 and all(x.isdecimal() for x in value)
        else None
    )


def observe():
    before = focus()
    data = capture(before)
    after = focus()
    width, height = struct.unpack("!II", data[16:24])
    return {
        **after,
        "width": width,
        "height": height,
        "coherent": before == after,
        "input_geometry": geometry(after),
    }, data


def action(appid, argv, expected=None, screenshot=False, release=None):
    state = focus()
    if state["backend"] == "wayland" or not state["display"]:
        raise ValueError("Input backend unavailable")
    if (state["appid"] or "desktop") != appid:
        raise ValueError("Focus changed")
    if expected and any(
        expected.get(k) != state[k]
        for k in ("mode", "appid", "window", "backend", "display")
    ):
        raise ValueError("Observation stale")
    if expected and argv[0] == "mousemove":
        current = geometry(state)
        if current != expected.get("input_geometry") or current != [
            expected.get("width"),
            expected.get("height"),
        ]:
            raise ValueError(
                "Coordinate mapping changed; capture a new observation or use keys"
            )
    try:
        if argv[0] == "paste":
            if not shutil.which("xclip"):
                raise ValueError(
                    "Clipboard provider unavailable; use --mode keys for deliberate key events"
                )
            env = os.environ.copy()
            env["DISPLAY"] = state["display"]
            subprocess.run(
                ["xclip", "-selection", "clipboard"],
                input=argv[1].encode(),
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True,
                timeout=5,
            )
            argv = ["key", "ctrl+v"]
        result = command(["xdotool", *argv], state["display"])
        if result.returncode:
            raise ValueError(result.stderr.strip() or "Input failed")
    finally:
        if release:
            command(["xdotool", *release], state["display"])
    return observe() if screenshot else ({"applied": True}, b"")


def wait_focus(appid, timeout):
    deadline = time.monotonic() + timeout
    while True:
        state = focus()
        if state["appid"] == appid:
            return state
        if time.monotonic() >= deadline:
            return {**state, "timed_out": True}
        time.sleep(0.5)
