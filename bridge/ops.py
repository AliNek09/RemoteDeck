"""Verified transfers and an isolated integration check."""

from pathlib import Path, PurePosixPath, PureWindowsPath
import subprocess
import sys
import tempfile
import uuid

from .worker import digest, files, unpack as unpack


def upload(dev, local, remote, *, approved=None, **info):
    source = Path(local).expanduser().absolute()
    items = {
        item.relative_to(source).as_posix() if source.is_dir() else item.name: item
        for item in files(str(source))
    }
    hashes = {name: digest(path) for name, path in items.items()}
    if approved is not None and hashes != approved["source_hashes"]:
        raise ValueError("Source changed after approval")
    plan = dev.rpc(
        "upload_plan",
        path=remote,
        folder=source.is_dir(),
        expected=hashes,
        sizes={name: path.stat().st_size for name, path in items.items()},
        appid=info.get("appid", ""),
        **(
            {"approved_before": approved["destination_hashes"]}
            if approved is not None
            else {}
        ),
    )
    if plan.get("state") == "unchanged":
        return plan
    print("Transaction:", plan["tx"], file=sys.stderr, flush=True)
    try:
        dev.upload_batch(
            [
                (items[name], str(PurePosixPath(plan["path"]) / name))
                for name in plan["changed"]
            ]
        )
        return dev.rpc(
            "change",
            path=remote,
            tx=plan["tx"],
            folder=source.is_dir(),
            expected=plan["changed"],
            **info,
        )
    except (SystemExit, OSError, ValueError, subprocess.SubprocessError):
        try:
            dev.rpc("discard", tx=plan["tx"])
        except (SystemExit, OSError, ValueError, subprocess.SubprocessError):
            pass
        raise


def pull(dev, remote, local, *, save_id=None):
    destination = Path(local).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose a new local destination")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        content = Path(tmp) / "content"
        content.mkdir()
        snapshot = dev.rpc("download_plan", path=remote, save_id=save_id)
        try:
            items = []
            seen = set()
            for name, entry in snapshot["entries"].items():
                relative = PurePosixPath(name)
                if (
                    relative.is_absolute()
                    or ".." in relative.parts
                    or not relative.parts
                    or PureWindowsPath(name).drive
                    or any(c in name for c in '\\:*?"<>|')
                    or relative.as_posix().casefold() in seen
                ):
                    raise ValueError("Invalid download name")
                seen.add(relative.as_posix().casefold())
                target = content.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                items.append((target, entry["path"]))
            dev.download_batch(items)
            got = {
                item.relative_to(content).as_posix(): digest(item)
                for item in files(str(content))
            }
            if got != {
                name: entry["hash"] for name, entry in snapshot["entries"].items()
            }:
                raise ValueError("Download checksum mismatch")
        finally:
            if snapshot["tx"]:
                try:
                    dev.rpc("discard", tx=snapshot["tx"])
                except (SystemExit, OSError, ValueError, subprocess.SubprocessError):
                    print("Download staging cleanup deferred", file=sys.stderr)
        if destination.exists() or destination.is_symlink():
            raise ValueError("Destination changed")
        source = content if snapshot["folder"] else content / next(iter(got))
        source.rename(destination)
    return dict(destination=str(destination), verified=len(got))


def smoke(dev):
    test_id = uuid.uuid4().hex
    remote = f"/home/deck/.cache/bridge-check-{test_id}"
    dev.run(["mkdir", "-m", "700", remote])
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp)
        p = local / "Проверка Deck.txt"
        p.write_text("original", encoding="utf-8")
        dst = remote + "/" + p.name
        first = upload(dev, p, dst, source="smoke")
        p.write_text("modified", encoding="utf-8")
        second = upload(dev, p, dst, source="smoke")
        pull(dev, dst, local / "read")
        if (local / "read").read_text(encoding="utf-8") != "modified":
            raise ValueError("Content mismatch")
        dev.rpc("rollback", tx=second["tx"])
        pull(dev, dst, local / "restored")
        if (local / "restored").read_text(encoding="utf-8") != "original":
            raise ValueError("Rollback mismatch")
        dev.rpc("rollback", tx=first["tx"])
        dev.run(["rmdir", remote])
    return dict(test=test_id, transfer="ok", edit="ok", rollback="ok", cleanup="ok")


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
        sources = files(str(path))
        names = [f.relative_to(path).as_posix() for f in sources]
        if not a.apply:
            result = dict(
                game=game,
                source=a.source,
                version=a.version,
                overlay=names,
                applied=False,
            )
            if getattr(a, "review", False):
                result["source_hashes"] = {
                    item.relative_to(path).as_posix(): digest(item) for item in sources
                }
                result["destination_hashes"] = dev.rpc(
                    "overlay_snapshot", path=game["folder"], names=names
                )
            return result
        return upload(
            dev,
            path,
            game["folder"],
            appid=a.appid,
            source=a.source,
            version=a.version,
            build=a.build,
            approved=getattr(a, "approved", None),
        )
