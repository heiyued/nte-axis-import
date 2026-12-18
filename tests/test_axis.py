"""Offline regression tests with fictional characters. No game installation needed."""
import base64
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/nte-axis-import/scripts"))
import axis
from check_log import sessions

ROLES = {str(i): [n, c] for i, (n, c) in enumerate(zip("甲乙丙丁", axis.GROUPS))}
ORDER = "丁,甲,乙,丙"
DOC = {
    "roster": list(ROLES),
    "notes": "private-sample",
    "blocks": [
        dict(lane="total"),
        dict(start=1, roleId="1", lane="skill", name="E", dur=1, note="长按 private-sample"),
        dict(start=1, roleId="1", lane="role"),
        dict(start=0, roleId="0", lane="role"),
        dict(start=0, roleId="0", lane="skill", name="Q", dur=1),
    ],
}


class Offline(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.root = self.work / "user_data/custom_chars"
        self.root.mkdir(parents=True)
        self.db = self.root / "db.json"
        self.db.write_text(json.dumps(dict(schema_version=9, characters={}, features={},
                                           combos={}, team_presets=[])), encoding="utf8")
        self.file = self.work / "input.json"
        self.file.write_text(json.dumps(DOC), encoding="utf8")
        roles = self.work / "roles.json"
        roles.write_text(json.dumps(ROLES), encoding="utf8")
        self.args = ["axis", "--work", str(self.work), "--team", str(self.file), ORDER,
                     "--roles", str(roles)]
        self.package = self.root / "external_chars/nteaxis"

    def run_cli(self, *options):
        with patch.object(sys, "argv", self.args + list(options)):
            axis.main()

    def test_preview_then_install(self):
        before = self.db.read_bytes()
        self.run_cli()
        self.assertEqual(before, self.db.read_bytes())
        self.assertFalse(self.package.exists())
        self.run_cli("--apply")
        old = self.db.read_bytes()
        self.run_cli("--apply")
        self.assertEqual(old, self.db.read_bytes())
        self.assertIn(before, [p.read_bytes() for p in self.root.glob("backup-*/db.json")])
        p = (self.package / "plans.json").read_text(encoding="utf8")
        self.assertNotIn("private-sample", p)
        self.assertEqual(json.loads(p)["A"]["turns"], [["甲", [["Q", 1, ""]]], ["乙", [["E", 1, "长按"]]]])
        self.assertEqual(json.loads(p)["A"]["slots"], list("丁甲乙丙"))
        self.assertTrue((self.package / "auto4.py").exists())

    def test_url(self):
        data = base64.urlsafe_b64encode(self.file.read_bytes()).decode().rstrip("=")
        self.file.write_text("https://www.ntetools.com/skilleasy/#lp=" + data, encoding="utf8")
        self.assertEqual(axis.load_source(self.file), DOC)

    def test_rejections(self):
        for order in ("甲,甲,丙,丁", "甲,乙,丙"):
            with self.assertRaises(ValueError):
                axis.convert(DOC, order, ROLES)
        for bad in (dict(name="unknown"), dict(dur=float("nan")), dict(roleId="0")):
            blocks = list(DOC["blocks"])
            blocks[1] = dict(blocks[1], **bad)
            with self.assertRaises(ValueError):
                axis.convert(dict(DOC, blocks=blocks), ORDER, ROLES)
        with self.assertRaises(ValueError):
            self.run_cli("--team", str(self.file), ORDER, "--apply")
        for db in (dict(schema_version=8), dict(schema_version=9, characters={},
                                                team_presets=[dict(id="other", is_fixed=True)])):
            self.db.write_text(json.dumps(db), encoding="utf8")
            with self.assertRaises(ValueError):
                self.run_cli("--apply")
            self.assertEqual(json.loads(self.db.read_bytes()), db)

    def test_rollback(self):
        self.run_cli("--apply")
        before = self.db.read_bytes()
        old = (self.package / "plans.json").read_bytes()
        self.args[self.args.index(ORDER)] = "甲,乙,丙,丁"
        with patch.object(Path, "replace", side_effect=OSError("simulated failure")):
            with self.assertRaises(OSError):
                self.run_cli("--apply")
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual((self.package / "plans.json").read_bytes(), old)

    def test_log_boundary(self):
        lines = ["战力云 A 队 丁 / 甲 / 乙 / 丙", "战力云 甲 Q 执行",
                 "Cloudauto3:click_ultimate end 1", "Out of combat", "战力云 乙 E 执行"]
        runs = list(sessions(lines, {"A": axis.convert(DOC, ORDER, ROLES)}))
        self.assertTrue(runs[0]["ended"])
        self.assertEqual(runs[0]["tail"], [("乙", "click_ultimate end")])
        self.assertEqual(len(runs[0]["events"]), 1)


if __name__ == "__main__":
    unittest.main()
