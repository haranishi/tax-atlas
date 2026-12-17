"""適用期間を先に選び、国・標準・全国の一覧・自治体・記録の順で重ねる。"""
from datetime import date

from . import national as nationwide
from .common import DATA, USABLE, AtlasError, bundled, iso_date, require
from .records import load_record
from .regions import resolve
from .shapes import municipality_value
from .sources import evidence, fact, surtax_fact


def record_layer(code, year, warnings):
    doc = load_record(code)
    if doc is None:
        return {}
    recorded = doc["applies"]["year"]
    if recorded != year:
        warnings.append(f"{code} の記録は {recorded} 年度のため、{year} 年度には使いません。")
        return {}
    return {key: dict(fact(doc, item, key), origin="record") for key, item in doc["values"].items()}


def overlay(values, key, entry, warnings):
    previous = values.get(key)
    code = entry["jurisdiction"]
    if entry["status"] not in USABLE:
        warnings.append(f"{code} の {key} は確度が不足しているため概算に使いません。")
        if previous and previous["status"] in USABLE:
            return
    elif previous and previous["value"] != entry["value"]:
        warnings.append(f"{code} の {key} は同梱値または上位の値と異なります。利用者の記録を優先します。")
    values[key] = entry


def regional_records(region, year, warnings):
    values = {}
    for code in dict.fromkeys([region.split("-")[0], region]):
        for key, entry in record_layer(code, year, warnings).items():
            if key.startswith(("component:", "note:")):
                overlay(values, key, entry, warnings)
    return values


def annual_years(prefix):
    return sorted(int(p.stem[len(prefix):]) for p in (DATA / "jp/local").glob(prefix + "????.json")
                  if p.stem[len(prefix):].isdigit())


def load_annual(prefix, year):
    doc = bundled(f"jp/local/{prefix}{year}.json")
    require(doc["applies"] == {"kind": "fiscal-year", "year": year},
            f"{year} 年度の地方税データを確認できません。", 4)
    return doc


def corporate_rates(start, allow, warnings):
    choices = []
    for path in (DATA / "jp/national").glob("corporate-*.json"):
        doc = bundled(path.relative_to(DATA))
        period = doc["applies"]
        begin = iso_date(period["from"], "適用開始日")
        end = iso_date(period["to"], "適用終了日")
        if begin <= start <= end:
            return doc
        choices.append((min(abs(start - begin), abs(start - end)), doc))
    require(allow and choices, f"事業年度の開始日 {start} に適用できる法人税データがありません。", 4)
    result = min(choices, key=lambda pair: pair[0])[1]
    period = result["applies"]
    warnings.append(f"国税は開始日が適用範囲外です。{period['from']}〜{period['to']} の値を使います。")
    return result


class Catalog:
    def __init__(self, region, kind, year, start=None, allow=False, need_city=False):
        self.region = resolve(region, municipality=need_city)
        self.year = year
        self.kind = kind
        self.pref = self.region["prefecture"]["code"]
        self.city = self.region.get("municipality", {})
        self.code = self.city.get("code")
        self.warnings = []
        self.checks = []
        self.used = {}
        self.values = {}
        self.local_year = self._choose_year(allow)
        if kind == "individual":
            self._national("income", year)
        else:
            national = corporate_rates(start or date(year, 4, 1), allow, self.warnings)
            self._add_values(national)
        # 法人の概算では保険料を使わない。地域の一覧では労使合計の率も示す。
        if kind == "individual" or start is None:
            self._national("insurance", year)
        self._add_values(load_annual("standard-fy", self.local_year))
        prop = self.values["property_tax"]
        self.values["property_tax_rate"] = dict(prop, value=prop["value"]["rate"], unit="rate", fallback="standard")
        if kind == "individual":
            self._surtax()
        else:
            self._corporate()
        nationwide.apply(self)
        self._details()
        self._records()
        self._fallbacks()

    def _choose_year(self, allow):
        years = annual_years("standard-fy")
        if self.kind == "individual":
            if self.year + 1 in years:
                return self.year + 1
            require(self.year in years, f"{self.year} 年分の地方税データがありません。", 4)
            self.warnings.append(f"住民税などは翌年度に課税されます。翌年度の値を収録していない項目は{self.year}年度の値を使います。")
        elif self.year not in years:
            require(allow and years, f"事業年度の終了日に対応する {self.year} 年度の地方税データがありません。", 4)
            nearest = min(years, key=lambda n: abs(n - self.year))
            self.warnings.append(f"地方税は終了日が適用範囲外です。{self.year} 年度に代えて {nearest} 年度の値を使います。")
            return nearest
        return self.year

    def _national(self, prefix, year):
        doc = bundled(f"jp/national/{prefix}-{year}.json")
        kind = "income-year" if prefix == "income" else "fiscal-year"
        require(doc["applies"] == {"kind": kind, "year": year}, f"{year} 年の {prefix} の値がありません。", 4)
        self._add_values(doc)

    def _add_values(self, doc):
        for key, item in doc["values"].items():
            if key == "dependent_income_limit" and doc["applies"]["kind"] == "fiscal-year":
                # 所得年に対応する住民税の扶養上限は国の resident_dependent_income_limit を使う。
                continue
            if key == "individual_surtax":
                key = "muni_individual_surtax"
            self.values[key] = fact(doc, item, key)

    def _surtax(self):
        doc = load_annual("individual-surtax-fy", self.local_year)
        for level, table, code in (("pref", "prefectures", self.pref), ("muni", "municipalities", self.code)):
            if code in doc[table]:
                self.values[level + "_individual_surtax"] = {
                    **surtax_fact(doc, doc[table][code], self.year + 1), "jurisdiction": "JP-" + code}

    def _corporate(self):
        doc = load_annual("prefectures-fy", self.local_year)
        pref = doc["prefectures"].get(self.pref)
        require(pref, "道府県の法人住民税・事業税の値がありません。", 4)
        self.values["corporate_prefecture"] = {
            **evidence(doc, {}), "value": pref, "unit": "yen / rate", "jurisdiction": "JP-" + self.pref}
        if self.code:
            doc = load_annual("municipal-corporate-fy", self.local_year)
            row = doc.get("special_wards") if self.city.get("special_ward") else doc["rows"].get(self.code)
            if row:
                self.values["corporate_municipal"] = {
                    **evidence(doc, {}), "value": municipality_value(row), "unit": "yen / rate",
                    "jurisdiction": "JP-" + self.code}

    def _details(self):
        key = f"jp/local/detail/{self.code}.json"
        if self.code and (DATA / key).is_file():
            doc = bundled(key)
            require(doc["jurisdiction"] == "JP-" + self.code, "市区町村の詳細のコードが一致しません。", 4)
            if doc["applies"]["year"] == self.local_year:
                self._add_values(doc)
            else:
                self.warnings.append(f"自治体の詳細は {doc['applies']['year']} 年度のため使いません。")

    def _records(self):
        for code in ["JP", "JP-" + self.pref] + (["JP-" + self.code] if self.code else []):
            # 年度外の同梱データを許可しても別年度の利用者記録には切り替えない。
            year = self.year if self.kind == "corporate" else self.local_year
            for key, entry in record_layer(code, year, self.warnings).items():
                if key == "individual_surtax":
                    key = ("pref_" if code == "JP-" + self.pref else "muni_") + key
                overlay(self.values, key, entry, self.warnings)

    def usable(self, key):
        return self.values.get(key, {}).get("status") in USABLE

    def _fallbacks(self):
        if self.kind == "individual":
            exemption = self.values["exemption_per_capita"]
            if exemption["jurisdiction"] == "JP":
                exemption["fallback"] = "standard"
                if self.usable("region_grade"):
                    grade = self["region_grade"]
                    rule = exemption["value"]
                    ratio = rule["grade_ratio"][grade]
                    exemption["value"] = dict(rule, per_person=int(rule["per_person"] * ratio),
                                              dependents_add=int(rule["dependents_add"] * ratio))
                    self.checks.append(f"{grade}級地の基準で判定しています。")
                else:
                    self.checks.append("均等割の非課税限度額は1級地の標準額で判定します。自治体に確認してください。")
            for level, label in (("pref", "都道府県"), ("muni", "市区町村")):
                key = level + "_individual_surtax"
                if not self.usable(key):
                    reason = "確度が不足しています" if key in self.values else "未収録です"
                    self.checks.append(f"{label}の上乗せ額・率は{reason}。標準税率で計算します。")
                    for standard in ("resident_income_rate", "resident_per_capita"):
                        self.values[standard]["fallback"] = "standard"
                else:
                    entry = self.values[key]
                    if "ends" in entry and entry["ends"] < self.year + 1:
                        self.checks.append(f"{entry['name']}は{entry['ends']}年度までの上乗せです。"
                                           f"{self.year + 1}年度の扱いは確認してください（同じ額で計算しています）。")

    def surface(self, entry):
        """値を実際に使う・一覧に出すときだけ、その値の年度の警告と確認点を足す。"""
        for target, messages in ((self.warnings, [entry.get("notice")]), (self.checks, entry.get("caveats", []))):
            target.extend(m for m in messages if m and m not in target)

    def __getitem__(self, key):
        entry = self.values.get(key)
        if not entry or entry["status"] not in USABLE:
            raise AtlasError(f"{key} の値がないか、確度が不足しているため計算できません。", 4, warnings=self.warnings)
        self.used[key] = entry
        self.surface(entry)
        return entry["value"]

    def result(self):
        return {"type": self.kind, "region": self.region, "year": self.year, "local_year": self.local_year,
                "warnings": self.warnings, "checks": self.checks, "used": self.used}
