"""Example of a plugin composed from existing Bridge commands."""

import os
import subprocess
import sys


def main():
    launcher = [
        sys.executable,
        os.environ["DECK_BRIDGE_CLI"],
        "--profile",
        os.environ["DECK_BRIDGE_PROFILE"],
    ]
    if ip := os.environ.get("DECK_BRIDGE_IP"):
        launcher.extend(["--ip", ip])
    for command in ("doctor", "games"):
        result = subprocess.run([*launcher, command], check=False)
        if result.returncode:
            return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
