"""Optional workflows built on existing profile, transfer and observation APIs."""

import csv
import html
import hashlib
import json
import re
import shutil
import uuid
from pathlib import Path

from . import profiles
from .ops import pull


def skills(a):
    root = profiles.ROOT / "skills"
    names = sorted(p.name for p in root.iterdir() if (p / "SKILL.md").is_file())
    if a.action == "list":
        return names
    target = (
        profiles.ROOT / (".claude" if a.agent == "claude" else ".agents") / "skills"
    )
    conflicts = []
    for name in names:
        source = root / name / "SKILL.md"
        dest = target / name / "SKILL.md"
        marker = dest.parent / ".remotedeck-skill-sha256"
        if dest.is_symlink() or dest.parent.is_symlink() or marker.is_symlink():
            conflicts.append(name)
            continue
        current = (
            hashlib.sha256(dest.read_bytes()).hexdigest() if dest.is_file() else None
        )
        incoming = hashlib.sha256(source.read_bytes()).hexdigest()
        if (
            dest.exists()
            and current != incoming
            and (not marker.exists() or marker.read_text().strip() != current)
        ):
            conflicts.append(name)
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        marker.write_text(incoming + "\n")
    return {"skills": names, "conflicts": conflicts, "directory": str(target)}


def saves(dev, settings, a):
    if a.action == "restore":
        records = [
            r
            for r in dev.rpc("history")
            if r["tx"] == a.identifier
            and r["state"] == "backup"
            and r["source"] == "saves"
        ]
        if len(records) != 1:
            raise ValueError("Unknown save backup")
        return dev.rpc("restore", tx=a.identifier) if a.apply else records[0]
    appid = a.identifier
    if not appid.isdecimal():
        raise ValueError("Expected AppID")
    if a.action == "list":
        return [
            r
            for r in dev.rpc("history")
            if r["appid"] == appid and r["source"] == "saves"
        ]
    paths = settings.get("saves", {}).get(appid, {}).get("paths", [])
    result = dev.rpc("save_scan", appid=appid, paths=paths)
    if a.action == "scan" or not a.apply:
        return result
    if not result["paths"]:
        raise ValueError("No save paths detected; configure paths in profile")
    backup = dev.rpc("save_backup", appid=appid, paths=result["paths"])
    if a.to:
        backup["pc_copy"] = pull(dev, None, a.to, save_id=backup["tx"])
    return backup


def run_dir(dev, ident):
    if not re.fullmatch(r"[0-9a-f]{32}", ident):
        raise ValueError("Invalid benchmark ID")
    return dev.state / "benchmarks" / ident


def benchmark(dev, a):
    if a.action == "import":
        if not a.identifier.isdecimal():
            raise ValueError("Expected AppID")
        source = Path(a.file)
        if source.suffix.lower() != ".csv" or not source.is_file():
            raise ValueError("Expected a benchmark CSV")
        ident = uuid.uuid4().hex
        root = run_dir(dev, ident)
        (root / "logs").mkdir(parents=True, mode=0o700)
        shutil.copyfile(source, root / "logs" / "imported.csv")
        (root / "run.json").write_text(
            json.dumps({"appid": a.identifier, "label": a.label, "imported": True})
        )
        a.identifier = ident
        a.action = "collect"
    if a.action == "prepare":
        if not a.identifier.isdecimal() or not 5 <= a.duration <= 600:
            raise ValueError("Expected AppID and duration 5–600 seconds")
        if not any(
            g["appid"] == a.identifier and g["installed"]
            for g in dev.rpc("games", query=a.identifier)["apps"]
        ):
            raise ValueError("Game is not installed")
        game = next(
            g
            for g in dev.rpc("games", query=a.identifier)["apps"]
            if g["appid"] == a.identifier and g["installed"]
        )
        ident = uuid.uuid4().hex
        root = run_dir(dev, ident)
        remote = f"/home/deck/.cache/remotedeck-benchmarks/{ident}"
        dev.run(["mkdir", "-p", "-m", "700", remote])
        root.mkdir(parents=True, mode=0o700)
        result = {
            "id": ident,
            "appid": a.identifier,
            "label": a.label,
            "duration": a.duration,
            "build": game.get("build"),
            "remote": remote,
            "launch_fragment": f"MANGOHUD=1 MANGOHUD_CONFIG=read_cfg,output_folder={remote},log_duration={a.duration},log_interval=0,permit_upload=0,upload_logs=0,control=remotedeck-{ident}-%p",
        }
        (root / "run.json").write_text(json.dumps(result), encoding="utf-8")
        return result
    root = run_dir(dev, a.identifier)
    if a.action == "compare":
        results = [
            json.loads((r / "summary.json").read_text())
            for r in (root, run_dir(dev, a.other))
        ]
        if results[0]["appid"] != results[1]["appid"]:
            raise ValueError("Compare runs of the same game")
        for result in results:
            result["comparison_warnings"] = []
        for field in ("build", "source"):
            if results[0].get(field) != results[1].get(field):
                for result in results:
                    result["comparison_warnings"].append(f"Different {field}")

        return results
    config = json.loads((root / "run.json").read_text())
    if a.action == "cancel":
        return dev.rpc("benchmark_cancel", run_id=a.identifier)
    if a.action == "record":
        if dev.rpc("running", appid=config["appid"])["state"] != "running":
            raise ValueError("Launch the prepared game first")
        if (root / "telemetry.json").exists():
            raise ValueError("Run already recorded; prepare a new run")
        data = dev.rpc(
            "benchmark_record",
            appid=config["appid"],
            run_id=a.identifier,
            seconds=config["duration"],
        )
        (root / "telemetry.json").write_text(json.dumps(data), encoding="utf-8")
        return {"id": a.identifier, "samples": len(data)}
    folder = root / "logs"
    if not folder.exists():
        try:
            pull(dev, config["remote"], folder)
        except (ValueError, SystemExit) as error:
            raise ValueError(
                "Benchmark logs not collected; retry after checking the recorder"
            ) from error
    frames = []
    for path in folder.glob("*.csv"):
        if path.name.endswith("_summary.csv"):
            continue
        with path.open(encoding="utf-8", errors="replace") as file:
            lines = file.readlines()
        for i, line in enumerate(lines):
            if (
                "frametime" in line.lower() and "fps" in line.lower()
            ) or "frame time (ms)" in line.lower():
                for row in csv.DictReader(lines[i:]):
                    try:
                        value = float(
                            next(
                                v
                                for k, v in row.items()
                                if k
                                and k.strip().lower()
                                in ("frametime", "frame time (ms)")
                            )
                        )
                        if 0 < value < 10000:
                            frames.append(value)
                    except (KeyError, ValueError, TypeError, StopIteration):
                        continue
                break
    telemetry = (
        json.loads((root / "telemetry.json").read_text())
        if (root / "telemetry.json").exists()
        else [
            json.loads(line)
            for line in (folder / "samples.jsonl").read_text().splitlines()
        ]
        if (folder / "samples.jsonl").is_file()
        else []
    )
    watts = [s["battery_watts"] for s in telemetry if s["battery_watts"] is not None]

    def average(key):
        values = [sample[key] for sample in telemetry if sample.get(key) is not None]
        return sum(values) / len(values) if values else None

    slow = sorted(frames, reverse=True)[: max(1, len(frames) // 100)]
    result = {
        "id": a.identifier,
        "appid": config["appid"],
        "label": config["label"],
        "samples": len(frames),
        "average_fps": 1000 * len(frames) / sum(frames) if frames else None,
        "one_percent_low": 1000 * len(slow) / sum(slow) if slow else None,
        "battery_watts": sum(watts) / len(watts) if watts else None,
        "build": config.get("build"),
        "cpu_temp_c": average("cpu_temp_c"),
        "gpu_temp_c": average("gpu_temp_c"),
        "gpu_clock_mhz": average("gpu_clock_mhz"),
        "estimated_battery_hours": average("battery_energy_wh")
        / average("battery_watts")
        if average("battery_energy_wh") is not None and average("battery_watts")
        else None,
        "rendered_fps": None,
        "generated_fps": None,
        "source": "Imported benchmark frame time"
        if config.get("imported")
        else "MangoHud frametime; pipeline stage unknown",
        "partial": not bool(frames),
    }
    (root / "summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    with (root / "summary.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=result.keys())
        writer.writeheader()
        writer.writerow(result)
    (root / "report.html").write_text(
        "<html><meta charset='utf-8'><title>RemoteDeck benchmark</title><pre>"
        + html.escape(json.dumps(result, indent=2))
        + "</pre></html>",
        encoding="utf-8",
    )
    return result
