import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from bridge.protocol import receive, send
from bridge.session import runtime_bytes


class RuntimeTests(unittest.TestCase):
    def test_binary_roundtrip(self):
        stream = io.BytesIO()
        send(stream, {"id": 1}, b"\x00\xff")
        stream.seek(0)
        self.assertEqual(receive(stream), ({"id": 1}, b"\x00\xff"))

    def test_rejects_invalid_header(self):
        with self.assertRaises(ValueError):
            receive(io.BytesIO(b"\xff\xff\xff\xff"))

    def test_skill_upgrade_preserves_user_edits(self):
        from types import SimpleNamespace
        from unittest.mock import patch
        from bridge import features, profiles

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "skills/example/SKILL.md"
            source.parent.mkdir(parents=True)
            source.write_text("one")
            args = SimpleNamespace(action="install", agent="codex")
            with patch.object(profiles, "ROOT", root):
                features.skills(args)
                target = root / ".agents/skills/example/SKILL.md"
                source.write_text("two")
                features.skills(args)
                self.assertEqual(target.read_text(), "two")
                target.write_text("custom")
                source.write_text("three")
                self.assertEqual(features.skills(args)["conflicts"], ["example"])
                self.assertEqual(target.read_text(), "custom")

    def test_approved_overlay_rejects_changed_destination(self):
        from unittest.mock import patch
        from bridge import worker

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "config.ini"
            target.write_text("original")
            with (
                patch.object(worker, "writable", side_effect=lambda path: Path(path)),
                patch.object(worker, "ensure_closed"),
                patch.object(worker, "stage") as stage,
            ):
                approved = worker.overlay_snapshot(str(root), ["config.ini"])
                target.write_text("owner edit")
                with self.assertRaisesRegex(ValueError, "Destination changed"):
                    worker.upload_plan(
                        str(root),
                        True,
                        {"config.ini": "new_hash"},
                        {"config.ini": 5},
                        approved_before=approved,
                    )
                stage.assert_not_called()
                self.assertEqual(target.read_text(), "owner edit")

    def test_runtime_package_starts(self):
        if sys.platform == "win32":
            self.skipTest("Remote runtime targets Linux")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runtime.pyz"
            data = runtime_bytes()
            self.assertEqual(data, runtime_bytes())
            path.write_bytes(data)
            request = io.BytesIO()
            send(request, {"id": 1, "method": "hello", "params": {}})
            response = subprocess.run(
                [sys.executable, str(path)],
                input=request.getvalue(),
                capture_output=True,
                timeout=10,
                check=True,
            )
            result, body = receive(io.BytesIO(response.stdout))
            self.assertTrue(result["ok"])
            self.assertEqual(result["result"]["version"], "0.3.0")
            self.assertEqual(body, b"")


if __name__ == "__main__":
    unittest.main()
