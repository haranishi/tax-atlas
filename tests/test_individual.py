from decimal import Decimal
from unittest.mock import patch

from support import AtlasCase


class Individual(AtlasCase):
    def simple(self, profit=3000000, **other):
        data = self.example("individual")
        data.update(business=dict(data["business"], revenue=profit, expenses=0, blue_deduction=0),
                    deductions={k: 0 for k in data["deductions"]}, family={"dependents": []},
                    national_health_insurance=False, national_pension=False)
        data.update(other)
        return data

    def test_yurihonjo_by_hand(self):
        result = self.estimate(self.example("individual"))
        # 事業所得 5,234,567−650,000。国保所得割の基準 4,154,567、未就学児1人。
        # 医療 357,292.762+56,250+26,000、支援 112,173.309+29,500。
        # 介護 116,327.876+28,000、子ども 16,618.268+3,400。各区分で100円未満切捨て。
        self.assertEqual(result["details"]["health_components"], {
            "medical": 439500, "support": 141600, "care": 144300, "child": 20000})
        # 年金 17,920×24。社保 1,175,480、共済 120,000、医療費控除 30,000。
        # 所得税 1,839,000×5%=91,950、復興税 1,930.95→1,930、計93,880→93,800。
        # 住民税 2,499,000×4%−1,000→98,900、同×6%−1,500→148,400、均等割等5,800。
        # 事業税 (5,234,567−2,900,000)→2,334,000×5%。
        self.assertEqual(result["details"]["reconstruction_tax"], 1930)
        self.assertEqual(result["taxes"], {"income_tax": 93800, "resident_tax": 253100,
                                           "individual_business_tax": 116700,
                                           "national_health_insurance": 745400, "national_pension": 430080})
        self.assertEqual((result["total"], result["take_home"]), (1639080, 3595487))
        self.assertEqual(result["used"]["national_health_insurance"]["jurisdiction"], "JP-052108")
        self.assertIn("住民税などは翌年度に課税されます。翌年度の値を収録していない項目は2026年度の値を使います。",
                      result["warnings"])
        self.assertIn("消費税", "".join(result["notes"]))

    def test_designated_city(self):
        d = self.estimate(self.simple(3001234, region="横浜市中区"))["details"]
        # 課税所得 2,571,000。翌年度の県は2.018%−調整500、横浜市は8%−調整2,000。
        self.assertEqual(Decimal(d["pref_rate"]), Decimal("0.02018"))
        self.assertEqual((d["pref_levy"], d["muni_levy"]), (51300, 203600))
        self.assertEqual((d["pref_per_capita"], d["muni_per_capita"]), (1300, 3900))
        nagoya = self.estimate(self.simple(region="名古屋市"))["details"]
        self.assertEqual(Decimal(nagoya["muni_rate"]), Decimal("0.077"))
        self.assertEqual(nagoya["muni_per_capita"], 2800)

    def test_exemption_and_adjustment(self):
        self.assertEqual(self.estimate(self.simple(380000))["taxes"]["resident_tax"], 0)
        self.assertEqual(self.estimate(self.simple(380001))["taxes"]["resident_tax"], 5800)
        family = {"dependents": [{"age": 12, "income": 0}]}
        # 扶養1人。均等割 280,000×2+100,000+168,000、所得割 350,000×2+100,000+320,000。
        for amount, tax in [(828000, 0), (828001, 5800), (1120000, 5800)]:
            self.assertEqual(self.estimate(self.simple(amount, family=family))["taxes"]["resident_tax"], tax)
        # 特定扶養、課税 2,100,000。差額 50,000+180,000−100,000=130,000。
        family["dependents"][0]["age"] = 20
        d = self.estimate(self.simple(2980000, family=family))["details"]
        self.assertEqual((d["pref_adjustment"], d["muni_adjustment"]), (2600, 3900))
        self.assertEqual(self.estimate(self.simple(25000001))["details"]["pref_adjustment"], 0)

    def test_dependents_and_spouse_tables(self):
        family = {"spouse": {"age": 70, "income": 620000},
                  "dependents": [{"age": age, "income": 0} for age in (15, 16, 19, 22, 23, 70)]
                  + [{"age": 71, "income": 620000, "cohabiting_parent": True},
                     {"age": 20, "income": 950000}, {"age": 21, "income": 1230001}]}
        d = self.estimate(self.simple(9500000, family=family))["details"]
        self.assertEqual((d["income_spouse"], d["resident_spouse"]), (320000, 260000))
        self.assertEqual(d["income_dependents"], 380000*2 + 630000*2 + 480000 + 580000 + 510000)
        self.assertEqual(d["resident_dependents"], 330000*2 + 450000*2 + 380000 + 450000 + 450000)
        family["spouse"]["income"] = 1000000
        d = self.estimate(self.simple(9500001, family=family))["details"]
        self.assertEqual((d["income_spouse"], d["resident_spouse"]), (120000, 110000))
        self.assertEqual(self.estimate(self.simple(10000001, family=family))["details"]["income_spouse"], 0)

    def test_salary_and_profit_loss(self):
        for salary, expected in [(740999, 0), (741000, 1000), (2190999, 1450999), (2191000, 1451000),
                                 (2193000, 1453000), (2196000, 1456000), (2203999, 1460000),
                                 (3604000, 2443200), (7000000, 5200000), (8500001, 6550001)]:
            with self.subTest(salary):
                result = self.estimate(self.simple(0, salary=salary))
                self.assertEqual(result["details"]["salary_income"], expected)
        self.assertIn("所得金額調整控除", "".join(result["notes"]))
        data = self.simple(50000, salary=800000)
        data["business"].update(blue_deduction=650000)
        self.assertEqual(self.estimate(data)["details"]["blue_deduction"], 50000)
        data["business"]["expenses"] = 180000
        d = self.estimate(data)["details"]
        self.assertEqual((d["blue_deduction"], d["total_income"]), (0, 0))

    def test_medical_and_explicit_social(self):
        data = self.simple(1000000, national_pension=True)
        data["deductions"].update(medical_paid=99000, medical_reimbursed=10000, social_insurance=123456)
        r = self.estimate(data)
        self.assertEqual(r["details"]["medical_deduction"], 39000)
        self.assertEqual(r["details"]["social_insurance"], 123456)
        self.assertEqual(r["take_home"], 1000000 - r["total"])
        self.assertEqual(r["total"], r["taxes"]["resident_tax"] + 123456)
        data["deductions"]["medical_paid"] = 9000000
        self.assertEqual(self.estimate(data)["details"]["medical_deduction"], 2000000)

    def test_health_reduction_caps_and_age_limits(self):
        data = self.simple(0, age=39, national_health_insurance=True, national_pension=True,
                           family={"spouse": {"age": 60, "income": 0}, "dependents": [{"age": 4, "income": 0}]})
        r = self.estimate(data)
        # 7割軽減。子ども分は18歳以上2人×(1,600+100)×0.3→1,000。介護は配偶者だけ。
        self.assertEqual(r["details"]["health_components"],
                         {"medical": 24600, "support": 8800, "care": 4200, "child": 1000})
        self.assertEqual(r["taxes"]["national_pension"], 215040)
        for age, care, pension in [(19, 0, 0), (20, 0, 215040), (59, 170000, 215040),
                                   (60, 170000, 0), (64, 170000, 0), (65, 0, 0)]:
            result = self.estimate(self.simple(50000000, age=age, national_health_insurance=True, national_pension=True))
            self.assertEqual(result["taxes"]["national_health_insurance"], 960000 + care)
            self.assertEqual(result["taxes"]["national_pension"], pension)

    @patch("taxlib.national.table", return_value=None)  # 料率が未収録の市区町村と同じ状態
    def test_missing_and_exempt(self, _):
        data = self.simple(region="東京都港区", national_health_insurance=True)
        data["business"]["category"] = "unknown"
        r = self.estimate(data, code=4)
        self.assertEqual(len(r["missing"]), 2)
        self.assertIsNone(r["taxes"]["national_health_insurance"])
        self.assertIsNone(r["taxes"]["individual_business_tax"])
        data["business"]["category"] = "exempt"
        data["national_health_insurance"] = False
        self.assertEqual(self.estimate(data)["taxes"]["individual_business_tax"], 0)

    def test_business_region_and_months(self):
        data = self.simple(3450999, business_region="京都府京都市")
        data["business"].update(months=6, category="3-reduced", blue_deduction=650000)
        r = self.estimate(data)
        self.assertEqual(r["taxes"]["individual_business_tax"], 60000)
        self.assertEqual(r["business_region"]["prefecture"]["code"], "26")
        self.estimate(dict(data, business_region="府中市"), code=3)

    def test_owner_allowance_rounded_up_before_subtraction(self):
        # 290万円×5/12=1,208,333…、×7/12=1,691,666…。
        for months, allowance, base, tax in [(5, 1209000, 1791000, 89500), (7, 1692000, 1308000, 65400),
                                             (12, 2900000, 100000, 5000)]:
            data = self.simple(3000999)
            data["business"]["months"] = months
            r = self.estimate(data)
            self.assertEqual(r["details"]["business_tax_deduction"], allowance)
            self.assertEqual((r["details"]["business_tax_base"], r["taxes"]["individual_business_tax"]), (base, tax))

    def test_medical_threshold_is_whole_yen(self):
        data = self.simple(1000019)
        data["deductions"].update(medical_paid=100000, medical_reimbursed=1000)
        # 5%の50,000.95円を50,000円にしてから引く。
        self.assertEqual(self.estimate(data)["details"]["medical_deduction"], 49000)

    def test_health_excludes_older_members_and_their_income(self):
        # 加入者1人、所得0で7割軽減。48,500、11,800、1,700 の3割を区分ごとに切捨て。
        elder = {"age": 75, "income": 8000000}
        for profit, age, spouse, dependent in [(0, 74, elder, elder), (8000000, 75, {"age": 74, "income": 0}, elder),
                                               (8000000, 75, elder, {"age": 20, "income": 0})]:
            data = self.simple(profit, age=age, national_health_insurance=True,
                               family={"spouse": spouse, "dependents": [dependent]})
            r = self.estimate(data)
            self.assertEqual(r["details"]["health_components"], {"medical": 14500, "support": 3500,
                                                                 "child": 500, "care": 0})
            self.assertIn("75歳以上の人は後期高齢者医療制度の対象のため国保の試算から除きました"
                          "（その保険料は含めていません。軽減の判定でも数えていません）。", r["notes"])
        # 80万円は1人なら2割軽減、2人と数えると5割軽減。
        data = self.simple(800000, age=74, national_health_insurance=True,
                           family={"dependents": [{"age": 75, "income": 0}]})
        r = self.estimate(data)
        self.assertEqual(r["details"]["health_reduction"], "0.2")
        self.assertEqual(r["taxes"]["national_health_insurance"], 92800)
        for city in ("由利本荘市", "横手市"):
            r = self.estimate(self.simple(age=75, region=city, national_health_insurance=True))
            self.assertEqual(r["taxes"]["national_health_insurance"], 0)

    def test_pension_for_spouse_and_dependents(self):
        family = {"spouse": {"age": 20, "income": 0}, "dependents": []}
        data = self.simple(age=59, family=family, national_pension=True)
        r = self.estimate(data)
        self.assertEqual(r["taxes"]["national_pension"], 430080)
        self.assertIn("国民年金は2026年度の月額で12か月分の概算です。", r["notes"])
        self.assertIn("配偶者は国民年金の第1号被保険者として含めました（厚生年金に入っている場合は "
                      "family.spouse.national_pension を false にしてください）。", r["notes"])
        family["spouse"]["income"] = 1
        self.assertIn("family.spouse.national_pension", self.estimate(data, code=2)["error"])
        self.assertEqual(self.estimate(dict(data, national_pension=False))["taxes"]["national_pension"], 0)
        family["dependents"] = [{"age": 20, "income": 0, "national_pension": True},
                                {"age": 59, "income": 0}, {"age": 19, "income": 0, "national_pension": True},
                                {"age": 60, "income": 0, "national_pension": True},
                                {"age": 24, "income": 0, "national_pension": False}]
        for flag, expected in [(False, 430080), (True, 645120)]:
            family["spouse"]["national_pension"] = flag
            r = self.estimate(data)
            self.assertEqual(r["taxes"]["national_pension"], expected)
            self.assertIn("扶養親族", "".join(r["notes"]))
        family["spouse"]["national_pension"] = 1
        self.estimate(data, code=2)
        family["spouse"] = {"age": 60, "income": 10000}
        self.assertEqual(self.estimate(data)["taxes"]["national_pension"], 430080)
        family["dependents"][0]["national_pension"] = "false"
        self.estimate(data, code=2)

    def test_minor_exemption_both_limits(self):
        # 通常なら課税標準920,000円。所得割35,800＋53,700、均等割と森林環境税5,800。
        for age, income, expected in [(17, 1350000, 0), (18, 1350000, 95300), (17, 1350001, 95300)]:
            r = self.estimate(self.simple(income, age=age))
            self.assertEqual(r["taxes"]["resident_tax"], expected)
            self.assertIn("障害者・寡婦・ひとり親の非課税判定には対応していません。", r["notes"])
            if not expected:
                self.assertIn("未成年者", "".join(r["notes"]))
                for key in ("pref_per_capita", "muni_per_capita", "pref_levy", "muni_levy", "forest_environment_tax"):
                    self.assertEqual(r["details"][key], 0)

    def test_grade_applies_to_two_parts_only(self):
        self.record("region_grade", "3", "JP-052035")
        r = self.estimate(self.simple(400000, region="横手市"))
        self.assertEqual(r["details"]["exemption_per_capita"], 380000)
        self.assertEqual(r["taxes"]["resident_tax"], 5800)
        self.assertIn("3級地の基準で判定しています。", r["checks"])
        self.assertEqual(r["used"]["region_grade"]["value"], "3")
        self.record("region_grade", "2", "JP-052035")
        # 315,000×2＋100,000＋189,000。
        r = self.estimate(self.simple(919000, region="横手市", family={"dependents": [{"age": 3, "income": 0}]}))
        self.assertEqual(r["details"]["exemption_per_capita"], 919000)
        self.assertEqual(r["taxes"]["resident_tax"], 0)
        self.record("region_grade", "1")
        self.assertEqual(self.estimate(self.simple(400000))["details"]["exemption_per_capita"], 380000)

    @patch("taxlib.national.apply")  # 料率が未収録の市区町村と同じ状態
    def test_missing_premiums_and_business_notes(self, _):
        data = self.simple(salary=900000, business_region="由利本荘市", region="横手市",
                           national_health_insurance=True)
        r = self.estimate(data, code=4)
        self.assertIn("事業所のある市区町村の住民税均等割は含めていません。", r["notes"])
        self.assertIn("給与から引かれる社会保険料を含めていません。源泉徴収票の金額を deductions.social_insurance に指定してください。", r["notes"])
        self.assertIn("国民健康保険が未算入のため、所得税・住民税は実際より高く出ています。", r["notes"])
        data.update(region="由利本荘市", family={"dependents": [{"age": 19, "income": 5000}]})
        data["deductions"]["social_insurance"] = 0
        notes = self.estimate(data)["notes"]
        self.assertIn("国保の軽減判定では、給与所得者等の数を最大1人として計算しています。", notes)
        self.assertNotIn("事業所のある", "".join(notes))
        self.assertNotIn("源泉徴収票", "".join(notes))

    def test_invalid_input(self):
        for change in [dict(salary=-1), dict(age=True), dict(national_pension=1), dict(family=[]),
                       dict(family={"dependents": [1]}), dict(deductions=None), dict(unexpected=3)]:
            self.estimate(self.simple(**change), code=2)
        for change in [dict(months=13), dict(months=0), dict(category=1), dict(category=[]),
                       dict(blue_deduction=660000), dict(revenue=10**18), dict(expenses=-1)]:
            data = self.simple()
            data["business"].update(change)
            self.estimate(data, code=2)


    def test_recorded_surtax_and_health(self):
        self.record("individual_surtax", {"per_capita": 300, "income_rate": 0.001}, region="JP-05")
        r = self.estimate(self.simple(3000000, national_health_insurance=True))
        self.assertEqual(r["details"]["pref_per_capita"], 1300)
        self.assertEqual(Decimal(r["details"]["pref_rate"]), Decimal("0.041"))
        self.assertIn("異なります", "".join(r["warnings"]))
        self.record("national_health_insurance", r["used"]["national_health_insurance"]["value"],
                    region="JP-141003", code=1)  # CLIの小数文字列は記録用の数値に使えない
        from taxlib.common import bundled
        from taxlib.records import exact_json
        rule = bundled("jp/local/detail/052108.json")["values"]["national_health_insurance"]
        self.run_cli("record", "--region", "JP-141003", "--year", 2026, "--key", "national_health_insurance",
                     "--unit", rule["unit"], "--value", exact_json(rule["value"]), "--status", "user",
                     "--title", "架空の料率")
        other = self.estimate(self.simple(3000000, region="横浜市", national_health_insurance=True))
        self.assertEqual(other["taxes"]["national_health_insurance"], r["taxes"]["national_health_insurance"])
        self.assertEqual(other["used"]["national_health_insurance"]["origin"], "record")
