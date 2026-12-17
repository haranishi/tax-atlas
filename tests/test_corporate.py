from decimal import Decimal

from support import AtlasCase


class Corporate(AtlasCase):
    def calc(self, **changes):
        return self.estimate(dict(self.example("corporate"), **changes))

    def test_yurihonjo_by_hand(self):
        result = self.calc()
        # 12,345,678 → 12,345,000。800万×15% + 434.5万×23.2% = 2,208,040。
        # 地方法人税 2,208,000×10.3% = 227,424。防衛税は基礎控除以下。
        # 県民税 20,000×1.08 + 22,000、市民税 50,000 + 132,400。
        # 事業税 140,000 + 212,000 + 304,150 → 656,100。特別分 242,757 → 242,700。
        self.assertEqual(result["taxes"], {
            "corporate_tax": 2208000, "local_corporation_tax": 227400, "defense_surtax": 0,
            "corporate_resident_tax": 226000, "corporate_business_tax": 656100,
            "special_corporate_business_tax": 242700})
        self.assertEqual(result["total"], 3560200)
        self.assertTrue(result["used"]["reduced_band"]["source"]["url"])
        self.assertFalse(result["warnings"])

    def test_base_rounded_again_for_levies_and_defense(self):
        result = self.calc(taxable_income=31237999)
        # 1,200,000 + 23,237,000×23.2% = 6,590,984 → 6,590,900。
        # 地方法人税・県市民税の基準は 6,590,000。防衛分は 1,590,000×4%。
        self.assertEqual(result["taxes"]["corporate_tax"], 6590900)
        self.assertEqual(result["taxes"]["local_corporation_tax"], 678700)
        self.assertEqual(result["taxes"]["defense_surtax"], 63600)
        self.assertEqual(result["details"]["muni_levy"], 395400)

    def test_special_ward(self):
        result = self.calc(region="東京都港区")
        details = result["details"]
        # 都の法人税割は 2,208,000×7%=154,560 → 154,500。均等割は 2万+5万。
        self.assertEqual(details["pref_levy"], 154500)
        self.assertEqual(details["muni_levy"], 0)
        self.assertEqual(result["taxes"]["corporate_resident_tax"], 224500)
        self.assertNotIn("muni_levy_lower", details)
        self.assertGreater(self.calc(region="東京都町田市")["details"]["muni_levy"], 0)

    def test_uneven_municipality_and_zero_profit(self):
        details = self.calc(region="札幌市北区")["details"]
        self.assertEqual(details["muni_levy_lower"], 132400)
        self.assertEqual(details["muni_levy"], 181000)
        self.assertEqual(self.calc(taxable_income=0)["total"], 71600)
        self.assertEqual(self.calc(employees=51)["details"]["muni_per_capita"], 120000)
        self.assertEqual(self.calc(capital_for_per_capita=20000000)["details"]["muni_per_capita"], 130000)

    def test_short_year(self):
        result = self.calc(fiscal_year_end="2026-09-02", taxable_income=5000000)
        # 5か月と2日。按分6月、均等割5月。法人税 400万×15% + 100万×23.2%。
        # 事業税 200万×3.5% + 200万×5.3% + 100万×7%。均等割 9,000 + 20,800。
        self.assertEqual((result["months"], result["per_capita_months"]), (6, 5))
        self.assertEqual(result["taxes"]["corporate_tax"], 832000)
        self.assertEqual(result["taxes"]["corporate_business_tax"], 246000)
        self.assertEqual(result["details"]["pref_per_capita"], 9000)
        self.assertEqual(result["details"]["muni_per_capita"], 20800)

    def test_calendar_boundaries(self):
        from datetime import date
        from taxlib.corporate import month_counts

        for start, end, expected in [
            ("2026-04-01", "2026-04-01", (1, 1)), ("2026-04-15", "2026-07-14", (3, 3)),
            ("2026-04-15", "2026-07-15", (4, 3)), ("2026-01-31", "2026-02-28", (1, 1)),
            ("2024-02-29", "2025-02-28", (12, 12)), ("2026-01-31", "2026-03-01", (2, 1))
        ]:
            self.assertEqual(month_counts(date.fromisoformat(start), date.fromisoformat(end)), expected)

    def test_excess_business_standard_if_and_special_tax(self):
        standard = self.calc(region="東京都港区", business_income=25000000)
        excess = self.calc(region="東京都港区", business_income=25001000)
        # 標準 352,000 + 17,000,000×7%。超過 150,000 + 226,600 + 17,001,000×7.48%。
        self.assertEqual(standard["taxes"]["corporate_business_tax"], 1542000)
        self.assertEqual(excess["taxes"]["corporate_business_tax"], 1648200)
        self.assertEqual(excess["taxes"]["special_corporate_business_tax"], 570500)
        for income, expected in [(12500000, False), (12500999, False), (12501000, True)]:
            result = self.calc(region="東京都港区", business_income=income, fiscal_year_end="2026-09-30")
            self.assertEqual(result["details"]["excess"], expected)

    def test_reduced_conditions(self):
        for region, capital, employees, income, rate in [
            ("広島市", 20000000, 1, 90000000, "0.01"), ("広島市", 20000001, 1, 90000000, "0.018"),
            ("広島市", 20000001, 1, 1000, "0.01"), ("甲府市", 100000000, 301, 1000, "0.018"),
            ("甲府市", 100000000, 300, 1000, "0.01"), ("秋田市", 10000000, 1, 90000000, "0.018"),
        ]:
            result = self.calc(region=region, employees=employees, capital=capital, taxable_income=income)
            self.assertEqual(Decimal(result["details"]["pref_rate"]), Decimal(rate))
        self.assertEqual(self.calc(region="大阪市", capital=10000001)["details"]["pref_per_capita"], 75000)

    def test_high_income_and_excluded(self):
        self.assertEqual(self.calc(taxable_income=1000000001)["details"]["reduced_rate"], "0.17")
        self.assertEqual(self.calc(flags={"excluded_business": True})["details"]["reduced_rate"], "0.19")

    def test_years_and_flags(self):
        base = self.example("corporate")
        for changes in [dict(capital=0), dict(capital=100000001), dict(fiscal_year_start="2026-03-31"),
                        *[dict(flags={f: True}) for f in base["flags"] if f != "excluded_business"]]:
            with self.subTest(changes):
                self.assertTrue(self.estimate(dict(base, **changes), code=4)["error"])
        for changes in [dict(flags={"large_parent": 0}), dict(employees=-1), dict(taxable_income=True),
                        dict(fiscal_year_end="2026-02-29"), dict(fiscal_year_end="2026-03-31")]:
            self.estimate(dict(base, **changes), code=2)
        out = dict(base, fiscal_year_start="2027-04-01", fiscal_year_end="2028-03-31")
        self.estimate(out, code=4)
        self.assertEqual(len(self.estimate(out, "--allow-year-fallback")["warnings"]), 2)
        pre = self.calc(fiscal_year_start="2026-01-01", fiscal_year_end="2026-12-31", taxable_income=50000000)
        self.assertEqual(pre["taxes"]["defense_surtax"], 0)

    def test_local_override_used_in_estimate(self):
        self.record("corporate_municipal", {"per_capita": [90000] * 9, "corporate_rate": 0.08, "uneven": False})
        result = self.calc()
        self.assertEqual(result["details"]["muni_per_capita"], 90000)
        self.assertIn("corporate_municipal", "".join(result["warnings"]))


    def test_all_excess_prefectures_at_annualized_cutoff(self):
        # 半年分で各都府県の年換算の境界ちょうどと、課税標準が千円上がる場合を比べる。
        for city, maximum in [("仙台市", 40000000), ("東京都新宿区", 25000000), ("横浜市", 150000000),
                              ("静岡市", 30000000), ("名古屋市", 50000000), ("京都市", 40000000),
                              ("大阪市", 50000000), ("神戸市", 70000000)]:
            with self.subTest(city):
                changes = dict(region=city, fiscal_year_end="2026-09-30")
                standard = self.calc(**changes, business_income=maximum // 2)
                excess = self.calc(**changes, business_income=maximum // 2 + 1000)
                self.assertFalse(standard["details"]["excess"])
                self.assertTrue(excess["details"]["excess"])
                self.assertGreater(excess["taxes"]["corporate_business_tax"], standard["taxes"]["corporate_business_tax"])
                self.assertEqual(excess["taxes"]["special_corporate_business_tax"],
                                 standard["taxes"]["special_corporate_business_tax"])

    def test_month_fraction_and_defense(self):
        r = self.calc(fiscal_year_end="2026-04-15", taxable_income=3000999)
        # 所得の端数999円が枠の端数より大きい。666,000×15%＋2,334,000×23.2%=641,388。
        # 防衛分 (641,300−500万÷12)→224,000×4%=8,960→8,900。
        self.assertEqual((r["months"], r["per_capita_months"]), (1, 1))
        self.assertEqual(r["taxes"]["corporate_tax"], 641300)
        self.assertEqual(r["taxes"]["defense_surtax"], 8900)
        self.assertEqual(r["details"]["muni_per_capita"], 4100)

    def test_reduced_band_compares_remainders_before_tax(self):
        # 1か月の枠の端数は666と2/3円。100,050+9,048 と 99,900+9,280 を各1回切捨て。
        for income, low, tax in [(706666, 667000, 109000), (706667, 666000, 109100),
                                 (400000, 400000, 60000), (0, 0, 0)]:
            r = self.calc(taxable_income=income, fiscal_year_end="2026-04-30")
            self.assertEqual((r["details"]["reduced_income"], r["taxes"]["corporate_tax"]), (low, tax))
        # 3か月では端数が両方0。同額なら増枠しない。300,000+232。
        r = self.calc(taxable_income=2001000, fiscal_year_end="2026-06-30")
        self.assertEqual(r["taxes"]["corporate_tax"], 300200)

    def test_each_business_band_is_rounded_separately(self):
        # 11,600＋17,600＋2,700。標準の 31,900×37%=11,803。
        r = self.calc(taxable_income=706000, fiscal_year_end="2026-04-30")
        self.assertEqual(r["details"]["business_tax_bases"], [333000, 333000, 39000])
        self.assertEqual(r["taxes"]["corporate_business_tax"], 31900)
        self.assertEqual(r["taxes"]["special_corporate_business_tax"], 11800)
        # 東京都の超過税率。12,400＋18,800＋127,100。標準は11,600＋17,600＋119,000。
        r = self.calc(region="東京都港区", business_income=2366667, fiscal_year_end="2026-04-30")
        self.assertEqual(r["details"]["business_tax_bases"], [333000, 333000, 1700000])
        self.assertEqual(r["taxes"]["corporate_business_tax"], 158300)
        self.assertEqual(r["details"]["standard_business_tax"], 148200)
        self.assertEqual(r["taxes"]["special_corporate_business_tax"], 54800)

    def test_levy_threshold_uses_tax_in_thousands(self):
        # 軽減分120万に23.2%分を足すと10,000,224円と10,001,152円。
        for income, tax, rate in [(45932000, 10000200, "0.01"), (45936000, 10001100, "0.018")]:
            r = self.calc(taxable_income=income)
            self.assertEqual((r["taxes"]["corporate_tax"], r["details"]["pref_rate"]), (tax, rate))

    def test_ward_fixed_tax_is_prorated_once(self):
        for end, fixed in [("2026-04-30", 5800), ("2026-07-31", 23300), ("2027-03-31", 70000)]:
            r = self.calc(region="東京都港区", fiscal_year_end=end, taxable_income=0)
            self.assertEqual((r["details"]["pref_per_capita"], r["details"]["muni_per_capita"]), (fixed, 0))
            self.assertEqual(r["total"], fixed)

    def test_losses_are_clamped_independently(self):
        for changes, national, local in [(dict(taxable_income=-10), 0, 0),
                                         (dict(taxable_income=-1, business_income=1000000), 0, 35000),
                                         (dict(taxable_income=1000000, business_income=-1), 150000, 0)]:
            r = self.calc(**changes)
            self.assertEqual((r["taxes"]["corporate_tax"], r["taxes"]["corporate_business_tax"]),
                             (national, local))
            self.assertIn("赤字のため所得を0として計算しました（欠損金の繰越し・繰戻しは扱いません）。", r["notes"])
        self.assertEqual(self.calc(taxable_income=-1)["total"], 71600)

    def test_capital_floor(self):
        for amount in (-1, 0, 9999999):
            result = self.estimate(dict(self.example("corporate"), capital_for_per_capita=amount), code=2)
            self.assertIn("資本金＋資本準備金", result["error"])
        self.assertEqual(self.calc(capital_for_per_capita=10000000)["details"]["muni_per_capita"], 50000)

    def test_year_fallback_never_reuses_older_record(self):
        self.record("corporate_municipal", {"per_capita": [90000]*9, "corporate_rate": 0.08, "uneven": False})
        data = dict(self.example("corporate"), fiscal_year_start="2027-04-01", fiscal_year_end="2028-03-31")
        r = self.estimate(data, "--allow-year-fallback")
        self.assertIn("記録", "".join(r["warnings"]))
        self.assertEqual(r["details"]["muni_per_capita"], 50000)
        self.assertEqual((r["year"], r["local_year"]), (2027, 2026))
