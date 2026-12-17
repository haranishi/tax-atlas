import json
import re
from decimal import Decimal

from support import ROOT, SKILL, AtlasCase


class National(AtlasCase):
    def table(self, name):
        from taxlib.common import bundled

        return bundled(name)

    def profile(self, region, kind="individual"):
        return self.run_cli("profile", "--region", region, "--type", kind)

    def tax_offices(self, region):
        rows = self.profile(region, "corporate")["values"]["offices"]["value"]
        return [row["name"] for row in rows if "法人税" in row["for"]]

    def test_table_matches_hand_checked_city(self):
        """手で確かめた由利本荘市の値と、全国の一覧表の値が一致する。"""
        from taxlib.national import nhi_value

        doc = self.table("jp/local/nhi-fy2026.json")
        detail = self.table("jp/local/detail/052108.json")["values"]
        value, _ = nhi_value(doc, doc["rows"]["052108"])
        checked = detail["national_health_insurance"]["value"]["components"]
        self.assertEqual(len(value["components"]), len(checked))
        for built, expected in zip(value["components"], checked):
            for key in ("id", "income_rate", "per_person", "per_household", "cap"):
                self.assertEqual(built[key], expected[key], (built["id"], key))
        rate = self.table("jp/local/city-planning-fy2024.json")["rows"]["052108"]
        self.assertEqual(rate, detail["city_planning_tax"]["value"]["rate"])
        grade = self.table("jp/grades.json")["rows"]["052108"][0]
        self.assertEqual(grade[0], detail["region_grade"]["value"])

    def test_city_planning_covers_every_municipality(self):
        rates = self.table("jp/local/city-planning-fy2024.json")["rows"]
        codes = {city["code"] for city in self.table("jp/codes.json")["municipalities"]}
        self.assertEqual(set(rates), codes)
        none = min(code for code, rate in rates.items() if not rate)
        text = self.run_cli("profile", "--region", "JP-" + none, "--type", "individual", structured=False)
        self.assertIn("| 都市計画税 | 課税なし", text)

    def test_estimate_uses_the_municipal_rate(self):
        data = dict(self.example("individual"), region="東京都世田谷区")
        result = self.estimate(data)
        self.assertGreater(result["taxes"]["national_health_insurance"], 0)
        self.assertEqual(result["used"]["national_health_insurance"]["status"], "confirmed")

    def test_previous_year_rate_is_labelled(self):
        rows = self.table("jp/local/nhi-fy2026.json")["rows"]
        older = min(code for code, row in rows.items() if row[1] == 2025)
        result = self.profile("JP-" + older)
        self.assertIn("2025年度の料率", "".join(result["warnings"]))
        self.assertEqual(result["values"]["national_health_insurance"]["year"], 2025)

    def test_ward_picks_its_tax_office(self):
        self.assertEqual(self.tax_offices("横浜市鶴見区"), ["鶴見税務署"])

    def test_split_city_marks_partial_offices(self):
        names = self.tax_offices("旭川市")
        self.assertEqual(len(names), 2)
        self.assertTrue(all("区域の一部" in name for name in names), names)

    def test_asset_levy_uses_property_tax(self):
        from taxlib.insurance import health_premiums

        part = {"id": "medical", "income_rate": Decimal("0.05"), "per_person": 20000,
                "per_household": 10000, "cap": 660000, "asset_rate": Decimal("0.2")}
        rule = {"components": [part], "income_deduction": 430000,
                "preschool_per_person_reduction": Decimal("0.5"),
                "reduction": {"base": 430000, "per_extra_earner": 100000, "levels": []}}
        members = [{"age": 40, "income": 2430000}]
        self.assertEqual(health_premiums(rule, members)[0]["medical"], 130000)
        self.assertEqual(health_premiums(rule, members, 50000)[0]["medical"], 140000)

    def value(self, region, key, kind="individual"):
        return self.profile("JP-" + region, kind)["values"][key]

    def test_validate_reports_coverage(self):
        coverage = self.run_cli("validate")["coverage"]
        for label in ("都市計画税", "級地", "税務署", "市区町村の公式サイト"):
            self.assertEqual(coverage[label], 1741, label)
        self.assertIn("国保", coverage)
        self.assertLess(coverage["市区町村の税担当課の電話"], 1741)

    def test_city_planning_rows_are_not_shifted(self):
        """総務省の令和7年度の表は行がずれていた。松江市・江府町・岡山市の並びの値を固定する。"""
        for code, rate in (("322016", "0.002"), ("314030", "0"), ("331007", "0.003"), ("325287", "0"),
                           ("462012", "0.003"), ("052108", "0.001")):
            self.assertEqual(Decimal(str(self.value(code, "city_planning_tax")["value"]["rate"])), Decimal(rate), code)

    def test_city_planning_change_cites_its_own_list(self):
        entry = self.value("093017", "city_planning_tax")
        self.assertEqual(Decimal(str(entry["value"]["rate"])), Decimal("0.0012"))
        self.assertEqual(entry["year"], 2025)
        self.assertIn("tochigi", entry["source"]["url"])

    def test_build_stops_on_a_shifted_city_planning_list(self):
        """町に大都市の課税標準額が入った表は、作成の段階で止める。"""
        import runpy
        import zipfile

        tool = runpy.run_path(str(ROOT / "tools/build_national_data.py"), run_name="tool")
        texts = ["314030", "合計", "131008"]
        shared = "".join(f"<si><t>{text}</t></si>" for text in texts)
        rows = "".join(f'<row><c r="A{n}" t="s"><v>{code}</v></c><c r="F{n}" t="s"><v>1</v></c>'
                       f'<c r="T{n}"><v>{base}</v></c><c r="U{n}"><v>0.2</v></c></row>'
                       for n, (code, base) in enumerate(((2, "5000000"), (0, "1500000000")), 1))
        ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
        path = self.tmp / "shifted.xlsx"
        with zipfile.ZipFile(path, "w") as book:
            book.writestr("xl/sharedStrings.xml", f'<sst xmlns="{ns}">{shared}</sst>')
            book.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{ns}"><sheetData>{rows}</sheetData></worksheet>')
        with self.assertRaisesRegex(ValueError, "行のずれ"):
            tool["city_planning"](path, {"314030": {"name": "江府町"}})

    def test_special_provision_is_applied_and_explained(self):
        """中泊町は条例の特例で、令和8年度の均等割が半額・平等割が0円。"""
        result = self.profile("JP-023876")
        parts = {p["id"]: p for p in result["values"]["national_health_insurance"]["value"]["components"]}
        self.assertEqual((parts["medical"]["per_person"], parts["medical"]["per_household"]), (9900, 0))
        self.assertTrue(any("均等割が半額" in check for check in result["checks"]))

    def test_excerpt_only_rows_are_shown_but_not_used(self):
        """原本を取れず抜粋から収録した行は「未確認」で、試算には使わない。"""
        for key in ("national_health_insurance", "property_tax_rate"):
            entry = self.value("232017", key)
            self.assertEqual(entry["status"], "unverified", key)
        result = self.estimate(dict(self.example("individual"), region="愛知県豊橋市"), code=4)
        self.assertIsNone(result["taxes"]["national_health_insurance"])
        self.assertTrue(any("確認済み料率がない" in note for note in result["missing"]))

    def test_same_named_towns_are_not_mixed_up(self):
        """山形の小国町に熊本の小国町の料率が入っていた。値を固定し、検査でも止める。"""
        from taxlib import validate
        from taxlib.common import AtlasError, bundled

        entry = self.value("064017", "national_health_insurance")
        self.assertEqual(Decimal(str(entry["value"]["components"][0]["income_rate"])), Decimal("0.0555"))
        self.assertIn("oguni.yamagata.jp", entry["source"]["url"])
        doc = json.loads((SKILL / "data/jp/local/nhi-fy2026.json").read_text(encoding="utf-8"), parse_float=Decimal)
        doc["sources"]["x"] = {"url": "https://www.town.kumamoto-oguni.lg.jp/", "title": "国民健康保険税",
                               "checked_at": "2026-12-17"}
        doc["rows"]["064017"][0] = "x"
        cities = {c["code"]: c for c in bundled("jp/codes.json")["municipalities"]}
        with self.assertRaisesRegex(AtlasError, "別の都道府県"):
            validate.health(doc, cities)

    def test_specified_social_insurance_needs_no_local_rate(self):
        """社会保険料を指定したら、国保の料率が使えない地域でも「未算入」にしない。"""
        data = dict(self.example("individual"), region="愛知県豊橋市")
        data["deductions"] = dict(data["deductions"], social_insurance=500000)
        result = self.estimate(data)
        self.assertEqual(result["missing"], [])
        self.assertIsNone(result["details"]["insurance_estimates"]["national_health_insurance"])
        self.assertNotIn("実際より高く", "".join(result["notes"]))

    def test_offices_cite_their_own_prefecture(self):
        entry = self.value("472018", "offices")
        self.assertIn("okinawa", entry["source"]["url"])

    def test_ward_exclusion_does_not_hit_similar_names(self):
        import runpy

        tool = runpy.run_path(str(ROOT / "tools/build_national_data.py"), run_name="tool")
        areas = tool["ward_areas"]("広島市（安佐南区を除く）", ["南区", "安佐南区", "中区"])
        self.assertEqual(areas, "南区、中区")

    def test_pages_that_refuse_robots_are_not_cited(self):
        """robots.txt が自動の取得を断っているページは、出典にしない。"""
        import runpy

        tool = runpy.run_path(str(ROOT / "tools/build_national_data.py"), run_name="tool")
        cited = {s["url"] for s in self.table("jp/local/nhi-fy2026.json")["sources"].values()}
        self.assertEqual(cited & tool["ROBOTS_BLOCKED"], set())

    def test_local_page_sentences_are_not_copied(self):
        """都道府県・市区町村のページの説明文は収録しない（数字と税の見出し語、条例の本文だけ）。"""
        nhi = self.table("jp/local/nhi-fy2026.json")["rows"].values()
        fixed = self.table("jp/local/fixed-asset-fy2026.json")["rows"].values()
        surtax = self.table("jp/local/individual-surtax-fy2026.json")
        quotes = [row[6] for row in nhi] + [row[3] for row in fixed]
        quotes += [part["quote"] for table in ("prefectures", "municipalities")
                   for item in surtax[table].values() for part in (item, item.get("next", {})) if "quote" in part]
        self.assertEqual([q for q in quotes if re.search("です|ます|ません|ください", q)], [])

    def test_shared_rates_name_their_source(self):
        """府内で共通の料率を別の市の資料から取った行は、その資料と自分の市のページを示す。"""
        checks = "".join(self.profile("JP-271403")["checks"])
        self.assertIn("出典は貝塚市の資料です", checks)
        self.assertIn("city.sakai.lg.jp", checks)
