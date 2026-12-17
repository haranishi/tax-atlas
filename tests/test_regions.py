import json
from collections import defaultdict

from support import AtlasCase, SKILL


class Regions(AtlasCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((SKILL / "data/jp/codes.json").read_text(encoding="utf-8"))

    def test_all_prefecture_municipality_pairs(self):
        from taxlib.regions import resolve

        prefs = {p["code"]: p["name"] for p in self.data["prefectures"]}
        self.assertEqual(len(self.data["municipalities"]), 1741)
        for m in self.data["municipalities"]:
            full = prefs[m["pref"]] + m["name"]
            with self.subTest(full):
                hit = resolve(full)
                self.assertEqual(hit["code"], m["code"])
                self.assertEqual(hit["jurisdiction"], "JP-" + m["code"])
                self.assertEqual(hit["prefecture"]["code"], m["pref"])
                self.assertEqual(hit["country"], "JP")

    def test_every_unqualified_name_including_wards(self):
        from taxlib.regions import candidates

        names = defaultdict(list)
        for entry in self.data["municipalities"] + self.data["wards"]:
            names[entry["name"]].append(entry["code"])
        for name, expected in names.items():
            with self.subTest(name):
                hits = candidates(name)
                self.assertCountEqual([h.get("ward", h["municipality"])["code"] for h in hits], expected)

    def test_all_designated_wards(self):
        from taxlib.regions import resolve

        cities = {m["code"]: m["name"] for m in self.data["municipalities"]}
        for w in self.data["wards"]:
            hit = resolve(cities[w["city"]] + w["name"])
            self.assertEqual(hit["code"], w["city"])
            self.assertEqual(hit["ward"]["code"], w["code"])

    def test_ambiguous_and_unknown(self):
        for name, count in [("府中市", 2), ("伊達市", 2), ("北区", 11), ("港区", 3), ("中区", 5),
                            ("該当なし", 0), ("東京都由利本荘市", 0), ("JP-999999", 0),
                            ("東京23区", 23), ("東京都２３区", 23), ("東京23区町田市", 0)]:
            with self.subTest(name):
                self.assertEqual(len(self.run_cli("resolve", name, code=3)["candidates"]), count)

    def test_prefixes_and_variants(self):
        for query, expected in [
            ("秋田県雄勝郡羽後町", "羽後町"), ("雄勝郡羽後町西馬音内", "羽後町"),
            ("福岡県京都郡みやこ町", "みやこ町"), ("岡山県都窪郡早島町", "早島町"),
            ("秋田県 由利本荘市尾崎１７番地", "由利本荘市"),
            ("茅ケ崎市", "茅ヶ崎市"), ("鎌ヶ谷市", "鎌ケ谷市"), ("JP-052108", "由利本荘市"),
            ("東京都港区", "港区"), ("東京23区港区", "港区"), ("横浜市中区", "横浜市"),
        ]:
            with self.subTest(query):
                self.assertEqual(self.run_cli("resolve", query)["municipality"]["name"], expected)
        self.assertEqual(self.run_cli("resolve", "東京都")["code"], "13")
        self.assertEqual(self.run_cli("resolve", "京都府")["code"], "26")
        self.assertTrue(self.run_cli("resolve", "東京都北区")["municipality"]["special_ward"])
        self.assertEqual(self.run_cli("resolve", "横浜市中区")["ward"]["code"], "141046")
        self.assertIn("052108", self.run_cli("resolve", "由利本荘市", structured=False))

    def test_county_names_with_city_or_prefecture_character(self):
        for prefecture, district, city, code in [
            ("北海道", "余市郡", "余市町", "014087"), ("北海道", "余市郡", "仁木町", "014079"),
            ("北海道", "余市郡", "赤井川村", "014095"), ("広島県", "山県郡", "北広島町", "343692"),
            ("広島県", "山県郡", "安芸太田町", "343684"), ("奈良県", "高市郡", "高取町", "294012"),
            ("奈良県", "高市郡", "明日香村", "294021")]:
            for prefix in ("", prefecture):
                self.assertEqual(self.run_cli("resolve", prefix + district + city)["code"], code)
        for name, code in [("郡山市", "072036"), ("大和郡山市", "292036"), ("小郡市", "402168"),
                           ("蒲郡市", "232149"), ("郡上市", "212199")]:
            self.assertEqual(self.run_cli("resolve", name)["code"], code)
        self.run_cli("resolve", "東京都余市郡仁木町", code=3)

    def test_foreign_resolve_returns_country_and_local_entrances(self):
        r = self.run_cli("resolve", "US-CA")
        self.assertEqual((r["country"], r["jurisdiction"]), ("US", "US-CA"))
        self.assertIn("日本以外は同梱の税率がありません", r["message"])
        self.assertIn("www.irs.gov/", r["sources"]["US"]["url"])
        self.assertIn("www.irs.gov/", self.run_cli("resolve", "US", structured=False))
        self.assertEqual(set(self.run_cli("resolve", "GB-ENG")["sources"]), {"GB", "GB-ENG"})
        for code in ("us-ca", "US-ca", "JP", "JP-XX", "US-ABCD"):
            self.run_cli("resolve", code, code=3)
        self.assertEqual(self.run_cli("resolve", "JP-05")["name"], "秋田県")
