"""CLI は毎回テスト専用の保存先を使う。"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "tax-atlas"
sys.path.insert(0, str(SKILL / "scripts"))


class AtlasCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        self.home = self.tmp / "home"
        env = patch.dict(os.environ, TAX_ATLAS_HOME=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def run_cli(self, *args, code=0, stdin="", structured=True):
        from taxatlas import main

        out, err = io.StringIO(), io.StringIO()
        argv = list(map(str, args)) + (["--json"] if structured else [])
        with redirect_stdout(out), redirect_stderr(err), patch("sys.stdin", io.StringIO(stdin)):
            result = main(argv)
        combined = out.getvalue() + err.getvalue()
        self.assertNotIn("Traceback", combined)
        self.assertEqual(result, code, combined[:1000])
        if structured:
            self.assertEqual(err.getvalue(), "")
            return json.loads(out.getvalue())
        return combined

    def example(self, kind):
        return json.loads((SKILL / "examples" / (kind + ".json")).read_text(encoding="utf-8"))

    def estimate(self, data, *flags, code=0):
        return self.run_cli("estimate", "--input", "-", *flags, code=code, stdin=json.dumps(data))

    def record(self, key, value, region="JP-052108", year=2026, status="user",
               title="テスト用の記録", unit="rate", url=None, quote=None, code=0):
        args = ["record", "--key", key, "--value", json.dumps(value), "--unit", unit,
                "--region", region, "--year", year, "--status", status]
        for flag, field in [("--title", title), ("--url", url), ("--quote", quote)]:
            if field is not None:
                args.extend([flag, field])
        return self.run_cli(*args, code=code)
