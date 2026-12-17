import csv
import json
import os
from unittest.mock import patch

from support import AtlasCase, SKILL


class Expenses(AtlasCase):
    def setUp(self):
        super().setUp()
        self.src = self.tmp / "input.csv"
        self.dest = self.tmp / "整理.csv"
        self.src.write_bytes((SKILL / "examples/expenses.csv").read_bytes())

    def process(self, *args, dest=None, code=0):
        original = self.src.read_bytes()
        result = self.run_cli("expenses", "--input", self.src, "--output", dest or self.dest, *args, code=code)
        self.assertEqual(self.src.read_bytes(), original)
        return result

    def rows(self):
        self.assertTrue(self.dest.read_bytes().startswith(b"\xef\xbb\xbf"))
        with self.dest.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_example_and_dates(self):
        r = self.process()
        self.assertEqual((r["count"], r["total"], r["excluded"]), (5, 691980, 1))
        rows = self.rows()
        self.assertEqual(len(rows), r["count"])
        self.assertEqual(sum(int(x["金額"]) for x in rows), r["total"])
        self.assertIn("固定資産", rows[1]["確認点"])
        self.assertIn("300,000", rows[1]["確認点"])
        self.assertIn("400,000", rows[2]["確認点"])
        self.assertIn("少額特例の候補", rows[2]["確認点"])
        self.assertNotIn("少額特例の候補", rows[1]["確認点"])
        self.assertEqual(rows[0]["勘定科目候補"], "消耗品費")
        self.assertEqual(rows[-1]["税区分"], "10%")
        self.assertEqual(rows[3]["事業割合"], "要確認")

    def test_encodings(self):
        text = '利用日,摘要,ご利用金額\n2026/4/9,架空の振込手数料,"1,000"\n'
        for encoding in ("utf-8", "utf-8-sig", "cp932"):
            self.src.write_bytes(text.encode(encoding))
            with self.subTest(encoding):
                self.assertEqual(self.process("--force")["total"], 1000)
                self.assertEqual(self.rows()[0]["勘定科目候補"], "支払手数料")
        self.process("--force", "--encoding", "cp932")
        self.process("--force", "--encoding", "utf-8", code=2)
        self.process("--force", "--encoding", "base64", code=2)

    def test_headers_and_overrides(self):
        self.src.write_text("日時X,備考X,支払X\n2026-01-01,家賃,50000\n", encoding="utf-8")
        r = self.process(code=2)
        for flag in ("--date-col", "--desc-col", "--amount-col"):
            self.assertIn(flag, r["error"])
        self.process("--date-col", "日時X", "--desc-col", "備考X", "--amount-col", "支払X")
        self.assertEqual(self.rows()[0]["勘定科目候補"], "地代家賃")

    def test_neutralize_and_prefer_user_rule(self):
        self.home.mkdir()
        doc = {"rules": [{"keywords": ["家賃"], "category": "=自作", "ratio": 0.25, "tax": "+確認", "note": "@確認"}]}
        (self.home / "expense-rules.json").write_text(json.dumps(doc), encoding="utf-8")
        self.src.write_text("日付,内容,金額\n" + "".join("2026-05-02," + p + "家賃,300\n"
                                                       for p in ["=", "+", "-", "@", " \t="]), encoding="utf-8")
        self.process()
        for row in self.rows():
            for key in ("内容", "勘定科目候補", "税区分", "確認点"):
                self.assertTrue(row[key].startswith("'"), row)
            self.assertEqual(row["事業割合"], "0.25")

    def test_thresholds_and_end_of_special(self):
        self.src.write_text("日付,内容,金額\n2026-04-01,架空A,99999\n2026-04-01,架空B,100000\n"
                            "2026-04-01,架空C,400000\n2029-04-01,架空D,210000\n", encoding="utf-8")
        self.process()
        notes = [row["確認点"] for row in self.rows()]
        self.assertNotIn("固定資産", notes[0])
        self.assertIn("一括償却", notes[1])
        self.assertNotIn("少額特例の候補", notes[2])
        self.assertNotIn("少額特例の候補", notes[3])

    def test_input_aliases_even_with_force(self):
        hard = self.tmp / "hard.csv"
        os.link(self.src, hard)
        link = self.tmp / "symbolic.csv"
        link.symlink_to(self.src)
        (self.tmp / "nested").mkdir()
        for path in (self.src, self.tmp / "INPUT.CSV", os.path.relpath(self.src), link, hard,
                     self.tmp / "nested/../input.csv"):
            with self.subTest(path):
                self.process("--force", dest=path, code=2)
        self.assertTrue(link.is_symlink())

    def test_existing_output(self):
        self.dest.write_text("元の出力", encoding="utf-8")
        self.process(code=2)
        self.assertEqual(self.dest.read_text(encoding="utf-8"), "元の出力")
        self.process("--force")
        self.assertEqual(len(self.rows()), 5)

    def test_invalid_lines_no_write(self):
        for line in ["", "日付,日付,内容,金額\n", "日付,内容,金額\n2026-01-01,店,1,2",
                     "日付,内容,金額\n2026-02-29,店,1", '日付,内容,金額\n2026-01-01,"未完,1',
                     *["日付,内容,金額\n2026-01-01,店," + x for x in ("--5", "(-5)", "¥-¥1", "1.0", "", "9"*100, '"1,23"')]]:
            with self.subTest(line):
                self.src.write_text(line, encoding="utf-8")
                self.process(code=2)
                self.assertFalse(self.dest.exists())

    def test_mismatch_refuses_output(self):
        for counts in [(4, 691980), (5, 691979)]:
            with patch("taxlib.expenses.recount", return_value=counts):
                self.process(code=1)
                self.assertFalse(self.dest.exists())

    def test_refunds_net_total_and_deposits(self):
        tokens = ["-1,200", "－１，２００", "▲1,200", "△1,200", "(1,200)", "¥-1,200", "-¥1,200"]
        with self.src.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["日付", "内容", "出金", "入金"])
            writer.writerow(["2026-04-01", "店", 10000, ""])
            for token in tokens:
                writer.writerow(["2026-04-02", "-返金", token, ""])
            writer.writerow(["2026-04-03", "入金", "", 1200])
        result = self.process()
        self.assertEqual((result["count"], result["refunds"], result["total"], result["excluded"]), (8, 7, 1600, 1))
        self.assertIn("返金・取消は7件", result["message"])
        for row in self.rows()[1:]:
            self.assertEqual((row["金額"], row["内容"]), ("-1200", "'-返金"))
            self.assertIn("返金・取消。元の経費から差し引く", row["確認点"])
        for values in (",-1200", "-1200,1200"):
            self.src.write_text("日付,内容,出金,入金\n2026-04-01,店," + values, encoding="utf-8")
            self.process("--force", code=2)

    def test_atomic_replace_and_cleanup(self):
        self.dest.write_bytes(b"original")
        before = set(self.tmp.iterdir())

        def refuse(path, dest):
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)
            self.assertTrue(os.path.samefile(os.path.dirname(path), self.tmp))
            self.assertEqual(self.dest.read_bytes(), b"original")
            raise OSError("test")

        with patch("taxlib.expenses.os.replace", side_effect=refuse) as replace:
            self.process("--force", code=2)
            replace.assert_called_once()
        with patch("taxlib.expenses.recount", return_value=(0, 0)):
            self.process("--force", code=1)
        self.assertEqual(set(self.tmp.iterdir()), before)
        self.assertEqual(self.dest.read_bytes(), b"original")
        link = self.tmp / "parent-link"
        link.symlink_to(self.tmp, target_is_directory=True)
        self.process("--force", dest=link / self.dest.name)
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(self.rows()), 5)
        os.link(self.dest, self.tmp / "another.csv")
        self.process("--force", code=2)

    def test_output_limit_includes_utf8_bytes_and_bom(self):
        # 入力は40バイト未満。出力は見出し・要確認・購入内容の注記を含み100バイトを超える。
        self.src.write_text("日付,内容,金額\n2026-1-1,店,5\n", encoding="utf-8")
        with patch("taxlib.expenses.MAX_CSV", 100):
            self.assertIn("出力", self.process(code=2)["error"])
        self.assertFalse(self.dest.exists())

    def test_partial_write_never_reaches_destination(self):
        from tempfile import NamedTemporaryFile

        def interrupted(**kwargs):
            f = NamedTemporaryFile(**kwargs)
            write = f.write

            def partial(payload):
                write(payload[:10])
                raise OSError("write failed")

            f.write = partial
            return f

        for existing in (False, True):
            if existing:
                self.dest.write_bytes(b"original")
            before = set(self.tmp.iterdir())
            with patch("taxlib.expenses.tempfile.NamedTemporaryFile", side_effect=interrupted):
                self.process("--force", code=2)
            self.assertEqual(set(self.tmp.iterdir()), before)
            if existing:
                self.assertEqual(self.dest.read_bytes(), b"original")

    def test_bad_local_rules(self):
        self.home.mkdir()
        for rule in [[], {"rules": ["x"]}, {"rules": [{"keywords": [], "ratio": -1}]}]:
            (self.home / "expense-rules.json").write_text(json.dumps(rule), encoding="utf-8")
            self.process(code=1)
            self.assertFalse(self.dest.exists())
