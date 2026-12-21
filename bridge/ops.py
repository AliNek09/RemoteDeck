"""Verified transfers and an isolated integration check."""

from pathlib import Path, PurePosixPath
import subprocess
import sys
import tempfile
import uuid
import zipfile

from .worker import digest, files, unpack


def upload(dev, local, remote, **info):
    source = Path(local).expanduser().absolute()
    expected = {}
    with tempfile.TemporaryDirectory() as tmp:
        bundle = Path(tmp) / "bundle.zip"
        with zipfile.ZipFile(bundle, "x") as archive:
            for item in files(str(source)):
                name = (
                    item.relative_to(source).as_posix()
                    if source.is_dir()
                    else item.name
                )
                expected[name] = digest(item)
                archive.write(item, name)
        stage = dev.rpc("stage")
        print("Transaction:", stage["tx"], file=sys.stderr, flush=True)
        try:
            dev.transfer(
                bundle, str(PurePosixPath(stage["path"]).parent / "upload.zip")
            )
            dev.rpc("bundle_in", tx=stage["tx"])
        except (SystemExit, OSError, subprocess.SubprocessError):
            try:
                dev.rpc("discard", tx=stage["tx"])
            except (SystemExit, OSError, subprocess.SubprocessError):
                pass
            raise
    return dev.rpc(
        "change",
        path=remote,
        tx=stage["tx"],
        folder=source.is_dir(),
        expected=expected,
        **info,
    )


def pull(dev, remote, local, *, save_id=None):
    destination = Path(local).expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise ValueError("Choose a new local destination")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        bundle = Path(tmp) / "bundle.zip"
        content = Path(tmp) / "content"
        content.mkdir()
        snapshot = (
            dev.rpc("save_export", tx=save_id)
            if save_id
            else dev.rpc("bundle_out", path=remote)
        )
        try:
            dev.transfer(bundle, snapshot["path"], pull=True)
        finally:
            try:
                dev.rpc("discard", tx=snapshot["tx"])
            except (SystemExit, OSError, subprocess.SubprocessError):
                print(f"Could not clean up download {snapshot['tx']}", file=sys.stderr)
        unpack(bundle, content)
        got = {
            item.relative_to(content).as_posix(): digest(item)
            for item in files(str(content))
        }
        if got != snapshot["hashes"]:
            raise ValueError("Download checksum mismatch")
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
