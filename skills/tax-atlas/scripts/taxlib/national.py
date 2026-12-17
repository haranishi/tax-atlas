"""全国の市区町村の一覧表（国保・都市計画税・固定資産税・級地・窓口）を、地域の値にする。"""
import re
from collections import Counter
from decimal import Decimal

from .common import DATA, bundled
from .sources import evidence

PARTS = {"medical": "基礎（医療）分", "support": "後期高齢者支援金分", "care": "介護納付金分（40〜64歳）",
         "child": "子ども・子育て支援納付金分"}
# 市区町村の窓口で扱うもの。23区の法人住民税と固定資産税は都が扱う。
ALL = ["個人住民税", "法人市町村民税", "法人の設立・異動の届出", "固定資産税・都市計画税", "国民健康保険"]
SPECIAL_WARD = ["個人住民税", "国民健康保険"]
# 県の一覧の種類ごとに、載っている番号が受け持つもの。
DESKS = {"tokucho": ["個人住民税の特別徴収", "法人市町村民税", "法人の設立・異動の届出"],
         "resident": ["個人住民税", "法人市町村民税", "法人の設立・異動の届出"],
         "tax": ["個人住民税", "法人市町村民税", "固定資産税・都市計画税"]}
NATIONAL_TAX = ["法人税", "地方法人税", "防衛特別法人税", "所得税", "消費税"]
PREFECTURAL = ["都道府県税"]  # 資料に税目の記載がない事務所


def table(prefix, year):
    """指定年度以前で最も新しい表。無ければ一番古い表。表が無ければ None。"""
    years = sorted(int(p.stem[len(prefix):]) for p in (DATA / "jp/local").glob(prefix + "????.json")
                   if p.stem[len(prefix):].isdigit())
    if not years:
        return None
    chosen = max((n for n in years if n <= year), default=years[0])
    return bundled(f"jp/local/{prefix}{chosen}.json")


def optional(name):
    return bundled(name) if (DATA / name).is_file() else None


def entry(doc, source, value, unit, quote, applies=None, status=None):
    doc = dict(doc, applies=applies) if applies else doc
    item = {"source": source, "status": status} if status else {"source": source}
    return dict(evidence(doc, item), value=value, unit=unit, quote=quote)


def status_of(doc, code):
    """原本を確かめられなかった行は「未確認」にする（試算には使わない）。"""
    return "unverified" if code in doc.get("unverified", ()) else None


def remark(doc, code, result, notes=()):
    """補った点と、表の行に付けた注意書きを、確認点として渡す。"""
    found = [*notes, *doc.get("caveats", {}).get(code, [])]
    if found:
        result["caveats"] = found


def percent(rate):
    return format((Decimal(rate) * 100).normalize(), "f")


def city_planning(catalog):
    doc = table("city-planning-fy", catalog.local_year)
    if not doc or catalog.code not in doc["rows"]:
        return
    change = doc.get("changes", {}).get(catalog.code)
    if change:
        rate, source, year, quote = change
    else:
        rate, source, year, quote = doc["rows"][catalog.code], doc["source"], doc["applies"]["year"], None
    rate = Decimal(rate)
    if rate:
        area = "都市計画区域のうち条例で定める区域の土地・家屋"
        if catalog.city.get("special_ward"):
            area += "（23区は東京都が課税）"
    elif change:
        area = f"{year}年度の値"
    else:
        area = f"{year}年度の課税標準額がありません"
    result = entry(doc, source, {"rate": rate, "area": area}, "rate", quote or f"実定税率 {percent(rate)}％",
                   {"kind": "fiscal-year", "year": year}, status_of(doc, catalog.code))
    if year != catalog.local_year:
        result["notice"] = f"都市計画税は{year}年度の税率です（{catalog.local_year}年度の全国一覧は未収録）。"
    remark(doc, catalog.code, result)
    catalog.values["city_planning_tax"] = result


def fixed_asset(catalog):
    doc = table("fixed-asset-fy", catalog.local_year)
    if not doc or catalog.code not in doc["rows"]:
        return
    rate, source, year, raw = doc["rows"][catalog.code]
    result = entry(doc, source, Decimal(rate), "rate", raw, {"kind": "fiscal-year", "year": year},
                   status_of(doc, catalog.code))
    if year != catalog.local_year:
        result["notice"] = f"固定資産税率は{year}年度の一覧の値です。"
    remark(doc, catalog.code, result)
    catalog.values["property_tax_rate"] = result


def nhi_value(doc, row):
    """表の1行を、詳細ファイルと同じ形の国保の値にする。補った点は notes に返す。"""
    _, year, *parts, _ = row
    rules = doc["common"]["years"][str(year)]
    components, notes = [], []
    for name, data in zip(PARTS, parts):
        if data is None:
            continue
        extra = None
        if name == "child":
            income, asset, per_person, extra, per_household, cap = data
        else:
            income, asset, per_person, per_household, cap = data
        if cap is None:
            notes.append(f"{PARTS[name]}の限度額は資料になく、国の上限額で計算します。")
            cap = rules["caps"][name]
        if per_household is None:
            notes.append(f"{PARTS[name]}の平等割は資料で確認できず、0円で計算します。")
            per_household = 0
        part = {"id": name, "label": PARTS[name], "income_rate": Decimal(income), "per_person": per_person,
                "per_household": per_household, "cap": cap}
        if asset:
            part["asset_rate"] = Decimal(asset)
        if name == "care":
            part.update(age_min=40, age_max=64)
        if name == "child":
            if extra is None:
                notes.append("子ども・子育て支援分は、資料に18歳以上の加算の内訳がないため、資料の均等割の額で計算します"
                             "（合算の額なら同じ、別なら大人1人につき100円前後の差）。")
            part.update(per_adult_extra=extra or 0, under18_per_person_free=True)
        components.append(part)
    value = {"components": components, "income_deduction": doc["common"]["income_deduction"],
             "reduction": rules["reduction"],
             "preschool_per_person_reduction": Decimal(doc["common"]["preschool_per_person_reduction"])}
    return value, notes


def nhi(catalog):
    doc = table("nhi-fy", catalog.local_year)
    if not doc or catalog.code not in doc["rows"]:
        return
    row = doc["rows"][catalog.code]
    year = row[1]
    value, notes = nhi_value(doc, row)
    result = entry(doc, row[0], value, "yen / rate", row[-1], {"kind": "fiscal-year", "year": year},
                   status_of(doc, catalog.code))
    remark(doc, catalog.code, result, notes)
    result["legal"] = doc["sources"][doc["common"]["source"]]["url"]
    if year != catalog.local_year:
        missing = "子ども・子育て支援金分は含みません。" if year < 2026 else ""
        result["notice"] = (f"国民健康保険は{year}年度の料率です（{catalog.local_year}年度の料率は未収録）。"
                            f"{missing}市区町村で確認してください。")
    catalog.values["national_health_insurance"] = result


def grade(catalog):
    doc = optional("jp/grades.json")
    if not doc or catalog.code not in doc["rows"]:
        return
    value, source, raw = doc["rows"][catalog.code]
    catalog.values["region_grade"] = entry(doc, source, value[0], "級地", raw)


def narrow(found, ward):
    """区の指定があれば、その区を受け持つ事務所に絞る。区の受け持ちが分からない事務所がある税目は絞らない。
    絞ると一つも残らない税目は、絞らずにすべて出す。"""
    unknown = {tuple(office[4]) for office, partial in found if partial and not office[5]}
    result = []
    for office, partial in found:
        if not partial or tuple(office[4]) in unknown:
            result.append((office, partial))
            continue
        covered = office[5].split("、")
        if ward in covered or ward + "の一部" in covered:
            result.append((office, ward not in covered))
    kept = {tuple(office[4]) for office, _ in result}
    return result + [(office, partial) for office, partial in found if tuple(office[4]) not in kept]


def offices(catalog):
    """税務署・県税事務所・市区町村の担当課を、窓口の一覧にまとめる。"""
    code, city = catalog.code, catalog.city
    ward = catalog.region.get("ward", {}).get("name")
    rows, sources, first = [], {}, []

    def add(doc, prefix, sid, row):
        ref = prefix + sid
        sources[ref] = evidence(doc, {"source": sid})["source"]
        rows.append(dict(row, source=ref))
        first.append((doc, sid))

    place = catalog.region["prefecture"]["name"] + city["name"]
    special = city.get("special_ward")
    everything, duties = SPECIAL_WARD if special else ALL, []
    municipal = optional("jp/offices/municipal.json")
    if municipal:
        desk = municipal["rows"].get(code)
        site = municipal["websites"].get(code)
        if desk:
            name, phone, address, sid, kind = desk
            duties = [d for d in DESKS[kind] if not special or d.startswith("個人住民税")]
            add(municipal, "muni:", sid,
                {"for": duties, "name": f"{city['name']} {name}" if name else f"{city['name']}の税務担当課",
                 "phone": phone, "address": address})
        if site:
            url, sid = site
            add(municipal, "muni:", sid,
                {"for": [d for d in everything if d not in duties], "url": url,
                 "name": f"{place}の担当課（公式サイトで確認）"})
    for filename, prefix, default in (("pref-offices", "pref:", PREFECTURAL), ("tax-offices", "tax:", NATIONAL_TAX)):
        doc = optional(f"jp/offices/{filename}.json")
        if not doc:
            continue
        found = [(doc["offices"][number], partial) for number, partial in doc["rows"].get(code, [])]
        if ward:
            found = narrow(found, ward)
        # 同じ税目の事務所が2つ以上あれば、区域が分かれている。
        shared = Counter(tuple(office[4]) for office, _ in found)
        found = [(office, partial or shared[tuple(office[4])] > 1) for office, partial in found]
        for office, partial in found:
            name, address, phone, sid, taxes = office[:5]
            if partial:
                name += "（区域の一部を管轄。住所で確認）"
            add(doc, prefix, sid, {"for": taxes or default, "name": name, "address": address, "phone": phone})
    if rows:
        # 項目の代表の出典は、この市区町村の最初の窓口の出典にする。
        value = dict(evidence(first[0][0], {"source": first[0][1]}), value=rows, unit="list", quote="窓口の一覧")
        value["sources"] = sources
        catalog.values["offices"] = value


def apply(catalog):
    if not catalog.code:
        return
    city_planning(catalog)
    fixed_asset(catalog)
    if catalog.kind == "individual":
        nhi(catalog)
        grade(catalog)
    offices(catalog)
