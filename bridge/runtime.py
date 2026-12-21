"""User-space runtime. Launched over SSH and exits on EOF or inactivity."""

import select
import sys
import time
import subprocess
from . import worker
from .protocol import receive, send
from . import display, benchmark_runtime

from . import __version__ as VERSION

METHODS = {
    name: getattr(worker, name)
    for name in (
        "upload_plan",
        "overlay_snapshot",
        "download_plan",
        "status",
        "running",
        "save_scan",
        "save_backup",
        "save_export",
        "telemetry",
        "diagnostics",
        "games",
        "proton",
        "logs",
        "stage",
        "inventory",
        "bundle_in",
        "bundle_out",
        "discard",
        "change",
        "rollback",
        "history",
        "restore",
    )
}
MUTATIONS = {
    "upload_plan",
    "download_plan",
    "stage",
    "save_backup",
    "save_export",
    "change",
    "rollback",
    "restore",
    "bundle_in",
    "bundle_out",
    "discard",
}


def serve():
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    while select.select([inp], [], [], 30)[0]:
        try:
            request, body = receive(inp)
        except EOFError:
            return
        method = request.get("method")
        arguments = request.get("params", {})
        response = {"id": request.get("id")}
        payload = b""
        try:
            if method == "hello":
                result = {"version": VERSION, "protocol": 1}
            elif method == "doctor":

                def service(action):
                    return subprocess.run(
                        ["systemctl", "--user", action, "codex-deck"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    ).stdout.strip()

                result = {
                    "service": service("is-active"),
                    "autostart": service("is-enabled"),
                    "status": worker.status(),
                    "runtime": VERSION,
                }
            elif method == "launch_game":
                appid = arguments["appid"]
                with worker.lock():
                    matches = [
                        g
                        for g in worker.games(appid)["apps"]
                        if g["appid"] == appid and g["installed"]
                    ]
                    if len(matches) != 1:
                        raise ValueError("Expected one installed Steam game")
                    if worker.running(appid)["state"] == "not_running":
                        if subprocess.run(
                            ["pgrep", "-x", "steam"], capture_output=True
                        ).returncode:
                            raise ValueError("Steam is not running")
                        subprocess.Popen(
                            ["steam", "-applaunch", appid],
                            stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            start_new_session=True,
                        )
                result = {"appid": appid, "phase": "starting"}
            elif method == "observe":
                result, payload = display.observe()
            elif method == "focus":
                result = display.focus()
            elif method == "input":
                with worker.lock():
                    result, payload = display.action(**arguments)
            elif method == "benchmark_record":
                result = benchmark_runtime.record(
                    **arguments,
                    cancelled=lambda: bool(select.select([inp], [], [], 0)[0]),
                )
            elif method == "benchmark_cancel":
                result = benchmark_runtime.cancel(**arguments)
            elif method in ("game_status", "wait_game"):
                appid = arguments["appid"]
                deadline = time.monotonic() + arguments.get("timeout", 0)
                while True:
                    result = worker.running(appid)
                    try:
                        foreground = display.focus()["appid"] == appid
                    except ValueError:
                        foreground = None
                    result["phase"] = (
                        "exited"
                        if result["state"] == "not_running"
                        else "running"
                        if foreground
                        else "background"
                        if foreground is False
                        else "unknown"
                    )
                    if (
                        method == "game_status"
                        or result["state"] == arguments["target"]
                    ):
                        break
                    if time.monotonic() >= deadline:
                        result["timed_out"] = True
                        break
                    time.sleep(0.5)
            elif method == "wait_focus":
                result = display.wait_focus(**arguments)
            elif method in MUTATIONS:
                with worker.lock():
                    result = METHODS[method](**arguments)
            else:
                result = METHODS[method](**arguments)
            response.update(ok=True, result=result)
        except (
            ValueError,
            OSError,
            KeyError,
            TypeError,
            subprocess.SubprocessError,
        ) as error:
            response.update(
                ok=False, error={"code": type(error).__name__, "message": str(error)}
            )
        send(out, response, payload)


if __name__ == "__main__":
    serve()
