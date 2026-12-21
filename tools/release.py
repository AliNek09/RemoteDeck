"""Build a source-only release from an explicit inventory."""

import hashlib
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.2.0"
FILES = (
    ".gitattributes",
    ".gitignore",
    ".github/workflows/tests.yml",
    "AGENTS.md",
    "LICENSE",
    "README.md",
    "assets/remotedeck-cover.png",
    "deck",
    "deck.ps1",
    "bridge/__init__.py",
    "bridge/bootstrap.py",
    "bridge/cli.py",
    "bridge/features.py",
    "bridge/lifecycle.py",
    "bridge/mcp_server.py",
    "requirements-mcp.txt",
    "CHANGELOG.md",
    "docs/workflows.md",
    "skills/remotedeck-backup/SKILL.md",
    "skills/remotedeck-control/SKILL.md",
    "skills/remotedeck-modding/SKILL.md",
    "skills/remotedeck-performance/SKILL.md",
    "skills/remotedeck-setup/SKILL.md",
    "skills/remotedeck-troubleshooting/SKILL.md",

    "bridge/connect.py",
    "bridge/install.sh",
    "bridge/ops.py",
    "bridge/plugins.py",
    "bridge/profiles.py",
    "bridge/visual.py",
    "bridge/worker.py",
    "docs/agent-install.md",
    "docs/configuration.md",
    "docs/extensions.md",
    "examples/health/main.py",
    "examples/health/plugin.toml",
    "tests/test_bridge.py",
    "tests/test_features.py",
    "tests/test_release.py",
    "tools/release.py",
)


def main():
    folder = ROOT / "dist"
    folder.mkdir(exist_ok=True)
    package = f"remotedeck-{VERSION}"
    output = folder / f"{package}.zip"
    temp = output.with_suffix(".tmp")
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(FILES):
                source = ROOT / name
                if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
                    raise ValueError(f"Invalid release file: {name}")
                data = source.read_bytes()
                if source.suffix != ".png":
                    data = data.replace(b"\r\n", b"\n")
                if (b"PRIVATE KEY" + b"-----") in data:
                    raise ValueError(f"Private key marker in release file: {name}")
                entry = zipfile.ZipInfo(f"{package}/{name}")
                entry.create_system = 3
                entry.external_attr = (
                    stat.S_IFREG | (0o755 if name == "deck" else 0o644)
                ) << 16
                archive.writestr(entry, data, compress_type=zipfile.ZIP_DEFLATED)
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
    sha = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".zip.sha256").write_text(
        f"{sha}  {output.name}\n", encoding="ascii"
    )
    print(output)


if __name__ == "__main__":
    main()
