import base64
import subprocess
import os
import shutil
import tempfile
import unittest
import zipfile
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from bridge import bootstrap, connect as c, profiles, worker as w
from bridge.ops import unpack


class BridgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root / "игра с пробелами"
        self.game.mkdir()
        change = patch.multiple(
            w, STATE=self.root / "state", HOME=self.root, STEAM=self.root / "Steam"
        )
        change.start()
        self.addCleanup(change.stop)

    def prepare(self, content):
        stage = w.stage()
        expected = {}
        for name, txt in content.items():
            f = Path(stage["path"]) / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(txt)
            expected[name] = w.digest(f)
        return dict(path=str(self.game), tx=stage["tx"], folder=True, expected=expected)

    def test_rollback(self):
        p = self.game / "old"
        p.write_text("x")
        op = w.change(**self.prepare({"old": "y", "mods/файл.ini": "z"}))
        self.assertEqual(p.read_text(), "y")
        self.assertEqual((self.game / "mods/файл.ini").read_text(), "z")
        w.rollback(op["tx"])
        w.rollback(op["tx"])
        self.assertEqual(p.read_text(), "x")
        self.assertFalse((self.game / "mods").exists())

    def test_manual_restore(self):
        p = self.game / "save.sav"
        p.write_text("save1")
        snapshot = w.change(str(self.game))
        p.write_text("save2")
        restored = w.restore(snapshot["tx"])
        self.assertEqual(p.read_text(), "save1")
        w.rollback(restored["tx"])
        self.assertEqual(p.read_text(), "save2")

    def test_external_edit(self):
        tx = w.change(**self.prepare({"a": "one", "b": "two"}))["tx"]
        (self.game / "b").write_text("new user data")
        with self.assertRaisesRegex(ValueError, "conflict"):
            w.rollback(tx)
        self.assertEqual((self.game / "a").read_text(), "one")
        self.assertEqual((self.game / "b").read_text(), "new user data")

    def test_interrupted_transfer(self):
        args = self.prepare({"a": "abc"})
        (w.opdir(args["tx"]) / "in" / "a").write_text("ab")
        with self.assertRaisesRegex(ValueError, "checksums"):
            w.change(**args)
        self.assertEqual(list(self.game.iterdir()), [])

    def test_interrupted_install(self):
        args = self.prepare({"a": "abc", "b": "def"})
        original = w.replace

        def fail_second(src, dst, *rest):
            if dst.name == "b":
                raise ConnectionError("disconnect")
            original(src, dst, *rest)

        with (
            patch.object(w, "replace", fail_second),
            self.assertRaises(ConnectionError),
        ):
            w.change(**args)
        self.assertEqual(w.history()[0]["state"], "pending")
        w.rollback(args["tx"])
        self.assertEqual(list(self.game.iterdir()), [])

    def test_no_directory_escape(self):
        with self.assertRaises(ValueError):
            w.checked(self.game / "../other")
        with self.assertRaises(ValueError):
            w.opdir("../state")
        with self.assertRaises(ValueError):
            w.checked(w.HOME / ".ssh/authorized_keys")

    def test_zip(self):
        for name in ("../../x", r"..\x", "C:/x", "/etc/x"):
            with zipfile.ZipFile(self.root / "mod.zip", "w") as f:
                f.writestr(name, "x")
            with self.assertRaises(ValueError):
                unpack(self.root / "mod.zip", self.game)
        with zipfile.ZipFile(self.root / "mod.zip", "w") as f:
            f.writestr("Data/test.txt", "x")
        unpack(self.root / "mod.zip", self.game)
        self.assertEqual((self.game / "Data/test.txt").read_text(), "x")

    def test_multiple_libraries_and_prefix(self):
        lib = w.STEAM / "steamapps"
        lib.mkdir(parents=True)
        sd = self.root / "SD card"
        (lib / "libraryfolders.vdf").write_text(
            '"libraryfolders" { "1" { "path" "' + sd.as_posix() + '" } }'
        )
        (sd / "steamapps/common/Some Game").mkdir(parents=True)
        (sd / "steamapps/appmanifest_77.acf").write_text(
            '"AppState" { "appid" "77" "name" "My Game" "installdir" "Some Game" "buildid" "9" }'
        )
        prefix = lib / "compatdata/77/pfx"
        prefix.mkdir(parents=True)
        game = w.games("77")["apps"][0]
        self.assertEqual(game["build"], "9")
        self.assertEqual(game["prefixes"], [str(prefix.resolve())])
        self.assertTrue(game["installed"])
        with self.assertRaisesRegex(ValueError, "Build"):
            w.change(game["folder"], appid="77", build="10")

    def test_steam_log(self):
        log = self.root / "remote.txt"

        def entry(t, ip):
            log.write_text(
                f"[{t:%Y-%m-%d %H:%M:%S}] Received broadcast message from client 123 (steamdeck): {ip}:27036\n"
            )

        entry(datetime.now(), "192.168.77.101")
        self.assertEqual(
            c.latest(log, profiles.network("192.168.77.0/24")), "192.168.77.101"
        )
        entry(datetime.now() - timedelta(hours=1), "192.168.77.101")
        self.assertIsNone(c.latest(log, profiles.network("192.168.77.0/24")))
        entry(datetime.now(), "10.0.0.1")
        self.assertIsNone(c.latest(log, profiles.network("192.168.77.0/24")))

    def test_pin_mismatch_no_login(self):
        d = c.Device("192.168.77.101", state=self.root)
        k = base64.b64encode(b"test").decode()
        with (
            patch.object(d, "candidate", return_value=k),
            patch.object(d, "run") as login,
        ):
            with self.assertRaises(ValueError):
                d.pair("SHA256:no")
            self.assertFalse(d.pin.exists())
            d.pin.write_text("original")
            with self.assertRaises(ValueError):
                d.pair(c.fingerprint(k))
            self.assertEqual(d.pin.read_text(), "original")
            login.assert_not_called()

    @unittest.skipUnless(
        os.name != "nt" and shutil.which("bash"), "Requires POSIX Bash"
    )
    def test_template(self):
        script = (c.ROOT / "bridge/install.sh").read_text()
        for body in [
            script,
            script.split("<<'RUN'\n")[1].split("\nRUN\n")[0],
            script.split("<<'REMOVE'\n")[1].split("\nREMOVE\n")[0],
        ]:
            subprocess.run(["bash", "-n"], input=body, text=True, check=True)
        self.assertIn("AllowUsers deck@$lan", script)
        self.assertIn("NoNewPrivileges=yes", script)

    def test_bootstrap(self):
        raw = b"\x00\x00\x00\x0bssh-ed25519\x00\x00\x00\x20" + bytes(32)
        key = "ssh-ed25519 " + base64.b64encode(raw).decode()
        rendered = bootstrap.render(key, "10.33.0.5", "10.33.0.0/23", 3015)
        self.assertIn(b"pc=10.33.0.5\nlan=10.33.0.0/23\nport=3015", rendered)
        with self.assertRaises(ValueError):
            bootstrap.render(key, "8.8.8.8", "10.33.0.0/23", 3015)
        with self.assertRaises(ValueError):
            bootstrap.render("ssh-ed25519 invalid", "10.33.0.5", "10.33.0.0/23", 3015)
