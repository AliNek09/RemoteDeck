"""RemoteDeck operations exposed to local browser sessions and native agents."""

import subprocess
from types import SimpleNamespace

from . import features, plugins, profiles
from .ops import files, digest, smoke


def tool(name, description, fields=None, *, write=False):
    fields = fields or {}
    return {
        "name": name,
        "description": description,
        "write": write,
        "parameters": {
            "type": "object",
            "properties": fields,
            "required": list(fields),
            "additionalProperties": False,
        },
    }


STRING = {"type": "string", "minLength": 1}
APP = {"type": "string", "pattern": "^[0-9]+$"}
INT = {"type": "integer", "minimum": 0}
MOD = dict(appid=APP, path=STRING, source=STRING, version=STRING, build=STRING)
TOOLS = {
    item["name"]: item
    for item in [
        tool(
            "present",
            "Display an agent-generated structured summary. Use measured data from tools and label estimates.",
            {
                "title": STRING,
                "rows": {
                    "type": "array",
                    "maxItems": 24,
                    "items": {
                        "type": "object",
                        "properties": {"label": STRING, "value": STRING},
                        "required": ["label", "value"],
                        "additionalProperties": False,
                    },
                },
            },
        ),
        tool("extensions_list", "List installed RemoteDeck extensions and commands."),
        tool(
            "extension_run",
            "Run a reviewed, enabled extension command after approval.",
            {
                "id": STRING,
                "command": STRING,
                "args": {"type": "array", "items": {"type": "string"}, "maxItems": 20},
            },
            write=True,
        ),
        tool("status", "Inspect Deck status and battery."),
        tool(
            "smoke",
            "Test file transfer and rollback in a fresh Deck cache directory.",
            write=True,
        ),
        tool("doctor", "Verify the pinned Deck connection."),
        tool(
            "benchmark_prepare",
            "Prepare a bounded MangoHud benchmark.",
            {
                "appid": APP,
                "label": STRING,
                "duration": {"type": "integer", "minimum": 5, "maximum": 600},
            },
            write=True,
        ),
        tool("games", "List Steam games and builds."),
        tool("diagnose", "Inspect game, system or Decky.", {"target": STRING}),
        tool("observe", "Capture current screen and focus."),
        tool("history", "List transactions."),
        tool("launch", "Launch a game.", {"appid": APP}, write=True),
        tool("stop", "Close focused game.", {"appid": APP}, write=True),
        tool(
            "click",
            "Click on a fresh screenshot.",
            dict(
                appid={"type": "string", "pattern": "^(?:[0-9]+|desktop)$"},
                snapshot=STRING,
                x=INT,
                y=INT,
            ),
            write=True,
        ),
        tool(
            "key",
            "Send a key on a fresh screenshot.",
            dict(
                appid={"type": "string", "pattern": "^(?:[0-9]+|desktop)$"},
                snapshot=STRING,
                key=STRING,
            ),
            write=True,
        ),
        tool("mods_preview", "Preview a local mod overlay and verify build.", MOD),
        tool("mods_apply", "Apply a previously reviewed mod overlay.", MOD, write=True),
        tool("saves_scan", "Find save paths.", {"appid": APP}),
        tool("saves_list", "List game save backups.", {"appid": APP}),
        tool("saves_backup", "Back up saves.", {"appid": APP}, write=True),
        tool(
            "saves_restore", "Restore a save backup.", {"backup_id": STRING}, write=True
        ),
        tool("rollback", "Undo a transaction.", {"tx": STRING}, write=True),
        tool("benchmark_collect", "Collect a prepared benchmark.", {"run_id": STRING}),
        tool(
            "benchmark_compare",
            "Compare collected benchmark runs.",
            dict(first=STRING, second=STRING),
        ),
        tool(
            "benchmark_record",
            "Record a prepared benchmark.",
            {"run_id": STRING},
            write=True,
        ),
    ]
}


def call(client, name, args, approved=None):
    if name == "smoke":
        return smoke(client.device)
    if name == "extensions_list":
        return plugins.manage(SimpleNamespace(action="list"), client.profile)
    if name == "extension_run":
        result = subprocess.run(
            [
                *profiles.launcher(),
                "--profile",
                client.profile,
                "extension",
                "run",
                args["id"],
                args["command"],
                *args["args"],
            ],
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        return {"output": result.stdout[:65536]}
    if name in ("status", "games", "observe"):
        return getattr(client, name)()
    if name in ("diagnose", "launch", "stop"):
        return getattr(client, name)(**args)
    if name in ("click", "key"):
        options = (
            {"point": [args["x"], args["y"]]}
            if name == "click"
            else {"key": args["key"]}
        )
        return client.input(name, args["appid"], args["snapshot"], **options)
    if name.startswith("mods_"):
        return client.mods(
            **args,
            apply=name == "mods_apply",
            review=name == "mods_preview",
            approved=approved,
        )
    if name.startswith("saves_"):
        action = name.removeprefix("saves_")
        return client.saves(
            action,
            args.get("appid", args.get("backup_id")),
            action in ("backup", "restore"),
        )
    if name == "benchmark_compare":
        return features.benchmark(
            client.device,
            SimpleNamespace(
                action="compare", identifier=args["first"], other=args["second"]
            ),
        )
    if name == "benchmark_prepare":
        return features.benchmark(
            client.device,
            SimpleNamespace(
                action="prepare",
                identifier=args["appid"],
                label=args["label"],
                duration=args["duration"],
            ),
        )
    if name.startswith("benchmark_"):
        return client.benchmark(name.removeprefix("benchmark_"), args["run_id"])
    if name in ("history", "rollback", "doctor"):
        return client.device.rpc(name, **args)
    raise ValueError("Unknown operation")


def preview(client, name, args):
    """Bind approval to the current mod contents or save manifest."""
    if name == "extension_run":
        root = plugins.catalog() / profiles.slug(args["id"])
        if root.is_symlink() or not (root / ".enabled").is_file():
            raise ValueError("Review and enable the extension first")
        _, _, manifest = plugins.manifest(root)
        if args["command"] not in manifest["commands"]:
            raise ValueError("Unknown extension command")
        return {
            "command": args,
            "files": {str(p.relative_to(root)): digest(p) for p in files(str(root))},
        }
    if name == "mods_apply":
        return call(client, "mods_preview", args)
    if name == "saves_restore":
        return client.saves("restore", args["backup_id"])
    if name == "saves_backup":
        return client.saves("scan", args["appid"])
    if name == "rollback":
        return next(
            item for item in call(client, "history", {}) if item["tx"] == args["tx"]
        )
    return args
