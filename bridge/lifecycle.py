"""Game lifecycle using the active Steam client."""

import time

from .visual import observe, send


def game_status(dev, appid):
    if not appid.isdecimal():
        raise ValueError("Expected Steam AppID")
    return dev.rpc("running", appid=appid)


def wait_game(dev, appid, target, timeout):
    deadline = time.monotonic() + timeout
    while True:
        result = game_status(dev, appid)
        if result["state"] == target:
            return result
        if time.monotonic() >= deadline:
            return {**result, "timed_out": True}
        time.sleep(1)


def launch(dev, appid, timeout):
    matches = [
        g
        for g in dev.rpc("games", query=appid)["apps"]
        if g["appid"] == appid and g["installed"]
    ]
    if len(matches) != 1:
        raise ValueError("Expected one installed Steam game")
    if game_status(dev, appid)["state"] != "running":
        dev.run(
            [
                "bash",
                "-c",
                'pgrep -x steam >/dev/null && steam -applaunch "$1" >/dev/null 2>&1',
                "deck",
                appid,
            ]
        )
    return wait_game(dev, appid, "running", timeout)


def stop(dev, appid, apply, timeout):
    result = game_status(dev, appid)
    if not apply or result["state"] != "running":
        return {**result, "applied": False}
    send(dev, appid, key="Alt+F4")
    result = wait_game(dev, appid, "not_running", timeout)
    if result.get("timed_out"):
        result["observation"] = observe(dev)
    return result
