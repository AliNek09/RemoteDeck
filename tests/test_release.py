import argparse
import base64
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from bridge import connect, plugins, profiles, worker
from bridge.cli import handle, parser
from bridge.ops import pull, upload


class LocalDeck:
    """Exercise real ZIP exchange, hashing and journal code without SSH."""

    def rpc(self, action, **kwargs):
        result = getattr(worker, action)(**kwargs)
        if action == "stage":
            result["path"] = Path(result["path"]).as_posix()
        return result

    def upload_batch(self, items):
        import shutil

        for local, remote in items:
            shutil.copyfile(local, remote)

    def download_batch(self, items):
        for local, remote in items:
            shutil.copyfile(remote, local)

    def transfer(self, local, remote, pull=False):
        source, target = (remote, local) if pull else (local, remote)
        shutil.copyfile(source, target)


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="Bridge Ω ")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        patcher = patch.object(profiles, "base", return_value=self.root / "config")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_profile_isolation_and_ip_override(self):
        def keygen(command, **_):
            identity = Path(command[-1])
            identity.write_text("fixture")
            identity.with_suffix(".pub").write_text("fixture")

        with patch.object(profiles.subprocess, "run", side_effect=keygen):
            profiles.initialize("one", "172.20.0.5", "172.20.0.0/24", 2022)
            profiles.initialize("two", "10.30.0.5", "10.30.0.0/24", 3040)
        state, settings = profiles.profile("one")
        other, other_settings = profiles.profile("two")
        self.assertNotEqual(state, other)
        self.assertEqual(other_settings["port"], 3040)
        (state / "address").write_text("172.20.0.7")
        self.assertEqual(connect.discover(None, state, settings), "172.20.0.7")
        self.assertEqual(connect.discover("172.20.0.8", state, settings), "172.20.0.8")
        with self.assertRaises(ValueError):
            connect.discover("10.30.0.8", state, settings)
        with self.assertRaises(ValueError):
            profiles.directory("../bad")

    def test_locate_matches_only_pinned_key(self):
        expected = base64.b64encode(b"pinned host key").decode()
        other = base64.b64encode(b"other host key").decode()
        pin = self.root / "known_hosts"
        pin.write_text(f"{connect.ALIAS} ssh-ed25519 {expected}\n")
        cached = self.root / "address"
        cached.write_text("10.20.30.1")
        settings = {"lan": "10.20.30.0/29", "port": 2022}

        def scanner(command, **kwargs):
            self.assertEqual(command[0], "ssh-keyscan")
            self.assertEqual(
                kwargs["input"].splitlines(), [f"10.20.30.{i}" for i in range(1, 7)]
            )
            output = f"[10.20.30.2]:2022 ssh-ed25519 {other}\n[10.20.30.5]:2022 ssh-ed25519 {expected}\n"
            return subprocess.CompletedProcess(command, 0, stdout=output)

        with (
            patch.object(connect.subprocess, "run", side_effect=scanner),
            patch.object(
                connect.Device, "run", return_value=b"deck\n", autospec=True
            ) as login,
        ):
            result = connect.locate(self.root, settings, self.root / "identity")
            self.assertEqual(result["ip"], "10.20.30.5")
            self.assertEqual(login.call_args.args[0].ip, "10.20.30.5")
            self.assertEqual(cached.read_text().strip(), "10.20.30.5")
        self.assertEqual(pin.read_text(), f"{connect.ALIAS} ssh-ed25519 {expected}\n")

    def test_locate_no_match_does_not_update_pin_or_address(self):
        expected = base64.b64encode(b"pinned host key").decode()
        pin = self.root / "known_hosts"
        pin.write_text(f"{connect.ALIAS} ssh-ed25519 {expected}\n")
        cached = self.root / "address"
        cached.write_text("10.20.30.1")
        settings = {"lan": "10.20.30.0/29", "port": 2022}
        with (
            patch.object(
                connect.subprocess,
                "run",
                return_value=subprocess.CompletedProcess([], 1, stdout=""),
            ),
            patch.object(connect.Device, "run") as login,
        ):
            with self.assertRaisesRegex(ValueError, "not found"):
                connect.locate(self.root, settings, self.root / "identity")
            login.assert_not_called()
        self.assertEqual(cached.read_text(), "10.20.30.1")
        self.assertEqual(pin.read_text(), f"{connect.ALIAS} ssh-ed25519 {expected}\n")
        with self.assertRaisesRegex(ValueError, "subnet"):
            connect.locate(self.root, settings, self.root / "identity", "10.20.31.0/29")

    def test_transfer_and_rollback_unicode_overlay(self):
        home = self.root / "deck"
        live = home / "game"
        live.mkdir(parents=True)
        (live / "файл.txt").write_bytes(b"original")
        local = self.root / "upload"
        local.mkdir()
        (local / "файл.txt").write_bytes(b"new")
        (local / "new.txt").write_bytes(b"new file")
        dev = LocalDeck()
        with patch.multiple(worker, HOME=home, STATE=home / "state"):
            tx = upload(dev, local, str(live))
            result = self.root / "downloaded"
            pull(dev, str(live), result)
            self.assertEqual((result / "файл.txt").read_bytes(), b"new")
            worker.rollback(tx["tx"])
            self.assertEqual((live / "файл.txt").read_bytes(), b"original")
            self.assertFalse((live / "new.txt").exists())

    def test_native_scp_uses_relative_bundle_filename(self):
        dev = connect.Device("10.1.0.20", state=self.root, port=3040)
        bundle = self.root / "bundle.zip"
        with patch.object(dev, "options", return_value=["-o", "Port=3040"]):
            with patch.object(connect.subprocess, "run") as run:
                remote = str(PurePosixPath("/home/deck/in.zip"))
                dev.transfer(bundle, remote)
                args, kwargs = run.call_args
        self.assertEqual(
            args[0][-2:], ["bundle.zip", "deck@10.1.0.20:/home/deck/in.zip"]
        )
        self.assertEqual(kwargs["cwd"], self.root)

    def test_plugin_install_enable_and_run(self):
        template = self.root / "plugin"
        template.mkdir()
        (template / "plugin.toml").write_text(
            'id="example"\napi=1\nentry="main.py"\n[commands]\ncheck="check"\n'
        )
        (template / "main.py").write_text(
            "import os,sys\nfrom pathlib import Path\n"
            'Path("receipt").write_text(os.environ["DECK_BRIDGE_PROFILE"] + ":" + sys.argv[2])\n'
        )
        self.assertFalse(plugins.install(template)["enabled"])
        request = argparse.Namespace(
            action="run", id="example", command="check", args=["my value"]
        )
        with self.assertRaises(ValueError):
            plugins.manage(request, "home")
        plugins.manage(argparse.Namespace(action="enable", id="example"), "home")
        plugins.manage(request, "home")
        self.assertEqual(
            (plugins.catalog() / "example" / "receipt").read_text(), "home:my value"
        )

    def test_recipe_previews_and_rejects_plugin_install(self):
        steps = [["doctor"], ["plugin", "run", "health", "report"]]
        command = parser().parse_args(["recipe", "run", "check"])
        with patch.object(
            profiles,
            "profile",
            return_value=(self.root, {"recipes": {"check": {"steps": steps}}}),
        ):
            self.assertEqual(handle(command)["steps"], steps)
            steps.append(["plugin", "install", "other"])
            with self.assertRaises(ValueError):
                handle(command)

    @unittest.skipUnless(shutil.which("pwsh"), "PowerShell 7.4+ is unavailable")
    def test_windows_launcher(self):
        if os.name != "nt":
            self.skipTest("Native Windows launcher")
        result = subprocess.run(
            ["pwsh", "-NoProfile", "-File", str(profiles.ROOT / "deck.ps1"), "--help"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("RemoteDeck", result.stdout)
