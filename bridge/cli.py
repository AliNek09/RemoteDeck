import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import subprocess
from zipfile import BadZipFile

from . import bootstrap, plugins, profiles
from .connect import Device, KEY, discover, fingerprint, locate
from .ops import pull, smoke, unpack, upload
from .worker import files
from .visual import screen, send


def parser():
    cli = argparse.ArgumentParser(
        prog="deck", description="RemoteDeck • SSH over home Wi-Fi"
    )
    cli.add_argument("--ip", help="Override Steam discovery")
    cli.add_argument("--profile", default="default", help="Controller profile name")
    cmds = cli.add_subparsers(dest="cmd", required=True)
    cmds.add_parser(
        "screen", help="Capture a frame to the profile directory"
    ).add_argument("output", nargs="?")
    key = cmds.add_parser("key", help="Send a key to a focused Steam app")
    key.add_argument("appid")
    key.add_argument("key")
    click = cmds.add_parser("click", help="Click x y in the focused window")
    click.add_argument("appid")
    click.add_argument("point", nargs=2, type=int)
    for cmd in ("bootstrap", "serve"):
        setup = cmds.add_parser(cmd, help="Prepare a local Deck installer")
        setup.add_argument("--pc", required=True)
        if cmd == "bootstrap":
            setup.add_argument("--output", required=True)
    profile = cmds.add_parser("profile").add_subparsers(dest="action", required=True)
    for action in ("init", "import-legacy"):
        create = profile.add_parser(action)
        create.add_argument("name")
        create.add_argument("--ip", required=True)
        create.add_argument("--lan", required=True)
        if action == "init":
            create.add_argument("--port", type=int, default=2022)
    plugin = cmds.add_parser("plugin").add_subparsers(dest="action", required=True)
    plugin.add_parser("install").add_argument("path")
    plugin.add_parser("list")
    for action in ("enable", "disable", "remove", "run"):
        command = plugin.add_parser(action)
        command.add_argument("id")
        if action == "run":
            command.add_argument("command")
            command.add_argument("args", nargs=argparse.REMAINDER)
    recipe = cmds.add_parser("recipe").add_subparsers(dest="action", required=True)
    run = recipe.add_parser("run")
    run.add_argument("name")
    run.add_argument("--apply", action="store_true")
    cmds.add_parser("pair", help="Verify host key from Deck display").add_argument(
        "fingerprint"
    )
    cmds.add_parser(
        "locate", help="Find a paired Deck on the configured LAN"
    ).add_argument(
        "--subnet", help="Narrow the search to a CIDR inside the profile LAN"
    )
    for name, desc in [
        ("status", "OS, storage and battery"),
        ("doctor", "Verify SSH identity and service"),
        ("games", "Steam manifests"),
        ("proton", "Tools and prefixes"),
        ("history", "Change history"),
        ("smoke", "Run isolated live transfer and rollback check"),
    ]:
        cmds.add_parser(name, help=desc)
    cmds.add_parser(
        "exec", help="Run remote argv, use bash -lc for a shell"
    ).add_argument("argv", nargs=argparse.REMAINDER)
    cmds.add_parser("ls").add_argument("path", nargs="?", default="/home/deck")
    cmds.add_parser("game").add_argument("query")
    logs = cmds.add_parser("logs")
    logs.add_argument("appid")
    logs.add_argument("--lines", type=int, default=80)
    for cmd, fields in [
        ("pull", ("remote", "local")),
        ("push", ("local", "remote")),
        ("backup", ("remote",)),
        ("rollback", ("tx",)),
        ("restore", ("tx",)),
    ]:
        p = cmds.add_parser(cmd)
        for field in fields:
            p.add_argument(field)
        if cmd == "backup":
            p.add_argument("--to", help="Also save a verified copy on PC")
        if cmd == "push":
            p.add_argument("--appid", default="")
    mod = cmds.add_parser(
        "mods", help="Preview ZIP or unpacked overlay. Use --apply to install"
    )
    mod.add_argument("appid")
    mod.add_argument("local")
    mod.add_argument("--source", required=True)
    mod.add_argument("--version", required=True)
    mod.add_argument("--build", required=True, help="Expected Steam build ID")
    mod.add_argument("--apply", action="store_true")
    return cli


def mod_plan(dev, a):
    matches = [
        i
        for i in dev.rpc("games", query=a.appid)["apps"]
        if i["appid"] == a.appid and i["installed"]
    ]
    if len(matches) != 1 or matches[0]["build"] != a.build:
        raise ValueError(
            "Game absent, ambiguous or wrong build. Check ./deck game APPID"
        )
    game = matches[0]
    path = Path(a.local).expanduser().absolute()
    with tempfile.TemporaryDirectory() as tmp:
        if not path.is_dir():
            unpack(path, Path(tmp))
            path = Path(tmp)
        names = [str(f.relative_to(path)) for f in files(str(path))]
        if not a.apply:
            return dict(
                game=game,
                source=a.source,
                version=a.version,
                overlay=names,
                applied=False,
            )
        return upload(
            dev,
            path,
            game["folder"],
            appid=a.appid,
            source=a.source,
            version=a.version,
            build=a.build,
        )


def handle(a):
    if a.cmd == "profile":
        return profiles.initialize(
            a.name, a.ip, a.lan, getattr(a, "port", 2022), a.action == "import-legacy"
        )
    if a.cmd == "plugin":
        return plugins.manage(a, a.profile, a.ip)
    state, settings = profiles.profile(a.profile)
    if a.cmd == "recipe":
        recipe = settings.get("recipes", {}).get(a.name, {})
        steps = recipe.get("steps")
        allowed = {
            "status",
            "doctor",
            "games",
            "game",
            "proton",
            "history",
            "logs",
            "ls",
            "screen",
            "key",
            "click",
            "pull",
            "push",
            "backup",
            "rollback",
            "restore",
            "mods",
            "exec",
            "plugin",
        }
        if not isinstance(steps, list) or not steps:
            raise ValueError("Recipe must define a non-empty steps array")
        prefix = ["--profile", a.profile, *([] if not a.ip else ["--ip", a.ip])]
        for step in steps:
            if (
                not isinstance(step, list)
                or not step
                or not all(isinstance(arg, str) for arg in step)
                or step[0] not in allowed
                or (step[0] == "plugin" and step[1:2] != ["run"])
            ):
                raise ValueError("Unsupported recipe step")
            try:
                parser().parse_args(prefix + step)
            except SystemExit as error:
                raise ValueError("Invalid recipe command arguments") from error
        if a.apply:
            for step in steps:
                subprocess.run([*profiles.launcher(), *prefix, *step], check=True)
            return None
        return {"recipe": a.name, "steps": steps, "applied": False}
    identity = KEY if settings.get("legacy") else state / "identity"
    if a.cmd == "locate":
        if a.ip:
            raise ValueError("Use --subnet with locate, or --ip with doctor")
        return locate(state, settings, identity, a.subnet)
    ip = discover(a.ip, state, settings)
    d = Device(ip, key=identity, state=state, port=settings.get("port", 2022))
    if a.cmd in ("bootstrap", "serve"):
        pc = profiles.address(a.pc, profiles.network(settings["lan"]))
        body = bootstrap.render(
            identity.with_suffix(".pub").read_text(encoding="utf-8"),
            pc,
            settings["lan"],
            d.port,
        )
        if a.cmd == "serve":
            return bootstrap.serve(body, pc, ip)
        with Path(a.output).open("xb") as output:
            output.write(body)
        return {"installer": a.output, "sha256": hashlib.sha256(body).hexdigest()}
    if a.cmd == "screen":
        return screen(d, a.output)
    if a.cmd == "key":
        return send(d, a.appid, key=a.key)
    if a.cmd == "click":
        return send(d, a.appid, point=a.point)
    if a.cmd == "pair":
        return d.pair(a.fingerprint)
    if a.cmd == "doctor":
        status = d.rpc("status")
        enabled = (
            d.run(["systemctl", "--user", "is-enabled", "codex-deck"], capture=True)
            .decode()
            .strip()
        )
        active = (
            d.run(["systemctl", "--user", "is-active", "codex-deck"], capture=True)
            .decode()
            .strip()
        )
        return dict(
            ip=ip,
            port=d.port,
            service=active,
            autostart=enabled,
            fingerprint=fingerprint(d.pin.read_text().split()[2]),
            status=status,
        )
    if a.cmd in ("status", "games", "proton", "history"):
        return d.rpc(a.cmd)
    if a.cmd == "game":
        return d.rpc("games", query=a.query)
    if a.cmd == "ls":
        d.run(["ls", "-la", "--", a.path])
    elif a.cmd == "exec":
        if not settings.get("allow_exec", False):
            raise ValueError(
                "Set allow_exec = true in this profile to enable raw Deck user commands"
            )
        d.run(a.argv[1:] if a.argv[:1] == ["--"] else a.argv)
    elif a.cmd == "logs":
        return d.rpc("logs", appid=a.appid, lines=a.lines)
    elif a.cmd == "pull":
        return pull(d, a.remote, a.local)
    elif a.cmd == "push":
        return upload(d, a.local, a.remote, source=Path(a.local).name, appid=a.appid)
    elif a.cmd == "backup":
        result = d.rpc("change", path=a.remote, source="manual")
        if a.to:
            result["pc_copy"] = pull(d, a.remote, a.to)
        return result
    elif a.cmd in ("rollback", "restore"):
        return d.rpc(a.cmd, tx=a.tx)
    elif a.cmd == "mods":
        return mod_plan(d, a)
    elif a.cmd == "smoke":
        return smoke(d)


def main():
    try:
        result = handle(parser().parse_args())
        if result is not None:
            print(
                result
                if isinstance(result, str)
                else json.dumps(result, ensure_ascii=False, indent=2)
            )
    except (
        ValueError,
        OSError,
        subprocess.SubprocessError,
        KeyError,
        TypeError,
        BadZipFile,
    ) as e:
        print(f"deck: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
