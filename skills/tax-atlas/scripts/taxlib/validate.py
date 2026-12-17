"""通信をせず、同梱データ、自治体間の対応、利用者の記録と経費ルールを検査する。"""
import re
from decimal import Decimal, DecimalException
from urllib.parse import urlsplit

from . import tables
from .common import (DATA, STATUSES, AtlasError, array, boolean, fields, home, integer,
                     iso_date, number, read_json, require, string, year)
from .expenses import check_rules, user_rules
from .national import nhi_value
from .records import load_record
from .regions import region_code
from .romaji import municipality_labels
from .shapes import check_surtax, check_value, corporate_row, municipality_value
from .sources import check_source, check_url, evidence, fact, host_prefectures, surtax_fact


def header(doc, jurisdiction, kind, period):
    require(isinstance(doc, dict) and doc["schema"] == "tax-atlas/1" and doc["jurisdiction"] == jurisdiction,
            "形式または区域コードが一致しません。")
    applies = doc["applies"]
    require(applies["kind"] == kind, "適用期間の種別が異なります。")
    if kind == "business-year-start":
        require(iso_date(applies["from"], "開始日") <= iso_date(applies["to"], "終了日"), "適用期間が逆です。")
    elif kind != "any":
        actual = year(applies["year"])
        require(period is None or actual == period, "対象年度がファイル名または参照年度と異なります。")
    require("status" not in doc or doc["status"] in STATUSES, "確度の指定が不正です。")
    require(isinstance(doc["sources"], dict) and doc["sources"], "出典がありません。")
    for source in doc["sources"].values():
        # 入口だけの URL も構文を調べる。公式ドメインかどうかは使用する値ごとに判定する。
        check_source(source, "secondary")
    if "source" in doc:
        evidence(doc, {})


def checked(name, check, *args, jurisdiction="JP", kind="any", period=None):
    try:
        doc = read_json(DATA / name)
        header(doc, jurisdiction, kind, period)
        check(doc, *args)
        return doc
    except AtlasError as exc:
        raise AtlasError(f"{name} の検査で問題が見つかりました。{exc}", 1) from None
    except (OSError, KeyError, ValueError, TypeError, AttributeError, IndexError, DecimalException):
        raise AtlasError(f"{name} のファイル、必須項目、値の形を確認してください。", 1) from None


def codes(doc):
    evidence(doc, {})
    prefs, cities, wards = set(), {}, set()
    for p in array(doc["prefectures"], "都道府県", 47, 47):
        string(p["name"], "都道府県名")
        prefs.add(p["code"])
    require(prefs == {f"{i:02}" for i in range(1, 48)}, "都道府県コードに不足または重複があります。")
    for city in array(doc["municipalities"], "市区町村", 1741, 1741):
        code = city["code"]
        require(re.fullmatch(r"[0-9]{6}", code) and code[:2] == city["pref"] and city["pref"] in prefs
                and code not in cities, "市区町村コードが不正または重複しています。")
        string(city["name"], "市区町村名")
        for key in ("designated", "special_ward"):
            boolean(city.get(key, False), key)
        municipality_labels(city)
        cities[code] = city
    require(sum(bool(c.get("special_ward")) for c in cities.values()) == 23, "東京23区の件数が合いません。")
    for ward in array(doc["wards"], "行政区", 1):
        code = ward["code"]
        require(re.fullmatch(r"[0-9]{6}", code) and code not in wards and code not in cities
                and cities[ward["city"]].get("designated") and code[:2] == ward["city"][:2], "行政区のコードが不正です。")
        string(ward["name"], "行政区名")
        wards.add(code)


def municipal(doc, cities, standard):
    evidence(doc, {})
    keys = {k for k, v in cities.items() if not v.get("special_ward")}
    fields(doc["rows"], "法人市町村民税の一覧", keys)
    corporate_row(municipality_value(doc["special_wards"]), standard)
    for code, row in doc["rows"].items():
        try:
            corporate_row(municipality_value(row), standard)
        except AtlasError as exc:
            raise AtlasError(f"市区町村コード {code} の行を確認してください。{exc}") from None


def prefectures(doc, prefs, standard):
    evidence(doc, {})
    fields(doc["prefectures"], "法人道府県民税の一覧", prefs)
    for code, row in doc["prefectures"].items():
        require(row["name"] == prefs[code], "都道府県名が団体コードと一致しません。")
        tables.prefecture(row, standard, code == "13")


def surtax(doc, prefs, cities, standard):
    period = doc["applies"]["year"]
    designated_prefs = {city["pref"] for city in cities.values() if city.get("designated")}
    for table, index, level in (("prefectures", prefs, "pref"), ("municipalities", cities, "muni")):
        for code, item in doc[table].items():
            require(code in index, "住民税の区域コードが不正です。")
            fields(item, "上乗せ", ["name", "value", "unit", "quote"], ["status", "source", "next", "ends"])
            string(item["name"], "上乗せの名称")
            designated = cities[code].get("designated") if level == "muni" else code in designated_prefs
            value = fact(doc, item)["value"]
            check_surtax(value, standard, level, designated)
            if "ends" in item:
                require(year(item["ends"]) >= period, "上乗せの最終年度が対象年度より前です。")
            if "next" in item:
                change = item["next"]
                fields(change, "改定後の上乗せ", ["year", "value", "quote"], ["source"])
                require(year(change["year"]) > period, "改定年度は対象年度の翌年度以降にしてください。")
                updated = surtax_fact(doc, item, change["year"])
                check_surtax(updated["value"], standard, level, designated)


def details(doc, cities, standards):
    require(doc["jurisdiction"][3:] in cities, "団体コードにない市区町村です。")
    standard = standards[doc["applies"]["year"]]
    require(doc["values"], "自治体の詳細が空です。")
    city = cities[doc["jurisdiction"][3:]]
    for key, item in doc["values"].items():
        check_value(key, item["value"], standard, designated=city.get("designated", False))
        fact(doc, item, key)


def by_city(doc, cities):
    require(isinstance(doc["rows"], dict) and doc["rows"] and set(doc["rows"]) <= set(cities),
            "市区町村コードが団体コード表にありません。")
    return doc["rows"].items()


def row_source(doc, sid):
    evidence(doc, {"source": sid})


def same_prefecture(doc, sid, code):
    """市区町村ごとの行の出典に、別の都道府県のページ（同じ名前の町など）が混じっていないかを見る。"""
    found = host_prefectures(urlsplit(doc["sources"][sid].get("url") or "").hostname or "")
    require(not found or code[:2] in found, f"{code} の出典は別の都道府県のページです。")


def remarks(doc):
    """行に付けた注意書きと「未確認」の印が、実在する行を指すかを見る。"""
    rows = set(doc["rows"])
    for code, notes in doc.get("caveats", {}).items():
        require(code in rows, f"{code} の注意書きに対応する行がありません。")
        for note in array(notes, f"{code} の注意書き", 1, 10):
            string(note, f"{code} の注意書き")
    require(set(doc.get("unverified", [])) <= rows, "「未確認」の印に対応する行がありません。")


def city_planning(doc, cities, standard):
    require(set(doc["rows"]) == set(cities), "全市区町村の行がそろっていません。")
    evidence(doc, {})
    limit = standard["city_planning_tax_limit"]["value"]
    for code, rate in by_city(doc, cities):
        number(rate, f"{code} の都市計画税率", high=limit)
    for code, (rate, source, period, raw) in doc.get("changes", {}).items():
        require(code in doc["rows"], f"{code} の上書きに対応する行がありません。")
        number(rate, f"{code} の都市計画税率", high=limit)
        require(period in (2024, 2025, 2026), f"{code} の上書きの年度が不正です。")
        evidence(doc, {"source": source, "status": "unverified" if code in doc.get("unverified", []) else "confirmed"})
        same_prefecture(doc, source, code)
        string(raw, "原本の行")
    remarks(doc)


def fixed_asset(doc, cities):
    for code, (rate, source, period, raw) in by_city(doc, cities):
        number(rate, f"{code} の固定資産税率", low=Decimal("0.014"), high=Decimal("0.021"))
        require(period in (2024, 2025, 2026), f"{code} の一覧の年度が不正です。")
        row_source(doc, source)
        same_prefecture(doc, source, code)
        string(raw, "原本の行")
    remarks(doc)


def health(doc, cities):
    common = doc["common"]
    row_source(doc, common["source"])
    for code, row in by_city(doc, cities):
        require(row[1] in (2025, 2026), f"{code} の料率の年度が不正です。")
        row_source(doc, row[0])
        same_prefecture(doc, row[0], code)
        require(row[4] is not None and (row[1] == 2025 or row[5] is not None), f"{code} の国保の区分が足りません。")
        string(row[-1], f"{code} の原本の行")
        value, _ = nhi_value(doc, row)
        try:
            check_value("national_health_insurance", value, None)
        except AtlasError as exc:
            raise AtlasError(f"市区町村コード {code} の国保を確認してください。{exc}") from None
    remarks(doc)


def grades(doc, cities):
    for code, (grade, source, raw) in by_city(doc, cities):
        require(re.fullmatch("[123]-[12]", grade), f"{code} の級地が不正です。")
        row_source(doc, source)


def office_list(doc, cities):
    offices = array(doc["offices"], "事務所", 1, 5000)
    for office in offices:
        string(office[0], "事務所名")
        row_source(doc, office[3])
    for code, refs in by_city(doc, cities):
        for index, partial in refs:
            require(type(index) is int and 0 <= index < len(offices), f"{code} の事務所の番号が不正です。")
            boolean(partial, "一部の管轄")


def municipal_offices(doc, cities):
    for code, (name, phone, _, source, kind) in by_city(doc, cities):
        require(kind in ("tokucho", "resident", "tax"), f"{code} の窓口の種類が不明です。")
        if name is not None:
            string(name, f"{code} の担当課")
        string(phone, f"{code} の電話")
        row_source(doc, source)
        same_prefecture(doc, source, code)
    require(set(doc["websites"]) <= set(cities), "公式サイトの市区町村コードが不正です。")
    for code, (url, source) in doc["websites"].items():
        check_url(url, False)
        row_source(doc, source)


def national_tables(cities, standards):
    """全国の一覧表を検査し、項目ごとの収録件数を返す。"""
    counts = {}
    standard = standards[max(standards)]
    for label, prefix, check, args in (("都市計画税", "city-planning-fy", city_planning, (standard,)),
                                       ("固定資産税率", "fixed-asset-fy", fixed_asset, ()),
                                       ("国保", "nhi-fy", health, ())):
        for path in sorted((DATA / "jp/local").glob(prefix + "????.json")):
            period = int(path.stem[len(prefix):])
            doc = checked(f"jp/local/{path.name}", check, cities, *args, kind="fiscal-year", period=period)
            counts[label] = len(doc["rows"])
    for label, name, check in (("級地", "jp/grades.json", grades),
                               ("税務署", "jp/offices/tax-offices.json", office_list),
                               ("県税事務所", "jp/offices/pref-offices.json", office_list),
                               ("市区町村の税担当課の電話", "jp/offices/municipal.json", municipal_offices)):
        if (DATA / name).is_file():
            doc = checked(name, check, cities)
            counts[label] = len(doc["rows"])
            if "websites" in doc:
                counts["市区町村の公式サイト"] = len(doc["websites"])
    return counts


def procedures(doc):
    ids = set()
    for item in array(doc["items"], "手続き", 1):
        evidence(doc, item)
        for key in ("id", "tax", "office", "deadline"):
            string(item[key], key)
        require(item["id"] not in ids and item["applies_to"] in ("both", "individual", "corporate"),
                "申告手続きの識別子または対象が不正です。")
        ids.add(item["id"])
        for name in array(item["documents"], "必要な書類", 1):
            string(name, "書類")


def expenses(doc):
    check_rules(doc["rules"])
    limits = doc["asset_thresholds"]
    evidence(doc, limits)
    minimum = 1
    for key in ("immediate_under", "pooled_under", "sme_special_under_before", "sme_special_under", "sme_special_annual"):
        minimum = integer(limits[key], key, low=minimum)
    require(iso_date(limits["sme_special_from"], "開始日") <= iso_date(limits["sme_special_until"], "終了日"),
            "少額特例の期間が逆です。")
    string(limits["sme_special_requires"], "少額特例の条件")


def user_files():
    folder = home() / "records"
    require(not folder.is_symlink() and (not folder.exists() or folder.is_dir()), "記録のフォルダを確認してください。", 1)
    count = 0
    try:
        for path in sorted(folder.glob("*.json")):
            require(region_code(path.stem) == path.stem, "記録のファイル名には区域コードが必要です。")
            load_record(path.stem)
            count += 1
        user_rules()
    except AtlasError as exc:
        raise AtlasError(f"利用者のデータを確認してください。{exc}", 1) from None
    return count


def years(folder, prefix):
    paths = list((DATA / folder).glob(prefix + "*.json"))
    require(paths, f"{prefix} の同梱データがありません。", 1)
    result = []
    for path in sorted(paths):
        suffix = path.stem[len(prefix):]
        require(re.fullmatch("[0-9]{4}", suffix), "ファイル名の年度を確認してください。", 1)
        result.append(int(suffix))
    return result


def validate():
    doc = checked("jp/codes.json", codes)
    prefs = {p["code"]: p["name"] for p in doc["prefectures"]}
    cities = {c["code"]: c for c in doc["municipalities"]}
    checked("intl/sources.json", lambda doc: None, jurisdiction="INTL")
    checked("jp/procedures.json", procedures)
    checked("jp/expense-rules.json", expenses)
    for prefix, kind, check, args in (("income", "income-year", tables.income, ()),
                                      ("insurance", "fiscal-year", tables.insurance, (prefs,)),
                                      ("corporate", "business-year-start", tables.corporate, ())):
        for period in years("jp/national", prefix + "-"):
            checked(f"jp/national/{prefix}-{period}.json", check, *args, kind=kind, period=period)
    standards = {}
    for period in years("jp/local", "standard-fy"):
        args = {"kind": "fiscal-year", "period": period}
        std = checked(f"jp/local/standard-fy{period}.json", tables.standard, **args)["values"]
        standards[period] = std
        checked(f"jp/local/prefectures-fy{period}.json", prefectures, prefs, std, **args)
        checked(f"jp/local/municipal-corporate-fy{period}.json", municipal, cities, std, **args)
        checked(f"jp/local/individual-surtax-fy{period}.json", surtax, prefs, cities, std, **args)
    for path in sorted((DATA / "jp/local/detail").glob("*.json")):
        checked(path.relative_to(DATA), details, cities, standards, jurisdiction="JP-" + path.stem, kind="fiscal-year")
    coverage = national_tables(cities, standards)
    count = user_files()
    listed = "、".join(f"{label}{number:,}" for label, number in coverage.items())
    message = (f"検査に合格しました。{len(prefs)}都道府県、{len(cities):,}市区町村、利用者の記録{count}ファイル。"
               + (f"収録した市区町村数: {listed}。" if listed else ""))
    return dict(message=message, prefectures=len(prefs), municipalities=len(cities), records=count, coverage=coverage)
