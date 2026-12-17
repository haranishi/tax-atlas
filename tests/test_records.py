import json
from decimal import Decimal

from support import AtlasCase


class Records(AtlasCase):
    def test_exact_decimal_and_two_entries(self):
        self.record("property_tax_rate", 0.015123456789, status="confirmed",
                    url="https://www.city.yurihonjo.lg.jp/tax", quote="税率は1.5123456789％")
        self.record("note:memo", "テストの注記", unit="text")
        path = self.home / "records/JP-052108.json"
        doc = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        self.assertEqual(doc["values"]["property_tax_rate"]["value"], Decimal("0.015123456789"))
        self.assertEqual(len(doc["values"]), 2)
        self.assertEqual(doc["applies"]["year"], 2026)
        self.assertTrue(all(s["checked_at"] for s in doc["sources"].values()))

    def test_official_domains(self):
        from taxlib.sources import official
        for host in ("nta.go.jp", "www.pref.akita.jp", "town.komono.mie.jp", "www.city.nagoya.jp",
                     "metro.tokyo.jp", "kyoukaikenpo.or.jp", "www.irs.gov", "www.gov.uk", "gob.mx",
                     "tax.state.ny.us", "www.destatis.de", "www.bzst.de", "ec.europa.eu", "www.gc.ca"):
            self.assertTrue(official(host), host)
        for host in ("notgo.jp", "lg.jp.example.com", "city.example.jp", "city.example.co.jp",
                     "city.co.jp", "example.or.jp", "tax.gov.jp", "gov.zzz", "fake-kyoukaikenpo.or.jp"):
            self.assertFalse(official(host), host)

    def test_real_city_type_location_and_hepburn(self):
        from taxlib.sources import official

        for host in ("city.yurihonjo.akita.jp", "WWW.CITY.YURIHONJOU.AKITA.JP", "city.shibuya.tokyo.jp",
                     "town.ugo.akita.jp", "pref.aichi.jp", "city.nagoya.jp", "vill.asuka.nara.jp",
                     "city.sapporo.hokkaido.jp", "town.kutchan.hokkaido.jp", "city.bunkyo.tokyo.jp",
                     "city.monbetsu.hokkaido.jp", "city.mombetsu.hokkaido.jp", "city.osaka.osaka.jp",
                     "city.oosaka.osaka.jp", "city.yubari.hokkaido.jp", "city.yuubari.hokkaido.jp",
                     "city.senboku.akita.jp", "city.semboku.akita.jp", "town.namporo.hokkaido.jp",
                     "city.minami-alps.yamanashi.jp", "city.joetsu.niigata.jp", "city.anjo.aichi.jp"):
            self.assertTrue(official(host), host)
        for host in ("city.example.tokyo.jp", "city.yurihonjo.tokyo.jp", "pref.yokohama.jp",
                     "city.aichi.jp", "pref.ugo.akita.jp", "town.yurihonjo.akita.jp", "city.ugo.akita.jp",
                     "city.shibuyaku.tokyo.jp", "vill.shibuya.tokyo.jp", "city.yurihonjo.akita.jp.example.org"):
            self.assertFalse(official(host), host)

    def test_foreign_government_zones(self):
        from taxlib.sources import official

        for host in ("www.irs.gov", "gov.uk", "WWW.GOV.UK", "tax.GOB.CL", "gov.mo", "go.id", "www.go.cr",
                     "STATE.CA.US", "WWW.GC.CA", "gov.vn", "gov.hk", "gov.au", "gov.it", "go.ug", "gov.cn"):
            self.assertTrue(official(host), host)
        for host in ("tax.gov.io", "evil.gob.de", "evil.gov.me", "gov", "tax.gov.jp", "fauxgov.uk"):
            self.assertFalse(official(host), host)

    def test_jp_rejects_local_keys_on_write_and_validate(self):
        for key in ("individual_surtax", "exemption_per_capita", "region_grade", "property_tax_rate",
                    "city_planning_tax", "national_health_insurance", "corporate_municipal",
                    "corporate_prefecture", "offices"):
            self.record(key, 0, "JP", code=2)
        self.assertFalse(self.home.exists())
        self.record("note:memo", "国の記録", "JP")
        self.record("component:a", {"label": "国", "amount": 1}, "JP")
        self.run_cli("validate")
        path = self.home / "records/JP.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["values"]["property_tax_rate"] = {"value": 0.014, "unit": "rate", "status": "user", "source": "note:memo"}
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.run_cli("validate", code=1)

    def test_private_record_directories(self):
        import os
        previous = os.umask(0o022)
        try:
            self.record("note:test", "例")
        finally:
            os.umask(previous)
        for folder in (self.home, self.home / "records"):
            self.assertEqual(folder.stat().st_mode & 0o777, 0o700)

    def test_reject_dangerous_or_unofficial_url(self):
        for url in ("https://city.example.co.jp", "https://lg.jp.example.com", "https://go.jp@evil.example",
                    "https://user@www.nta.go.jp", "https://ｅ.go.jp", "https://秋田.lg.jp", "file:///x",
                    "javascript:alert(1)", "https://.go.jp", "https://foo.go.jp:bad", "https://evil\\@x.go.jp",
                    "https://evil\n.go.jp", "https://[", "http://a.go.jp.evil.jp"):
            with self.subTest(url):
                self.record("property_tax_rate", 0.015, status="confirmed", url=url, quote="1.5％", code=1)
        self.assertFalse(self.home.exists())

    def test_status_evidence(self):
        for quote in (None, "", "公式の税率"):
            self.record("property_tax_rate", 0.01, quote=quote, status="confirmed",
                        url="https://www.nta.go.jp/", code=1)
        self.record("property_tax_rate", 0.01, status="confirmed", quote="1%", code=1)
        self.record("property_tax_rate", 0.01, title=None, code=1)
        self.record("property_tax_rate", 0.01, url="file:///etc/passwd", code=1)
        self.record("note:x", "窓口の情報", status="confirmed", url="https://www.nta.go.jp/", quote="窓口")

    def test_reject_shapes_and_limits(self):
        for key, value in [("unknown", 0), ("note:", ""), ("property_tax_rate", True),
                           ("property_tax_rate", -1), ("city_planning_tax", {"rate": 0.01, "area": "町"}),
                           ("region_grade", 3), ("national_health_insurance", []),
                           ("offices", [{"name": "担当", "for": "税"}]),
                           ("exemption_per_capita", {"base": 1}), ("individual_surtax", {}),
                           ("corporate_municipal", {"per_capita": [1], "corporate_rate": 0.06, "uneven": True}),
                           ("component:x", {"label": "税", "amount": -1}),
                           ("component:x", {"label": "税", "amount": 1, "rate": 0.1}),
                           ("component:x", {"label": "税", "brackets": [[5, 0.2]]}),
                           ("component:x", {"label": "税", "brackets": [[5, 0], [2, 0], [None, 1]]})]:
            with self.subTest(key, value=value):
                self.record(key, value, code=1)
        self.assertFalse(self.home.exists())

    def test_existing_file_checked_and_preserved(self):
        directory = self.home / "records"
        directory.mkdir(parents=True)
        path = directory / "JP-052108.json"
        for content in ("null", "[]", "{", '{"values":{}}'):
            path.write_text(content, encoding="utf-8")
            self.record("note:test", "検査", code=1)
            self.assertEqual(path.read_text(encoding="utf-8"), content)

    def test_path_escape(self):
        self.record("note:x", "テスト", region="../../anywhere", code=3)
        self.tmp.joinpath("real").mkdir()
        self.home.mkdir()
        (self.home / "records").symlink_to(self.tmp / "real", target_is_directory=True)
        self.record("note:x", "テスト", code=1)
        self.assertFalse(list(self.tmp.joinpath("real").iterdir()))

    def test_no_overwrite_across_years(self):
        self.record("property_tax_rate", 0.015)
        target = self.home / "records/JP-052108.json"
        old = target.read_bytes()
        self.record("property_tax_rate", 0.018, year=2027, code=1)
        self.assertEqual(old, target.read_bytes())

    def test_refuse_untrusted_data_on_read(self):
        self.record("property_tax_rate", 0.015, status="confirmed", quote="1.5％", url="https://www.nta.go.jp/")
        target = self.home / "records/JP-052108.json"
        raw = target.read_text(encoding="utf-8")
        for old, new in [("www.nta.go.jp", "city.example.co.jp"), ("1.5％", "数字なし"),
                         ("0.015", "false"), ("0.015", "1e99999"), ("fiscal-year", "other")]:
            with self.subTest(new):
                target.write_text(raw.replace(old, new), encoding="utf-8")
                self.estimate(self.example("individual"), code=1)
                self.run_cli("profile", "--region", "由利本荘市", "--type", "corporate", code=1)
