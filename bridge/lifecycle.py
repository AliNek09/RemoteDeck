"""Game lifecycle using the active Steam client."""

from .visual import observe, focus


def game_status(dev, appid):
    if not appid.isdecimal():
        raise ValueError("Expected Steam AppID")
    return dev.rpc("game_status", appid=appid)


def wait_game(dev, appid, target, timeout):
    return dev.rpc("wait_game", appid=appid, target=target, timeout=timeout)


def launch(dev, appid, timeout):
    dev.rpc("launch_game", appid=appid)
    return wait_game(dev, appid, "running", timeout)


def stop(dev, appid, apply, timeout):
    result = game_status(dev, appid)
    if not apply or result["state"] != "running":
        return {**result, "applied": False}
    target = focus(dev)
    if target["appid"] != appid or not target["window"]:
        raise ValueError("Focus the game before closing it")
    dev.rpc(
        "input",
        appid=appid,
        argv=["key", "Alt+F4"]
        if target["backend"] == "gamescope"
        else ["windowquit", target["window"]],
        expected=target,
    )
    result = wait_game(dev, appid, "not_running", timeout)
    if result.get("timed_out"):
        result["observation"] = observe(dev)
    return result
