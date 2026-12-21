"""Build a source-only release from an explicit inventory."""

import hashlib
import runpy
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
VERSION = runpy.run_path(str(ROOT / "bridge/__init__.py"))["__version__"]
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
    "requirements-ui.txt",
    "bridge/ui_server.py",
    "bridge/ui_agents.py",
    "bridge/ui_proxy.py",
    "bridge/ui_tools.py",
    "docs/ui.md",
    "start-remotedeck.cmd",
    "start-remotedeck.sh",
    "web/package.json",
    "web/package-lock.json",
    "web/index.html",
    "web/src/main.tsx",
    "web/src/Surface.tsx",
    "web/src/i18n.ts",
    "web/src/style.css",
    "web/dist/index.html",
    "tests/test_ui.py",
    "tests/ui_fixture.py",
    "web/playwright.config.ts",
    "web/tests/ui.spec.ts",
    "requirements-visual.txt",
    "CHANGELOG.md",
    "docs/workflows.md",
    "docs/architecture.md",
    "skills/remotedeck-backup/SKILL.md",
    "skills/remotedeck-control/SKILL.md",
    "skills/remotedeck-modding/SKILL.md",
    "skills/remotedeck-performance/SKILL.md",
    "skills/remotedeck-setup/SKILL.md",
    "skills/remotedeck-troubleshooting/SKILL.md",
    "bridge/connect.py",
    "bridge/client.py",
    "bridge/session.py",
    "bridge/protocol.py",
    "bridge/runtime.py",
    "bridge/metrics.py",
    "bridge/benchmark_runtime.py",
    "bridge/display.py",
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
    "tests/test_runtime.py",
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
            assets = tuple(
                str(path.relative_to(ROOT)).replace("\\", "/")
                for path in (ROOT / "web/dist/assets").iterdir()
                if path.is_file() and path.suffix in (".js", ".css")
            )
            if not assets:
                raise ValueError("Build the web frontend before packaging")
            for name in sorted((*FILES, *assets)):
                source = ROOT / name
                if source.is_symlink() or not source.resolve().is_relative_to(ROOT):
                    raise ValueError(f"Invalid release file: {name}")
                data = source.read_bytes()
                if source.suffix != ".png" and not name.startswith("web/dist/assets/"):
                    data = data.replace(b"\r\n", b"\n")
                if (b"PRIVATE KEY" + b"-----") in data:
                    raise ValueError(f"Private key marker in release file: {name}")
                entry = zipfile.ZipInfo(f"{package}/{name}")
                entry.create_system = 3
                entry.external_attr = (
                    stat.S_IFREG
                    | (0o755 if name in ("deck", "start-remotedeck.sh") else 0o644)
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
