"""Controller-side observation storage and focused actions."""

import hashlib
import json
import re
import subprocess
import time
import uuid
from pathlib import Path
import shutil


def focus(dev):
    return dev.rpc("focus")


def screen(dev, output=None):
    _, data = dev.exchange("observe")
    path = Path(output) if output else dev.state / "screen.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb" if output else "wb") as stream:
        stream.write(data)
    return str(path)


def store(dev, result, data, ocr=False):
    ident = uuid.uuid4().hex
    parent = dev.state / "observations-v2"
    root = parent / ident
    root.mkdir(parents=True, mode=0o700)
    path = root / "screen.png"
    path.write_bytes(data)
    result.update(
        id=ident,
        screen=str(path),
        timestamp=time.time(),
        sha256=hashlib.sha256(data).hexdigest(),
    )
    if ocr:
        try:
            result["ocr"] = subprocess.check_output(
                ["tesseract", str(path), "stdout"], text=True, timeout=30
            )
        except (OSError, subprocess.SubprocessError):
            result["ocr"] = None
    (root / "metadata.json").write_text(json.dumps(result), encoding="utf-8")
    total = 0
    for item in sorted(parent.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if item.is_symlink() or not re.fullmatch(r"[a-f0-9]{32}", item.name):
            continue
        image = item / "screen.png"
        if image.is_file() and (item / "metadata.json").is_file():
            total += image.stat().st_size
            if total > 64 * 1024 * 1024 and item != root:
                shutil.rmtree(item)
    return result


def observe(dev, ocr=False):
    result, data = dev.exchange("observe")
    return store(dev, result, data, ocr)


def previous(dev, ident):
    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        raise ValueError("Invalid observation ID")
    return json.loads(
        (dev.state / "observations-v2" / ident / "metadata.json").read_text()
    )


def send(dev, app, key=None, point=None):
    if key:
        if not re.fullmatch(r"[A-Za-z0-9_+]+", key):
            raise ValueError("Invalid key")
        argv = ["key", "--delay", "80", key]
    elif point and all(0 <= i < 16384 for i in point):
        argv = ["mousemove", *map(str, point), "click", "1"]
    else:
        raise ValueError("Invalid input")
    return dev.rpc("input", appid=app, argv=argv)


def act(dev, a):
    old = previous(dev, a.snapshot) if a.snapshot else None
    if old and (not old["coherent"] or time.time() - old["timestamp"] > 120):
        raise ValueError("Observation stale; capture again")
    release = None
    if a.cmd in ("click", "drag"):
        if old is None:
            old = observe(dev)
        coords = a.point if a.cmd == "click" else a.points
        if not all(
            0 <= n < old["width" if i % 2 == 0 else "height"]
            for i, n in enumerate(coords)
        ):
            raise ValueError("Coordinates outside observed screen")
        if a.cmd == "click":
            argv = ["mousemove", *map(str, coords), "click", "1"]
        else:
            x, y, x2, y2 = map(str, coords)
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
                "mouseup",
                "1",
            ]
            release = ["mouseup", "1"]
    elif a.cmd == "key":
        if not re.fullmatch(r"[A-Za-z0-9_+]+", a.key) or not 0 <= a.hold_ms <= 5000:
            raise ValueError("Invalid key")
        if a.hold_ms:
            argv = ["keydown", a.key, "sleep", str(a.hold_ms / 1000), "keyup", a.key]
            release = ["keyup", a.key]
        else:
            argv = ["key", "--delay", "80", a.key]
    elif a.cmd == "type":
        if len(a.text) > 512 or any(ord(c) < 32 for c in a.text):
            raise ValueError("Expected short single-line text")
        argv = (
            ["paste", a.text]
            if a.mode == "paste"
            else ["type", "--clearmodifiers", "--", a.text]
        )
    else:
        argv = ["click", "--repeat", str(a.steps), "4" if a.direction == "up" else "5"]
    result, data = dev.exchange(
        "input",
        appid=a.appid,
        argv=argv,
        expected=old,
        screenshot=a.observe,
        release=release,
    )
    return store(dev, result, data) if data else result


def wait_visual(dev, appid, changed, timeout, region=None):
    if appid:
        return dev.rpc("wait_focus", appid=appid, timeout=timeout)
    old = previous(dev, changed)
    try:
        from PIL import Image, ImageChops
        import io
    except ImportError as error:
        raise ValueError(
            "Image comparison requires Pillow on the controller"
        ) from error
    with Image.open(old["screen"]) as initial:
        baseline = initial.convert("RGB")
        if region:
            x, y, w, h = region
            if (
                min(x, y) < 0
                or min(w, h) <= 0
                or x + w > baseline.width
                or y + h > baseline.height
            ):
                raise ValueError("Region outside observation")
            baseline = baseline.crop((x, y, x + w, y + h))
        baseline.thumbnail((320, 180))
    deadline = time.monotonic() + timeout
    while True:
        result, data = dev.exchange("observe")
        with Image.open(io.BytesIO(data)) as current:
            frame = current.convert("RGB")
            if region:
                frame = frame.crop((x, y, x + w, y + h))
            frame.thumbnail((320, 180))
        if frame.size != baseline.size:
            different = True
        else:
            histogram = ImageChops.difference(frame, baseline).convert("L").histogram()
            different = sum(histogram[16:]) / (frame.width * frame.height) >= 0.02
        if different or time.monotonic() >= deadline:
            if not different:
                result["timed_out"] = True
            return store(dev, result, data)
        time.sleep(1)
