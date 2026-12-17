"""団体コードと地名の先頭一致。指定都市の行政区は税率を持つ親市も返す。"""
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache

from .common import AtlasError, bundled, require, string


def normalize(name):
    return "".join(unicodedata.normalize("NFKC", name).split()).replace("ヶ", "ケ")


class Registry:
    def __init__(self, data):
        self.codes = {}
        self.names = defaultdict(list)
        self.prefs = {}
        self.designated_prefs = set()
        self.lengths = set()
        for pref in data["prefectures"]:
            self.prefs[pref["code"]] = pref
            self.add(pref, None, None, [pref["name"]])
        for city in data["municipalities"]:
            if city.get("designated"):
                self.designated_prefs.add(city["pref"])
            self.add(self.prefs[city["pref"]], city, None, [city["name"]])
        for ward in data["wards"]:
            city = self.codes[ward["city"]]["municipality"]
            self.add(self.prefs[city["pref"]], city, ward, [ward["name"], city["name"] + ward["name"]])

    def add(self, pref, city, ward, aliases):
        code = (city or pref)["code"]
        name = pref["name"]
        entry = dict(country="JP", prefecture=pref, jurisdiction="JP-" + code, code=code)
        if city:
            entry["municipality"] = city
            name += city["name"]
        if ward:
            entry["ward"] = ward
            name += ward["name"]
        entry["name"] = name
        self.codes[(ward or city or pref)["code"]] = entry
        for alias in aliases:
            key = normalize(alias)
            self.names[key].append(entry)
            self.lengths.add(len(key))

    def prefix(self, query, pref, district=False):
        for size in sorted(self.lengths, reverse=True):
            if size > len(query):
                continue
            hits = [x for x in self.names.get(query[:size], ())
                    if (not pref or pref == x["prefecture"]) and "municipality" in x]
            if district:
                hits = [x for x in hits if x["municipality"]["name"].endswith(("町", "村"))]
            if hits:
                return hits
        return []


@lru_cache(maxsize=1)
def registry():
    return Registry(bundled("jp/codes.json"))


def candidates(name):
    query = normalize(string(name, "地域", 512))
    index = registry()
    code = query[3:] if query.startswith("JP-") else query
    if code in index.codes:
        return [index.codes[code]]
    if query.startswith(("東京23区", "東京都23区")):
        rest = query.partition("23区")[2]
        entries = index.prefix(rest, None) if rest else index.codes.values()
        return [x for x in entries if x.get("municipality", {}).get("special_ward")]
    pref = next((p for p in index.prefs.values() if query.startswith(p["name"])), None)
    if pref:
        query = query[len(pref["name"]):]
        if not query:
            return [index.codes[pref["code"]]]
    hits = index.prefix(query, pref)
    if hits:
        return hits
    # 郡山市・小郡市などを優先する。郡名そのものは団体コード表に無い。
    district, sep, rest = query.partition("郡")
    # 郡名に「県」「市」を含む場合は、誤った都道府県名を読み飛ばさないよう所在地も限定する。
    district_pref = {"余市": "01", "山県": "34", "高市": "29"}.get(district)
    if district_pref and sep:
        if pref and pref["code"] != district_pref:
            return []
        return index.prefix(rest, index.prefs[district_pref], district=True)
    if sep and district and not re.search("[県市区]", district):
        return index.prefix(rest, pref, district=True)
    return []


def foreign_code(value):
    return (isinstance(value, str) and value.split("-")[0] != "JP"
            and bool(re.fullmatch(r"[A-Z]{2}(?:-[A-Z0-9]{1,3})?", value)))


def resolve(name, municipality=False):
    if foreign_code(name) and not municipality:
        country = name.split("-")[0]
        links = bundled("intl/sources.json")["sources"]
        return {"country": country, "code": name, "jurisdiction": name, "name": name,
                "message": "日本以外は同梱の税率がありません。",
                "sources": {key: links[key] for key in (country, name) if key in links}}
    hits = candidates(name)
    if len(hits) != 1:
        message = "候補を一つに絞ってください。" if hits else "該当する地域がありません。"
        raise AtlasError(message, 3, candidates=hits)
    if municipality and "municipality" not in hits[0]:
        raise AtlasError("市区町村まで指定してください。", 3, candidates=hits)
    return hits[0]


def region_code(value):
    string(value, "区域コード", 32)
    if value == "JP":
        return value
    if foreign_code(value):
        return value
    require(not value.startswith("JP-") or re.fullmatch(r"JP-(?:[0-9]{2}|[0-9]{6})", value),
            "日本の区域コードを確認してください。")
    return resolve(value)["jurisdiction"]
