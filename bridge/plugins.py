"""Explicit opt-in for locally installed, trusted Python plugins."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

from . import profiles
from .profiles import ROOT, slug
from .worker import files, unpack


def catalog():
    return profiles.base() / "plugins"


def manifest(root):
    with (root / "plugin.toml").open("rb") as source:
        data = tomllib.load(source)
    name = slug(data["id"])
    entry = Path(data["entry"])
    if (
        data["api"] != 1
        or entry.is_absolute()
        or ".." in entry.parts
        or entry.suffix != ".py"
        or not (root / entry).is_file()
        or not (root / entry).resolve().is_relative_to(root.resolve())
        or not isinstance(data["commands"], dict)
        or not data["commands"]
    ):
        raise ValueError("Invalid plugin API, entry point, or command table")
    for command, description in data["commands"].items():
        slug(command)
        if not isinstance(description, str):
            raise ValueError("Command descriptions must be strings")
    return name, entry, data


def install(path):
    path = Path(path).expanduser().absolute()
    root = catalog()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(dir=root) as temp:
        candidate = Path(temp) / "content"
        candidate.mkdir()
        if path.is_dir():
            for item in files(str(path)):
                target = candidate / item.relative_to(path)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
        else:
            unpack(path, candidate)
        name, _, _ = manifest(candidate)
        (candidate / ".enabled").unlink(missing_ok=True)
        destination = root / name
        if destination.exists():
            raise ValueError("Plugin already installed. Remove it before replacing it.")
        candidate.rename(destination)
    return {"plugin": name, "enabled": False}


def manage(args, profile, ip=None):
    if args.action == "install":
        return install(args.path)
    if args.action == "list":
        result = []
        for root in sorted(catalog().iterdir()) if catalog().is_dir() else []:
            if (
                root.is_dir()
                and not root.is_symlink()
                and not root.name.startswith(".")
                and (root / "plugin.toml").is_file()
            ):
                name, _, data = manifest(root)
                result.append(
                    dict(
                        id=name,
                        enabled=(root / ".enabled").is_file(),
                        commands=data["commands"],
                    )
                )
        return result
    name = slug(args.id)
    root = catalog() / name
    found, entry, data = manifest(root)
    if root.is_symlink() or found != name:
        raise ValueError("Plugin directory does not match its ID")
    marker = root / ".enabled"
    if args.action == "enable":
        marker.touch()
    elif args.action == "disable":
        marker.unlink(missing_ok=True)
    elif args.action == "remove":
        shutil.rmtree(root)
    elif args.action == "run":
        if not marker.is_file():
            raise ValueError("Review and enable this plugin first")
        if args.command not in data["commands"]:
            raise ValueError("Unknown plugin command")
        env = os.environ.copy()
        env.update(DECK_BRIDGE_PROFILE=profile, DECK_BRIDGE_CLI=str(ROOT / "deck"))
        env["DECK_BRIDGE_API_VERSION"] = "1"
        env["PYTHONPATH"] = str(ROOT) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        env.pop("DECK_BRIDGE_IP", None)
        if ip:
            env["DECK_BRIDGE_IP"] = ip
        result = subprocess.run(
            [sys.executable, str(root / entry), args.command, *args.args],
            cwd=root,
            env=env,
        )
        if result.returncode:
            raise SystemExit(result.returncode)
        return None
    return {"plugin": name, "operation": args.action}
