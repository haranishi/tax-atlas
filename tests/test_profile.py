import json
import re
from unittest.mock import patch

from support import AtlasCase, SKILL


class Profile(AtlasCase):
    def profile(self, kind="corporate", region="由利本荘市", structured=True):
        return self.run_cli("profile", "--region", region, "--type", kind, structured=structured)

    def test_corporate_sources(self):
        r = self.profile()
        self.assertIn("税理士", r["notice"])
        self.assertIn("corporate_municipal", r["values"])
        self.assertEqual(r["values"]["health_insurance_rate"]["value"], "0.1001")
        self.assertIn("nursing_care_rate", r["values"])
        self.assertIn("child_support_rate", r["values"])
        self.assertFalse(r["checks"])
        self.assertNotIn("national_pension_monthly", r["values"])
        self.assertEqual(r["values"]["corporate_municipal"]["value"]["corporate_rate"], "0.06")
        for entry in list(r["values"].values()) + r["procedures"]:
            self.assertTrue(entry["source"]["url"].startswith("https://"))
            self.assertTrue(entry["source"]["checked_at"])
            self.assertTrue(entry["applies"])
            self.assertEqual(entry["status"], "confirmed")
        for p in r["procedures"]:
            for key in ("tax", "office", "deadline", "documents"):
                self.assertTrue(p[key])
            self.assertIn(p["applies_to"], ("corporate", "both"))

    @patch("taxlib.national.apply")  # 全国の一覧に無い市区町村と同じ状態
    def test_individual_local_and_fallback(self, _):
        r = self.profile("individual", "京都市")
        self.assertIn("national_pension_monthly", r["values"])
        self.assertNotIn("corporate_municipal", r["values"])
        self.assertEqual(r["values"]["property_tax_rate"]["fallback"], "standard")
        for word in ("固定資産税", "国民健康保険", "都市計画税", "窓口", "標準税率"):
            self.assertIn(word, "".join(r["checks"]))
        self.assertIn("翌年度に課税されます", "".join(r["warnings"]))
        self.assertIn("不均一", "".join(self.profile(region="札幌市")["checks"]))
        self.assertIn("市区町村", "".join(self.profile(region="秋田県")["checks"]))

    def test_local_record_and_status(self):
        self.record("property_tax_rate", 0.016)
        self.record("note:local", "架空の案内", unit="text")
        r = self.profile()
        self.assertEqual(r["values"]["property_tax_rate"]["value"], "0.016")
        self.assertEqual(r["values"]["property_tax_rate"]["origin"], "record")
        self.assertIn("property_tax_rate", "".join(r["warnings"]))
        self.assertIn("架空の案内", self.profile(structured=False))

    def test_markdown_and_notices(self):
        for kind in ("individual", "corporate"):
            report = self.profile(kind, structured=False)
            self.assertTrue(report.startswith("これは概算です。"))
            for word in ("ご自身の申告", "申告先", "期限", "書類", "本荘税務署", "公式で確認",
                         "確認が必要な項目", "https://", "2026-12-16", "税率", "由利本荘市"):
                self.assertIn(word, report)
            estimate = self.run_cli("estimate", "--input", SKILL / "examples" / (kind + ".json"), structured=False)
            self.assertTrue(estimate.startswith("これは概算です。"))
            for word in ("合計", "円", "消費税", "https://", "公式で確認"):
                self.assertIn(word, estimate)
        self.assertIn("3,560,200", estimate)
        self.assertIn("東京都", self.profile(region="東京都港区", structured=False))

    def test_generic_text_and_errors(self):
        self.record("component:test", {"label": "架空の税", "rate": 0.1, "currency": "USD"}, region="US")
        report = self.run_cli("estimate", "--input", "-", structured=False,
                              stdin='{"type":"generic","region":"US","taxable_income":100,"year":2026}')
        for word in ("架空の税", "10.00", "USD", "控除", "利用者提供"):
            self.assertIn(word, report)
        err = self.run_cli("profile", "--region", "府中市", "--type", "individual", code=3, structured=False)
        self.assertIn("税理士", err.splitlines()[0])
        self.assertIn("広島県府中市", err)
        self.run_cli("profile", "--region", "東京都", "--type", "corporate", "--year", "2024", code=4)

    def test_office_numbers_point_to_each_source(self):
        def check_row(report, name, title):
            line = next(line for line in report.splitlines() if line.startswith("|") and name in line)
            number = re.search(r"〔([0-9]+)〕", line).group(1)
            self.assertIn(f"\n{number}. {title}（", report)

        report = self.profile(structured=False)
        for office, source in [("総務部税務課 |", "由利本荘市 法人の市民税"), ("資産税班", "由利本荘市 固定資産税"),
                               ("秋田県総合県税事務所", "秋田県 法人県民税・法人事業税 Q&A"),
                               ("本荘税務署（", "国税庁 本荘税務署")]:
            check_row(report, office, source)
        self.record("note:other", "別の資料", title="個別の出典")
        self.record("offices", [{"for": ["税A"], "name": "窓口A", "source": "note:other"},
                                {"for": ["税B"], "name": "窓口B", "address": None}], title="共通の出典", unit="list")
        self.run_cli("validate")
        report = self.profile(structured=False)
        check_row(report, "窓口A", "個別の出典")
        check_row(report, "窓口B", "共通の出典")
        self.record("offices", [{"for": ["税"], "name": "窓口", "source": "missing"}], code=1)

    def test_foreign_profile_with_and_without_records(self):
        r = self.run_cli("profile", "--region", "US-CA")
        self.assertEqual(r["values"], {})
        self.assertIn("record", "".join(r["checks"]))
        self.assertIn("www.irs.gov", r["sources"]["US"]["url"])
        self.record("component:federal", {"label": "国の税目", "currency": "USD", "rate": 0.1},
                    "US", title="国の資料")
        self.record("note:notice", "国の注意", "US")
        self.record("component:state", {"label": "州の税目", "amount": 100}, "US-CA", title="州の資料")
        self.record("note:notice", "州の注意", "US-CA")
        r = self.run_cli("profile", "--region", "US-CA", "--type", "individual")
        self.assertEqual(set(r["values"]), {"component:federal", "component:state", "note:notice"})
        self.assertEqual(r["values"]["note:notice"]["value"], "州の注意")
        self.assertEqual(r["values"]["component:federal"]["jurisdiction"], "US")
        self.assertEqual(r["values"]["component:state"]["source"]["title"], "州の資料")
        report = self.run_cli("profile", "--region", "US-CA", structured=False)
        for text in ("www.irs.gov", "国の税目", "国の資料", "10%", "USD", "州の税目", "州の資料", "州の注意"):
            self.assertIn(text, report)
        self.assertNotIn("国の注意", report)

    def test_tax_labels_and_years(self):
        report = self.profile(structured=False)
        self.assertIn("標準の1.08倍", report)
        self.assertNotIn("0円超で標準の1.08倍", report)
        self.assertIn("固定資産税率（市区町村）", report)
        tokyo = self.profile(region="東京都", structured=False)
        self.assertIn("法人税割（23区） 10.4%", tokyo)
        self.assertIn("法人税割（市町村） 2%", tokyo)
        yokohama = self.profile("individual", "横浜市", structured=False)
        self.assertIn("所得割 0.018% | 2027年度", yokohama)
        for kind, levy in (("individual", "所得割"), ("corporate", "法人税割")):
            data = dict(self.example(kind), region="東京都港区")
            with patch("taxlib.national.table", return_value=None):  # 料率が未収録の状態
                report = self.run_cli("estimate", "--input", "-", structured=False, stdin=json.dumps(data),
                                      code=4 if kind == "individual" else 0)
            for label in ("都道府県の", "市区町村の"):
                self.assertIn(label + levy + "　", report)
            if kind == "individual":
                self.assertRegex(report, r"手取りの目安は[0-9,]+円です（未算入の税・保険料を引く前）。")
            else:
                self.assertIn("都民税均等割（特別区分を含む）　70,000円", report)
