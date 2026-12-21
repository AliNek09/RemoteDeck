import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from bridge import features, worker
from bridge.cli import parser


class FeatureTests(unittest.TestCase):
    def test_cli_and_skill_pack(self):
        self.assertEqual(parser().parse_args(["wait", "--focus", "769"]).focus, "769")
        self.assertEqual(len(features.skills(SimpleNamespace(action="list"))), 6)

    def test_save_backup_and_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            save = home / "save.txt"
            save.write_text("original")
            with patch.multiple(
                worker, HOME=home, STATE=home / "state", STEAM=home / "steam"
            ):
                with patch.object(worker, "ensure_closed"):
                    backup = worker.save_backup("123", [str(save)])
                    save.write_text("new")
                    restored = worker.restore(backup["tx"])
                    self.assertEqual(save.read_text(), "original")
                    worker.rollback(restored["tx"])
                    self.assertEqual(save.read_text(), "new")

    def test_delta_plan_rejects_changed_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            target = home / "game"
            target.mkdir()
            file = target / "save.txt"
            file.write_text("old")
            with patch.multiple(
                worker, HOME=home, STATE=home / "state", STEAM=home / "steam"
            ):
                old = worker.digest(file)
                unchanged = worker.upload_plan(
                    str(target), True, {"save.txt": old}, {"save.txt": 3}
                )
                self.assertEqual(unchanged["state"], "unchanged")
                source = home / "new"
                source.write_text("new")
                plan = worker.upload_plan(
                    str(target),
                    True,
                    {"save.txt": worker.digest(source)},
                    {"save.txt": 3},
                )
                (Path(plan["path"]) / "save.txt").write_text("new")
                file.write_text("changed externally")
                with self.assertRaisesRegex(ValueError, "Destination changed"):
                    worker.change(
                        str(target),
                        tx=plan["tx"],
                        folder=True,
                        expected=plan["changed"],
                    )
                self.assertEqual(file.read_text(), "changed externally")

    def test_benchmark_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            dev = SimpleNamespace(state=Path(tmp))
            ident = "a" * 32
            root = features.run_dir(dev, ident)
            (root / "logs").mkdir(parents=True)
            (root / "run.json").write_text(
                json.dumps({"appid": "123", "label": "test"})
            )
            (root / "logs" / "sample.csv").write_text("fps,frametime\n50,20\n25,40\n")
            result = features.benchmark(
                dev, SimpleNamespace(action="collect", identifier=ident)
            )
            self.assertAlmostEqual(result["average_fps"], 1000 / 30)
            self.assertEqual(result["one_percent_low"], 25)
            self.assertIsNone(result["generated_fps"])


if __name__ == "__main__":
    unittest.main()
