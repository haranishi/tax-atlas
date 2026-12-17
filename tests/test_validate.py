import json
from decimal import Decimal
from unittest.mock import patch

from support import AtlasCase


class Validate(AtlasCase):
    def test_bundled_and_user_files(self):
        r = self.run_cli("validate")
        self.assertEqual((r["prefectures"], r["municipalities"], r["records"]), (47, 1741, 0))
        self.assertFalse(self.home.exists())
        self.record("component:item", {"label": "架空の項目", "amount": 200}, region="US-CA")
        self.assertEqual(self.run_cli("validate")["records"], 1)
        self.assertIn("1,741", self.run_cli("validate", structured=False))

    def test_invalid_record_on_disk(self):
        self.record("property_tax_rate", 0.017)
        target = self.home / "records/JP-052108.json"
        record = json.loads(target.read_text(encoding="utf-8"))
        record["sources"]["property_tax_rate"].pop("checked_at")
        target.write_text(json.dumps(record), encoding="utf-8")
        self.run_cli("validate", code=1)
        self.estimate(self.example("individual"), code=1)

    def test_wrong_code_in_filename(self):
        path = self.home / "records"
        path.mkdir(parents=True)
        (path / "JP-999999.json").write_text("{}", encoding="utf-8")
        self.run_cli("validate", code=1)

    def alter(self, filename, change, code=1):
        from taxlib.common import read_json

        def modified(path):
            data = read_json(path)
            if path.name == filename:
                change(data)
            return data

        with patch("taxlib.validate.read_json", side_effect=modified):
            result = self.run_cli("validate", code=code)
        if code:
            self.assertIn(filename, result["error"])

    def test_coverage_and_rate_limits(self):
        self.alter("codes.json", lambda d: d["municipalities"].pop())
        self.alter("municipal-corporate-fy2026.json", lambda d: d["rows"].pop("052108"))
        self.alter("municipal-corporate-fy2026.json", lambda d: d["special_wards"][0].pop())
        self.alter("municipal-corporate-fy2026.json",
                   lambda d: d["rows"]["052108"].__setitem__(1, Decimal("0.08401")))
        self.alter("prefectures-fy2026.json", lambda d: d["prefectures"].pop("47"))
        self.alter("prefectures-fy2026.json",
                   lambda d: d["prefectures"]["01"]["corporate_tax_levy"].update(rate=Decimal("0.03")))
        self.alter("052108.json", lambda d: d["values"]["city_planning_tax"]["value"].update(rate=1))
        self.alter("income-2026.json", lambda d: d["values"]["brackets"]["value"].pop())

    def test_source_and_shape_checks(self):
        self.alter("corporate-2026.json", lambda d: d["sources"]["guide"].update(url="https://example.org"))
        self.alter("sources.json", lambda d: d["sources"]["US"].update(url="https://example.org"), code=0)
        self.alter("procedures.json", lambda d: d["items"][0].update(source="missing"))
        self.alter("insurance-2026.json", lambda d: d["values"]["health_insurance_rate"]["value"].pop("02"))
        self.alter("individual-surtax-fy2026.json", lambda d: d["prefectures"]["05"].pop("quote"))
        self.alter("expense-rules.json", lambda d: d["asset_thresholds"].update(immediate_under=-10))
        self.alter("standard-fy2026.json", lambda d: d["values"]["business_tax_rates"]["value"].update({"1": 2}))

    def test_surtax_period_shape_and_evidence(self):
        name = "individual-surtax-fy2026.json"
        for value in ("2026", 2025, True, None):
            self.alter(name, lambda d: d["prefectures"]["08"].update(ends=value))
        for change in [dict(year=2026), dict(year="2027"), dict(source="missing"), dict(quote=""),
                       dict(value={"per_capita": -1001, "income_rate": 0}), dict(unexpected=1)]:
            self.alter(name, lambda d: d["prefectures"]["14"]["next"].update(change))
        self.alter(name, lambda d: d["prefectures"]["14"]["next"].pop("quote"))
        self.alter(name, lambda d: d["prefectures"]["14"].update(next=None))

    def test_office_row_source_must_exist_and_be_official(self):
        self.alter("052108.json", lambda d: d["values"]["offices"]["value"][2].update(source="missing"))
        self.alter("052108.json", lambda d: d["sources"]["honjo"].update(url="https://example.org/"))
        self.alter("052108.json", lambda d: d["values"]["offices"]["value"][3].pop("source"), code=0)
