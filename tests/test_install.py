"""install.py は仮のホームに入れて確かめる。本物の置き場には触れない。"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLACES = (".claude/skills", ".agents/skills", ".gemini/config/skills")


class InstallTest(unittest.TestCase):
    def run_install(self, home, *args):
        env = dict(os.environ, HOME=str(home), PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, str(ROOT / "install.py"), *args],
                              capture_output=True, text=True, env=env, timeout=60)

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_install(tmp, "--dry-run")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(tmp).iterdir()), [])
            for place in PLACES:
                self.assertIn(str(Path(tmp) / place / "tax-atlas"), result.stdout)

    def test_installs_for_every_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.run_install(tmp)
            self.assertEqual(result.returncode, 0, result.stderr)
            for place in PLACES:
                folder = Path(tmp) / place / "tax-atlas"
                self.assertTrue((folder / "SKILL.md").is_file(), folder)
                self.assertTrue((folder / "data" / "jp" / "codes.json").is_file(), folder)

    def test_does_not_replace_other_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / ".gemini/config/skills/tax-atlas"
            other.mkdir(parents=True)
            (other / "note.txt").write_text("keep", encoding="utf-8")
            result = self.run_install(tmp, "--target", "antigravity", "--force")
            self.assertEqual(result.returncode, 1, result.stdout)
            self.assertEqual((other / "note.txt").read_text(encoding="utf-8"), "keep")
            self.assertFalse((Path(tmp) / ".claude").exists())


if __name__ == "__main__":
    unittest.main()
