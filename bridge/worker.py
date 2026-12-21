"""Sent over authenticated SSH on demand. No packages installed on Deck."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
from .metrics import telemetry as telemetry
import re
import shutil
import stat
import subprocess
import tempfile
import uuid
import zipfile

HOME = Path.home()
STATE = HOME / ".local/state/codex-deck"
STEAM = HOME / ".local/share/Steam"


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def vdf(path):
    """Parse text KeyValues produced by Steam, preserving path separators."""
    tokens = iter(
        re.findall(
            r'"((?:[^"\\]|\\.)*)"|([{}])',
            re.sub(r"(?m)^\s*//.*$", "", path.read_text(errors="replace")),
        )
    )

    def block():
        out = {}
        for key, brace in tokens:
            if brace == "}":
                break
            val, br = next(tokens)
            out[key.lower()] = (
                block() if br == "{" else re.sub(r'\\(["\\])', r"\1", val)
            )
        return out

    return block()


def libraries():
    roots = [
        STEAM,
        HOME / ".steam/steam",
        HOME / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
    ]
    for root in list(roots):
        lib = root / "steamapps/libraryfolders.vdf"
        if lib.is_file():
            for idx, item in vdf(lib).get("libraryfolders", {}).items():
                if idx.isdigit():
                    path = item.get("path", "") if isinstance(item, dict) else item
                    if Path(path).is_absolute():
                        roots.append(Path(path))
    media = Path("/run/media")
    if media.is_dir():
        for parent in (media, media / "deck"):
            if parent.is_dir():
                roots.extend(parent.glob("*"))
    return sorted(
        {(p / "steamapps").resolve() for p in roots if (p / "steamapps").is_dir()}
    )


def games(query=""):
    libs = libraries()
    items = []
    errors = []
    for lib in libs:
        for acf in sorted(lib.glob("appmanifest_*.acf")):
            try:
                app = vdf(acf)["appstate"]
                aid = app["appid"]
                name = app["name"]
                if not aid.isdigit() or (
                    query and query != aid and query.casefold() not in name.casefold()
                ):
                    continue
                folder = lib / "common" / app["installdir"]
                pfx = [
                    str((p / "compatdata" / aid / "pfx").resolve())
                    for p in libs
                    if (p / "compatdata" / aid / "pfx").is_dir()
                ]
                items.append(
                    dict(
                        appid=aid,
                        name=name,
                        build=app.get("buildid"),
                        folder=str(folder),
                        installed=folder.is_dir(),
                        prefixes=sorted(set(pfx)),
                    )
                )
            except (OSError, KeyError, ValueError, StopIteration, TypeError):
                errors.append(str(acf))
    return dict(libraries=[str(p) for p in libs], apps=items, unreadable=errors)


def proton():
    roots = set()
    for lib in libraries():
        for pat in ("common/Proton*", "../compatibilitytools.d/*"):
            roots.update(
                str(p.resolve()) for p in lib.glob(pat) if (p / "proton").is_file()
            )
    return dict(
        tools=sorted(roots),
        prefixes=sorted(
            str(p)
            for lib in libraries()
            for p in lib.glob("compatdata/*/pfx")
            if p.is_dir()
        ),
    )


def status():
    def read(p):
        return p.read_text().strip() if p.is_file() else None

    system = {
        k: v.strip('"')
        for k, v in (
            s.split("=", 1)
            for s in Path("/etc/os-release").read_text().splitlines()
            if "=" in s
        )
    }
    mode = next(
        (
            s
            for p, s in [
                ("plasmashell", "Desktop Mode"),
                ("gamescope(-wl)?", "Gaming Mode"),
            ]
            if subprocess.run(["pgrep", "-x", p], stdout=subprocess.DEVNULL).returncode
            == 0
        ),
        "unknown",
    )
    tools = {
        c: shutil.which(c)
        for c in ("python3", "rsync", "flatpak", "protontricks", "nmcli")
    }
    if not tools["protontricks"] and tools["flatpak"]:
        app = "com.github.Matoking.protontricks"
        if (
            subprocess.run(
                ["flatpak", "info", app],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            == 0
        ):
            tools["protontricks"] = "flatpak run " + app
    return dict(
        user=HOME.name,
        mode=mode,
        host=os.uname().nodename,
        os=system.get("PRETTY_NAME"),
        version=system.get("VERSION_ID"),
        build=system.get("BUILD_ID"),
        model=read(Path("/sys/class/dmi/id/product_name")),
        batteries=[
            dict(percent=read(p / "capacity"), status=read(p / "status"))
            for p in Path("/sys/class/power_supply").glob("BAT*")
        ],
        storage={str(p): shutil.disk_usage(p)._asdict() for p in [HOME, *libraries()]},
        tools=tools,
    )


def logs(appid, lines=80):
    if not appid.isdigit() or not 1 <= lines <= 500:
        raise ValueError("Expected numeric AppID and 1..500 lines")
    path = HOME / f"steam-{appid}.log"
    if not path.is_file():
        raise ValueError(
            "No Proton log. Launch the game with PROTON_LOG=1 %command% first."
        )
    return subprocess.check_output(["tail", "-n", str(lines), str(path)]).decode(
        errors="replace"
    )


def checked(path):
    p = Path(path).expanduser()
    if not p.is_absolute() or ".." in p.parts or p == Path("/") or p == HOME:
        raise ValueError(f"Expected an absolute file path: {p}")
    if any(q.is_symlink() for q in (p, *p.parents)):
        raise ValueError(f"Symlink in path. Check actual destination first: {p}")
    if (
        p.is_relative_to(STATE)
        or p.is_relative_to(HOME / ".config/codex-deck")
        or p.is_relative_to(HOME / ".ssh")
    ):
        raise ValueError(f"Protected path: {p}")
    return p


def files(path):
    p = checked(path)
    if p.is_file():
        return [p]
    if not p.is_dir():
        raise ValueError(f"Missing: {p}")
    result = []
    for item in sorted(p.rglob("*")):
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            raise ValueError(f"Unsupported file: {item}")
        if item.is_file():
            result.append(item)
    if not result:
        raise ValueError("Empty directory")
    return result


def unpack(source, target):
    with zipfile.ZipFile(source) as archive:
        members = []
        seen = set()
        free = shutil.disk_usage(target).free
        for member in archive.infolist():
            name = member.filename
            path = PurePosixPath(name)
            windows = PureWindowsPath(name)
            kind = stat.S_IFMT(member.external_attr >> 16)
            canonical = path.as_posix().casefold()
            free -= member.file_size
            if (
                not path.parts
                or path.is_absolute()
                or ".." in path.parts
                or any(char in name for char in '\\:*?"<>|')
                or any(
                    any(ord(char) < 32 for char in part) or part.endswith((" ", "."))
                    for part in path.parts
                )
                or windows.is_reserved()
                or any(PureWindowsPath(part).is_reserved() for part in path.parts)
                or canonical in seen
                or kind not in (0, stat.S_IFREG, stat.S_IFDIR)
                or free < 0
                or len(seen) >= 50000
            ):
                raise ValueError(f"Unsafe ZIP member: {name}")
            seen.add(canonical)
            if not member.is_dir():
                members.append((member, path.parts))
        for member, parts in members:
            destination = target.joinpath(*parts)
            destination.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(member) as stream, destination.open("xb") as output:
                shutil.copyfileobj(stream, output)


def bundle_in(tx):
    root = opdir(tx)
    unpack(root / "upload.zip", root / "in")
    (root / "upload.zip").unlink()
    return {"unpacked": True}


def bundle_out(path):
    batch = files(path)
    root = opdir(stage()["tx"])
    original = checked(path)
    hashes = {}
    try:
        with zipfile.ZipFile(root / "download.zip", "x") as archive:
            for item in batch:
                name = (
                    item.relative_to(original).as_posix()
                    if original.is_dir()
                    else item.name
                )
                hashes[name] = digest(item)
                archive.write(item, name)
    except BaseException:
        shutil.rmtree(root)
        raise
    return dict(
        path=str(root / "download.zip"),
        tx=root.name,
        folder=original.is_dir(),
        hashes=hashes,
    )


def discard(tx):
    root = opdir(tx)
    manifest = root / "manifest.json"
    if (
        not manifest.exists()
        or json.loads(manifest.read_text()).get("state") == "staging"
    ):
        shutil.rmtree(root)
    return {"discarded": not root.exists()}


def writable(path):
    p = checked(path)
    if not p.is_relative_to(HOME) and not any(
        p.is_relative_to(lib) for lib in libraries()
    ):
        raise ValueError(f"Destination outside Deck home and Steam libraries: {p}")
    if (
        p.is_relative_to(HOME / ".config/systemd/user")
        or p.is_relative_to(HOME / ".config/autostart")
        or p.name.casefold()
        in {
            "shortcuts.vdf",
            "localconfig.vdf",
            "config.vdf",
            "libraryfolders.vdf",
            "loginusers.vdf",
            "sharedconfig.vdf",
        }
    ):
        raise ValueError(f"Protected write destination: {p}")
    return p


def inventory(path):
    return {str(p): digest(p) for p in files(path)}


def opdir(tx):
    if not re.fullmatch("[a-f0-9]{32}", tx):
        raise ValueError("Bad operation ID")
    return STATE / tx


def stage():
    tx = uuid.uuid4().hex
    inbox = opdir(tx) / "in"
    inbox.mkdir(parents=True, mode=0o700)
    return dict(tx=tx, path=str(inbox))


def download_plan(path=None, save_id=None):
    if save_id:
        source = opdir(save_id)
        manifest = json.loads((source / "manifest.json").read_text())
        if manifest["source"] != "saves" or manifest["state"] != "backup":
            raise ValueError("Expected completed save backup")
        entries = {
            "manifest.json": {
                "path": str(source / "manifest.json"),
                "hash": digest(source / "manifest.json"),
            }
        }
        for index, item in enumerate(manifest["files"]):
            original = source / str(index)
            if digest(original) != item["before"]:
                raise ValueError("Backup checksum mismatch")
            entries[f"files/{index}"] = {"path": str(original), "hash": item["before"]}
        return {"folder": True, "entries": entries, "tx": None}
    original = checked(path)
    batch = files(path)
    stage_id = stage()["tx"]
    root = opdir(stage_id)
    try:
        entries = {}
        if shutil.disk_usage(root).free < sum(item.stat().st_size for item in batch):
            raise ValueError("Insufficient download staging space")
        for index, item in enumerate(batch):
            name = (
                item.relative_to(original).as_posix()
                if original.is_dir()
                else item.name
            )
            destination = root / "in" / str(index)
            before = digest(item)
            shutil.copyfile(item, destination)
            if digest(destination) != before:
                raise ValueError("Source changed during download")
            entries[name] = {"path": str(destination), "hash": before}
        return {"folder": original.is_dir(), "entries": entries, "tx": stage_id}
    except BaseException:
        shutil.rmtree(root)
        raise


def overlay_snapshot(path, names):
    root = writable(path)
    result = {}
    for name in names:
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("Invalid transfer path")
        result[name] = checksum(writable(root / relative))
    return result


def upload_plan(path, folder, expected, sizes, appid="", approved_before=None):
    ensure_closed(appid)
    root = writable(path)
    if folder and not root.is_dir():
        raise ValueError("Destination directory does not exist")
    changed = {}
    before = {}
    required = 0
    if approved_before is not None and set(approved_before) != set(expected):
        raise ValueError("Overlay differs from approved preview")
    for name, value in expected.items():
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts or not relative.parts:
            raise ValueError("Invalid transfer path")
        target = writable(root / relative if folder else root)
        current = checksum(target)
        if approved_before is not None and current != approved_before[name]:
            raise ValueError("Destination changed after approval")
        if current != value:
            before[name] = current
            changed[name] = value
            required += sizes[name] * 2 + (
                target.stat().st_size if target.exists() else 0
            )
    if not changed:
        return {"state": "unchanged", "changed": {}}
    if shutil.disk_usage(HOME).free < required:
        raise ValueError("Insufficient staging space")
    result = stage()
    inbox = Path(result["path"])
    for name in changed:
        (inbox / name).parent.mkdir(parents=True, exist_ok=True)
    journal(
        opdir(result["tx"]),
        {
            "tx": result["tx"],
            "state": "staging",
            "source": "upload",
            "appid": appid,
            "files": [],
        },
    )
    (opdir(result["tx"]) / "upload-plan.json").write_text(
        json.dumps(
            {"path": str(root), "folder": folder, "before": before, "expected": changed}
        )
    )
    return {**result, "changed": changed}


def save_scan(appid, paths):
    if not appid.isdecimal():
        raise ValueError("Expected AppID")
    if not paths:
        matches = [g for g in games(appid)["apps"] if g["appid"] == appid]
        executable = shutil.which("ludusavi")
        command_prefix = [executable] if executable else []
        if not command_prefix and shutil.which("flatpak"):
            flatpak = "com.github.mtkennerly.ludusavi"
            if (
                subprocess.run(
                    ["flatpak", "info", flatpak], capture_output=True
                ).returncode
                == 0
            ):
                command_prefix = ["flatpak", "run", flatpak]
        if command_prefix and len(matches) == 1:
            command = [
                *command_prefix,
                "--no-manifest-update",
                "backup",
                "--preview",
                "--api",
                matches[0]["name"],
            ]
            for prefix in matches[0]["prefixes"]:
                command.extend(["--wine-prefix", prefix])
            try:
                report = json.loads(subprocess.check_output(command, timeout=30))
                for entry in report.get("games", {}).values():
                    paths.extend(entry.get("files", {}).keys())
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
    verified = []
    for path in paths:
        p = checked(path)
        if p.exists():
            verified.append(str(writable(p)))
    return {"appid": appid, "paths": sorted(set(verified))}


def save_backup(appid, paths):
    ensure_closed(appid)
    verified = save_scan(appid, paths)["paths"]
    if not verified:
        raise ValueError("No save paths")
    tx = stage()["tx"]
    root = opdir(tx)
    result = {
        "tx": tx,
        "source": "saves",
        "appid": appid,
        "version": "",
        "build": "",
        "state": "preparing",
        "files": [],
        "created_dirs": [],
    }
    journal(root, result)
    batch = sorted({writable(p) for path in verified for p in files(path)})
    for idx, path in enumerate(batch):
        before = digest(path)
        shutil.copy2(path, root / str(idx))
        if digest(root / str(idx)) != before:
            raise ValueError("Save changed during backup")
        result["files"].append(
            dict(
                path=str(path),
                before=before,
                after=None,
                mode=stat.S_IMODE(path.stat().st_mode),
            )
        )
    ensure_closed(appid)
    if any(checksum(Path(item["path"])) != item["before"] for item in result["files"]):
        raise ValueError("Save files changed during snapshot")
    result["state"] = "backup"
    journal(root, result)
    return result


def save_export(tx):
    source = opdir(tx)
    manifest = json.loads((source / "manifest.json").read_text())
    if manifest["source"] != "saves" or manifest["state"] != "backup":
        raise ValueError("Expected completed save backup")
    stage_id = stage()["tx"]
    root = opdir(stage_id)
    hashes = {"manifest.json": digest(source / "manifest.json")}
    try:
        with zipfile.ZipFile(root / "download.zip", "x") as archive:
            archive.write(source / "manifest.json", "manifest.json")
            for idx, entry in enumerate(manifest["files"]):
                original = source / str(idx)
                if digest(original) != entry["before"]:
                    raise ValueError("Backup checksum mismatch")
                name = f"files/{idx}"
                archive.write(original, name)
                hashes[name] = entry["before"]
    except BaseException:
        shutil.rmtree(root)
        raise
    return dict(
        path=str(root / "download.zip"), tx=stage_id, folder=True, hashes=hashes
    )


def running(appid=""):
    if appid and not appid.isdecimal():
        raise ValueError("Expected Steam AppID")
    found = {}
    for env in Path("/proc").glob("[0-9]*/environ"):
        try:
            if env.stat().st_uid != os.getuid():
                continue
            with env.open("rb") as stream:
                data = stream.read(256 * 1024).split(b"\0")
        except OSError:
            continue
        for item in data:
            key, _, value = item.partition(b"=")
            if (
                key in (b"SteamAppId", b"SteamGameId", b"STEAM_COMPAT_APP_ID")
                and value.isdigit()
                and value != b"0"
            ):
                found.setdefault(value.decode(), set()).add(int(env.parent.name))
    if appid:
        return {
            "appid": appid,
            "pids": sorted(found.get(appid, [])),
            "state": "running" if appid in found else "not_running",
        }
    return {"apps": [{"appid": k, "pids": sorted(v)} for k, v in sorted(found.items())]}


def diagnostics(target):
    result = {"target": target, "status": status(), "findings": []}
    if target == "system":
        result["proton"] = proton()
    elif target == "decky":
        result["plugins"] = []
        for package in sorted((HOME / "homebrew/plugins").glob("*/package.json")):
            try:
                p = json.loads(package.read_text())
                result["plugins"].append(
                    {
                        "name": p.get("name"),
                        "version": p.get("version"),
                        "bundled_renderer": p.get("bundled_renderer", {}).get(
                            "version"
                        ),
                    }
                )
            except (OSError, ValueError, AttributeError):
                continue
        renderer = HOME / ".local/share/mako-render/active-renderer.json"
        try:
            result["mako_renderer"] = json.loads(renderer.read_text()).get("version")
        except (OSError, ValueError):
            result["mako_renderer"] = None
        for plugin in result["plugins"]:
            expected = plugin.get("bundled_renderer")
            if expected and result["mako_renderer"] != expected:
                result["findings"].append(
                    {
                        "kind": "renderer_version_mismatch",
                        "expected": expected,
                        "installed": result["mako_renderer"],
                    }
                )
    else:
        if not target.isdecimal():
            raise ValueError("Expected AppID, system or decky")
        try:
            mapping = vdf(STEAM / "config/config.vdf")
            for key in (
                "installconfigstore",
                "software",
                "valve",
                "steam",
                "compattoolmapping",
            ):
                mapping = mapping.get(key, {})
            result["selected_proton"] = mapping.get(target, mapping.get("0", {})).get(
                "name"
            )
        except (OSError, ValueError, AttributeError, StopIteration):
            result["selected_proton"] = None
        renderer_state = []
        pids = set(running(target)["pids"])
        for path in (HOME / ".config/mako-render/runtime-state").glob("*.json"):
            try:
                value = json.loads(path.read_text())
                if value.get("pid") in pids and isinstance(
                    value.get("frame_generation_active"), bool
                ):
                    process = Path("/proc") / str(value["pid"]) / "stat"
                    ticks = int(process.read_text().rsplit(")", 1)[1].split()[19])
                    if ticks == value.get("process_start_ticks"):
                        renderer_state.append(
                            {
                                k: value.get(k)
                                for k in (
                                    "pid",
                                    "phase",
                                    "frame_generation_active",
                                    "updated_unix_ms",
                                )
                            }
                        )
            except (OSError, ValueError, TypeError, IndexError):
                continue
        result["mako_runtime"] = renderer_state
        result.update(
            game=games(target),
            running=running(target),
            proton=proton(),
            transactions=[i for i in history() if i.get("appid") == target],
        )
        try:
            result["proton_log"] = logs(target, 120)
        except ValueError:
            result["proton_log"] = None
    return result


def ensure_closed(appid):
    if appid and running(appid)["state"] != "not_running":
        raise ValueError("Exit the game first")


def replace(src, dst, mode, expected):
    dst.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".codex-", dir=dst.parent)
    os.close(fd)
    tmp = Path(tmp)
    try:
        shutil.copyfile(src, tmp)
        tmp.chmod(mode & 0o777)
        if digest(tmp) != expected:
            raise ValueError("Copy checksum mismatch")
        os.replace(tmp, dst)
    finally:
        tmp.unlink(missing_ok=True)


def journal(root, data):
    temp = root / "manifest.tmp"
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp, root / "manifest.json")
    if os.name != "nt":
        fd = os.open(root, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def checksum(path):
    if not path.exists():
        return None
    if not path.is_file():
        raise ValueError(f"Expected file: {path}")
    return digest(path)


def change(
    path,
    tx=None,
    folder=False,
    source="",
    version="",
    appid="",
    expected=None,
    build="",
    restore_from=None,
):
    if build:
        matches = [
            x for x in games(appid)["apps"] if x["appid"] == appid and x["installed"]
        ]
        if (
            len(matches) != 1
            or matches[0]["folder"] != path
            or matches[0]["build"] != build
        ):
            raise ValueError("Build or directory changed")
    if restore_from:
        old = opdir(restore_from)
        manifest = json.loads((old / "manifest.json").read_text(encoding="utf-8"))
        if manifest["state"] != "backup":
            raise ValueError("Use rollback for a modification")
        appid = manifest.get("appid", "")
        pairs = [
            (writable(item["path"]), old / str(i))
            for i, item in enumerate(manifest["files"])
        ]
        expected = {str(i): item["before"] for i, item in enumerate(manifest["files"])}
        inbox = old
        tx = stage()["tx"]
        source = "restore " + restore_from
    elif not tx:
        tx = stage()["tx"]
        pairs = [(p, None) for p in files(path)]
    else:
        inbox = opdir(tx) / "in"
        receipt = opdir(tx) / "manifest.json"
        if (
            receipt.exists()
            and json.loads(receipt.read_text()).get("state") != "staging"
        ):
            raise ValueError("Transaction already used")
        plan_path = opdir(tx) / "upload-plan.json"
        if plan_path.exists():
            plan = json.loads(plan_path.read_text())
            if (
                plan["path"] != str(writable(path))
                or plan["folder"] != folder
                or plan["expected"] != expected
            ):
                raise ValueError("Upload plan mismatch")
            for name, before in plan["before"].items():
                dest = writable(Path(path) / name if folder else path)
                if checksum(dest) != before:
                    raise ValueError("Destination changed after upload preview")
        staged = sorted(inbox.rglob("*"))
        if any(p.is_symlink() for p in staged):
            raise ValueError("Unexpected symlink")
        payload = [p for p in staged if p.is_file()]
        if (
            not payload
            or {p.relative_to(inbox).as_posix(): digest(p) for p in payload} != expected
        ):
            raise ValueError("Uploaded files do not match local checksums")
        if not folder and len(payload) != 1:
            raise ValueError("Expected one file")
        dest = writable(path)
        if folder and not dest.is_dir():
            raise ValueError("Destination directory does not exist")
        pairs = [
            (writable(dest / p.relative_to(inbox) if folder else dest), p)
            for p in payload
        ]
    ensure_closed(appid)
    root = opdir(tx)
    data = dict(
        tx=tx,
        source=source,
        version=version,
        appid=appid,
        build=build,
        state="preparing",
        files=[],
        created_dirs=[],
    )
    journal(root, data)
    for idx, (dst, src) in enumerate(pairs):
        before = checksum(dst)
        mode = stat.S_IMODE(dst.stat().st_mode) if before else 0o644
        if before:
            save = root / str(idx)
            shutil.copy2(dst, save)
            if digest(save) != before:
                raise ValueError(f"Backup changed: {dst}")
        if src:
            for directory in dst.parents:
                if directory.exists():
                    break
                if str(directory) not in data["created_dirs"]:
                    data["created_dirs"].append(str(directory))
        data["files"].append(
            dict(
                path=str(dst),
                before=before,
                mode=mode,
                after=expected[src.relative_to(inbox).as_posix()] if src else None,
            )
        )
    data["state"] = "pending" if expected else "backup"
    journal(root, data)
    if expected:
        ensure_closed(appid)
        for (dst, src), entry in zip(pairs, data["files"]):
            if checksum(writable(dst)) != entry["before"]:
                raise ValueError(f"File changed during update: {dst}")
            replace(src, dst, entry["mode"], entry["after"])
            if digest(dst) != entry["after"]:
                raise ValueError(f"Checksum mismatch: {dst}")
        data["state"] = "applied"
        journal(root, data)
        shutil.rmtree(root / "in")
    return data


def restore(tx):
    return change("", restore_from=tx)


def rollback(tx):
    root = opdir(tx)
    data = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    if data["state"] not in ("applied", "pending", "rolled_back"):
        raise ValueError("No changes to roll back. Manual backups are available by ID.")
    ensure_closed(data["appid"])
    edits = []
    for idx, entry in enumerate(data["files"]):
        p = writable(entry["path"])
        current = checksum(p)
        if current == entry["before"]:
            continue
        if current != entry["after"] or data["state"] == "rolled_back":
            raise ValueError(f"Rollback conflict: {p}")
        saved = root / str(idx)
        if entry["before"] and digest(saved) != entry["before"]:
            raise ValueError("Backup damaged")
        edits.append((p, saved, entry))
    for p, saved, e in edits:
        if checksum(checked(p)) != e["after"]:
            raise ValueError(f"Rollback conflict: {p}")
        if e["before"]:
            replace(saved, p, e["mode"], e["before"])
        else:
            p.unlink()
    for directory in sorted(data["created_dirs"], key=len, reverse=True):
        try:
            checked(directory).rmdir()
        except OSError:
            pass
    data["state"] = "rolled_back"
    journal(root, data)
    return data


def history():
    result = []
    for path in sorted(
        STATE.glob("*/manifest.json"), key=lambda p: p.stat().st_mtime, reverse=True
    ):
        try:
            result.append(
                {
                    k: v
                    for k, v in json.loads(path.read_text(encoding="utf-8")).items()
                    if k != "files"
                }
            )
        except (OSError, ValueError, AttributeError):
            result.append(
                {
                    "tx": path.parent.name,
                    "state": "unreadable",
                    "source": "",
                    "appid": "",
                }
            )
    return result


@contextmanager
def lock():
    import fcntl

    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (STATE / "lock").open("a") as f:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
