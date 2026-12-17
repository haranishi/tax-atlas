import json
import os
import subprocess
import sys
from unittest.mock import patch

from support import AtlasCase, SKILL


class Commands(AtlasCase):
    def test_cli_from_another_directory(self):
        for command in (["--json", "resolve", "秋田県由利本荘市"], ["validate", "--json"],
                        ["profile", "--type", "individual", "--region", "由利本荘市", "--json"],
                        ["estimate", "--input", SKILL / "examples/corporate.json", "--json"]):
            p = subprocess.run([sys.executable, SKILL / "scripts/taxatlas.py", *command], cwd=self.tmp,
                               capture_output=True, text=True, env=dict(os.environ, TAX_ATLAS_HOME=str(self.home)))
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(json.loads(p.stdout))
            self.assertEqual(p.stderr, "")
        self.assertEqual(list(self.tmp.iterdir()), [])

    def test_json_boundaries(self):
        for raw in ("null", "false", "{}", "[]", "{", '{"type":"x","type":"y"}', '{"type":"\\ud800"}',
                    "NaN", "Infinity", "-Infinity", "1e999999999999999999999", "9"*5000, "["*1100 + "]"*1100):
            with self.subTest(raw[:20]):
                result = self.run_cli("estimate", "--input", "-", stdin=raw, code=2)
                self.assertIn("税理士", result["notice"])
                self.assertNotIn("Error", result["error"])
        self.assertFalse(self.home.exists())

    def test_file_errors_usage_and_exit_codes(self):
        self.run_cli("estimate", "--input", self.tmp / "missing", code=2)
        self.run_cli("profile", "--region", "由利本荘市", code=2)
        self.run_cli("profile", "--region", "由利本荘市", "--type", "individual", "--year", "999999", code=2)
        self.run_cli("resolve", "伊達市", code=3)
        self.run_cli("estimate", "--input", "-", code=4,
                     stdin='{"type":"generic","region":"US","year":2026,"taxable_income":10}')
        self.run_cli("estimate", "--input", "-", code=2, stdin="{}")
        self.record("property_tax_rate", 50, code=1)

    def test_no_network(self):
        with patch("socket.socket", side_effect=AssertionError("通信しないこと")):
            self.run_cli("resolve", "由利本荘市")
            self.run_cli("profile", "--region", "由利本荘市", "--type", "individual")
            self.record("note:test", "架空", status="confirmed", url="https://www.nta.go.jp/", quote="架空")
            self.run_cli("validate")
            self.estimate(self.example("individual"))
            self.run_cli("expenses", "--input", SKILL / "examples/expenses.csv", "--output", self.tmp / "result.csv")

    def test_unexpected_errors_in_dispatch_and_rendering_are_private(self):
        for target, structured in [("taxatlas.dispatch", True), ("taxatlas.render", False),
                                   ("taxatlas.json.dumps", True)]:
            with self.subTest(target), patch(target, side_effect=RuntimeError("internal test detail")):
                result = self.run_cli("resolve", "秋田市", structured=structured, code=1)
                text = result["error"] if structured else result.strip()
                self.assertEqual(text, "処理中に予期しないエラーが発生しました。")
