from support import AtlasCase


class Generic(AtlasCase):
    data = {"type": "generic", "region": "US-CA", "year": 2026, "taxable_income": 2500}

    def test_progressive_and_flat(self):
        # 1000×10% + 1000×15% + 500×20% = 350。地域分は 50 と定額 10。
        self.record("component:national", {"label": "架空の国税", "currency": "USD",
                                          "brackets": [[1000, 0.10], [2000, 0.15], [None, 0.20]]}, "US")
        self.record("component:local", {"label": "架空の地方税", "rate": 0.02, "currency": "USD"}, "US-CA")
        self.record("component:fixed", {"label": "定額", "amount": 10, "currency": "USD"}, "US-CA")
        result = self.estimate(self.data)
        self.assertEqual(result["total"], "410.00")
        self.assertEqual(result["taxes"]["component:national"], "350.00")
        self.assertEqual(result["currency"], "USD")
        self.assertIn("控除", "".join(result["notes"]))
        self.assertEqual(result["used"]["component:fixed"]["jurisdiction"], "US-CA")

    def test_overrides_and_final_rounding(self):
        self.record("component:x", {"label": "国", "rate": 0.1}, "US")
        self.record("component:x", {"label": "州", "rate": 0.00001}, "US-CA")
        result = self.estimate(self.data)
        self.assertEqual(result["total"], "0.03")
        self.assertIn("component:x", "".join(result["warnings"]))

    def test_no_data_wrong_year_and_unconfirmed(self):
        self.estimate(self.data, code=4)
        self.record("component:a", {"label": "国", "amount": 10}, "US", year=2025)
        self.record("component:b", {"label": "州", "rate": 0.1}, "US-CA", status="secondary",
                    url="https://example.org/", quote="参考値")
        result = self.estimate(self.data, code=4)
        self.assertIn("2025", "".join(result["warnings"]))
        self.assertNotIn("total", result)

    def test_no_implicit_currency_conversion(self):
        for region, code in (("US", "USD"), ("US-CA", "CAD")):
            self.record("component:" + code, {"label": "定額", "amount": 1, "currency": code}, region)
        self.estimate(self.data, code=4)

    def test_currency_may_not_be_partly_omitted(self):
        self.record("component:a", {"label": "国", "rate": 0.1, "currency": "USD"}, "US")
        self.record("component:b", {"label": "州", "amount": 10}, "US-CA")
        self.assertIn("通貨", self.estimate(self.data, code=4)["error"])

    def test_unverified_record_cannot_mask_usable_component(self):
        self.record("component:a", {"label": "国", "rate": 0.1}, "US")
        for region in ("US", "US-CA"):
            r = self.record("component:a", {"label": "未確認", "rate": 0.9}, region,
                            status="secondary", url="https://example.org", quote="参考")
            if region == "US":
                self.assertIn("確度", "".join(r["warnings"]))
        self.record("component:b", {"label": "参考", "rate": 0.25}, "US-CA",
                    status="unverified", url="https://example.org", quote="参考")
        r = self.estimate(self.data)
        self.assertEqual(r["taxes"], {"component:a": "250.00"})
        self.assertIn("component:a", "".join(r["warnings"]))

    def test_reject_bad_inputs(self):
        for amount in (True, [], {}, -1, 10**32, "3000"):
            self.estimate(dict(self.data, taxable_income=amount), code=2)
