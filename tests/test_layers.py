from decimal import Decimal
from unittest.mock import patch

from support import AtlasCase


class Layers(AtlasCase):
    def test_override_and_conflict(self):
        from taxlib.catalog import Catalog

        self.record("property_tax_rate", 0.016)
        db = Catalog("由利本荘市", "individual", 2026)
        self.assertEqual(db["property_tax_rate"], Decimal("0.016"))
        self.assertEqual(db.used["property_tax_rate"]["status"], "user")
        self.assertIn("property_tax_rate", "".join(db.warnings))
        self.assertEqual(db["pref_individual_surtax"]["per_capita"], 800)
        self.assertEqual(db["resident_income_rate"]["muni"], Decimal("0.06"))
        self.assertNotIn("fallback", db.used["resident_income_rate"])

    def test_unverified_municipal_surtax_is_marked_as_standard(self):
        from taxlib.catalog import Catalog

        db = Catalog("秋田県横手市", "individual", 2026)
        db["resident_income_rate"]
        self.assertEqual(db.used["resident_income_rate"]["fallback"], "standard")
        self.assertIn("上乗せ", "".join(db.checks))

    def test_record_for_another_fiscal_year(self):
        from taxlib.catalog import Catalog

        self.record("property_tax_rate", 0.019, year=2025)
        db = Catalog("由利本荘市", "corporate", 2026)
        self.assertEqual(db["property_tax_rate"], Decimal("0.014"))
        self.assertIn("2025", "".join(db.warnings))

    def test_same_value_no_conflict_and_no_warning_from_other_region(self):
        from taxlib.catalog import Catalog

        self.record("property_tax_rate", 0.014)
        self.record("property_tax_rate", 0.02, region="JP-141003")
        db = Catalog("JP-052108", "individual", 2026)
        self.assertEqual(db["property_tax_rate"], Decimal("0.014"))
        self.assertNotIn("property_tax_rate", "".join(db.warnings))
        self.assertIn("翌年度の値を収録していない項目は2026年度の値を使います。", "".join(db.warnings))

    def test_no_fallback_between_income_years(self):
        self.run_cli("profile", "--region", "京都市", "--type", "individual", "--year", "2025", code=4)

    def test_conflict_with_standard_tax(self):
        self.record("property_tax_rate", 0.016, region="JP-141003")
        r = self.run_cli("profile", "--region", "横浜市", "--type", "individual")
        self.assertNotIn("fallback", r["values"]["property_tax_rate"])
        self.assertIn("property_tax_rate", "".join(r["warnings"]))

    def test_only_usable_values_in_calculation(self):
        self.record("individual_surtax", {"per_capita": 50, "income_rate": 0.001}, region="JP-05",
                    status="secondary", url="https://example.org", quote="テストの資料")
        r = self.estimate(self.example("individual"))
        self.assertEqual(r["details"]["pref_per_capita"], 1800)
        self.assertEqual(r["used"]["pref_individual_surtax"]["status"], "confirmed")
        self.assertIn("pref_individual_surtax", "".join(r["warnings"]))

    @patch("taxlib.national.apply")  # 全国の一覧に無い市区町村と同じ状態
    def test_low_confidence_without_local_rate_falls_back(self, _):
        for key, value in [("individual_surtax", {"per_capita": 99, "income_rate": 0.002}),
                           ("region_grade", "3")]:
            self.record(key, value, "JP-052035", status="unverified", url="https://example.org", quote="参考")
        r = self.estimate(dict(self.example("individual"), region="横手市", national_health_insurance=False))
        self.assertEqual(r["details"]["muni_per_capita"], 3000)
        self.assertEqual(Decimal(r["details"]["muni_rate"]), Decimal("0.06"))
        self.assertEqual(r["details"]["exemption_per_capita"], 1360000)  # 扶養2人、35万×3＋10万＋21万
        self.assertNotIn("muni_individual_surtax", r["used"])
        self.assertIn("市区町村の上乗せ", "".join(r["checks"]))
        self.assertEqual(r["used"]["resident_per_capita"]["fallback"], "standard")

    def test_next_rate_quote_and_expiring_rate(self):
        for city in ("横浜市", "水戸市"):
            estimate = self.estimate(dict(self.example("individual"), region=city, national_health_insurance=False))
            profile = self.run_cli("profile", "--region", city, "--type", "individual")
            for r, entries in [(estimate, estimate["used"]), (profile, profile["values"])]:
                entry = entries["pref_individual_surtax"]
                if city == "横浜市":
                    self.assertEqual((entry["year"], entry["applies"]["year"]), (2027, 2027))
                    self.assertEqual(entry["value"]["income_rate"], "0.00018")
                    self.assertIn("0.018％", entry["quote"])
                else:
                    self.assertEqual((entry["year"], entry["value"]["per_capita"]), (2026, 1000))
                    self.assertIn("森林湖沼環境税は2026年度までの上乗せです。2027年度の扱いは確認してください"
                                  "（同じ額で計算しています）。", r["checks"])

    def test_future_change_and_separate_source(self):
        from taxlib.sources import surtax_fact

        source = {"title": "現行", "checked_at": "2026-12-16", "url": "https://www.nta.go.jp/"}
        doc = {"jurisdiction": "JP", "applies": {"kind": "fiscal-year", "year": 2026}, "status": "confirmed",
               "sources": {"a": source, "b": dict(source, title="改定後")}}
        item = {"value": {"per_capita": 10, "income_rate": 0}, "unit": "yen / rate", "source": "a", "quote": "10",
                "ends": 2026, "next": {"year": 2028, "value": {"per_capita": 20, "income_rate": 0},
                                       "quote": "20", "source": "b"}}
        current = surtax_fact(doc, item, 2027)
        updated = surtax_fact(doc, item, 2029)
        self.assertEqual((current["ends"], current["quote"], current["source"]["title"]), (2026, "10", "現行"))
        self.assertEqual((updated["year"], updated["quote"], updated["source"]["title"]), (2028, "20", "改定後"))
        self.assertNotIn("ends", updated)

    def test_recorded_tax_reduction(self):
        self.record("individual_surtax", {"per_capita": -200, "income_rate": -0.003})
        r = self.estimate(self.example("individual"))
        self.assertEqual(r["details"]["muni_per_capita"], 2800)
        self.assertEqual(Decimal(r["details"]["muni_rate"]), Decimal("0.057"))
        for region, fixed, rate in [("JP-052108", -3001, 0), ("JP-052108", 0, -0.06001),
                                    ("JP-05", -1001, 0), ("JP-05", 0, -0.041)]:
            self.record("individual_surtax", {"per_capita": fixed, "income_rate": rate}, region, code=1)
        self.record("individual_surtax", {"per_capita": -3000, "income_rate": -0.08}, "名古屋市")
        self.run_cli("validate")

    def test_prefecture_reduction_cannot_make_designated_share_negative(self):
        # 神奈川県の差額は横浜市内の県分2%にも適用される。秋田県には指定都市がない。
        self.record("individual_surtax", {"per_capita": 0, "income_rate": -0.03}, "JP-14", code=1)
        self.record("individual_surtax", {"per_capita": 0, "income_rate": -0.02}, "JP-14")
        self.record("individual_surtax", {"per_capita": 0, "income_rate": -0.04}, "JP-05")
        for city, rate in [("横浜市", "0"), ("鎌倉市", "0.02"), ("由利本荘市", "0")]:
            r = self.estimate(dict(self.example("individual"), region=city, national_health_insurance=False))
            self.assertEqual(Decimal(r["details"]["pref_rate"]), Decimal(rate))
