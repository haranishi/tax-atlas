"""年度と出典を検査してから地域別に記録する。保存時も小数を JSON 数値のまま保つ。"""
import json
import os
import re
import tempfile
from datetime import date
from decimal import Decimal

from .common import (DATA, MAX_JSON, STATUSES, USABLE, AtlasError, bundled, fields, home, parse_json, read_json,
                     require, string, year)
from .shapes import check_value, has_number
from .sources import fact, check_source
from .regions import region_code, registry, resolve


def exact_json(value):
    if isinstance(value, dict):
        return "{" + ", ".join(exact_json(k) + ": " + exact_json(v) for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(map(exact_json, value)) + "]"
    if isinstance(value, Decimal):
        return str(value)
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def path_for(code):
    folder = home() / "records"
    path = folder / (code + ".json")
    require(not folder.is_symlink() and not path.is_symlink(), "記録先にはリンクを使えません。", 1)
    return path


def check_scope(code, key):
    require(code != "JP" or key.startswith(("component:", "note:")),
            "国（JP）に自治体の項目は記録できません。都道府県か市区町村を指定してください。")


def check_document(doc, code):
    fields(doc, "記録", ["schema", "jurisdiction", "applies", "sources", "values"], ["status", "source"])
    require(doc["schema"] == "tax-atlas/1" and doc["jurisdiction"] == code, "記録の形式または区域コードが不正です。")
    applies = doc["applies"]
    fields(applies, "適用年度", ["year", "kind"])
    year(applies["year"])
    require(applies["kind"] in ("fiscal-year", "income-year", "year"), "記録の年度の種別を確認してください。")
    require(isinstance(doc["sources"], dict) and isinstance(doc["values"], dict) and doc["values"],
            "記録の出典と値を確認してください。")
    if "status" in doc:
        require(string(doc["status"], "確度") in STATUSES, "記録の確度を確認してください。")
    if "source" in doc:
        require(string(doc["source"], "出典") in doc["sources"], "記録の出典が見つかりません。")
    for source in doc["sources"].values():
        check_source(source, "user")
    # 他の年度の制限税率を流用しない。対応する表があれば当該年度の上限も検査する。
    standard = {}
    if doc["values"].keys() & {"corporate_municipal", "city_planning_tax", "individual_surtax"}:
        name = f"jp/local/standard-fy{applies['year']}.json"
        if (DATA / name).is_file():
            standard = bundled(name)["values"]
    for key, item in doc["values"].items():
        string(key, "キー", 96)
        check_scope(code, key)
        fields(item, key, ["unit", "value"], ["status", "source", "quote"])
        value = item["value"]
        if key == "individual_surtax" and code.startswith("JP-"):
            region = resolve(code)
            city = region.get("municipality")
            designated = city.get("designated", False) if city else region["code"] in registry().designated_prefs
            check_value(key, value, standard, level="muni" if city else "pref", designated=designated)
        else:
            check_value(key, value, standard)
        entry = fact(doc, item, key)
        if entry["status"] == "confirmed" and (has_number(value) or key == "region_grade"):
            require(re.search(r"\d", entry["quote"]), "数値の公式確認には数字を含む引用が必要です。")


def load_record(code):
    path = path_for(code)
    if not path.exists():
        return None
    try:
        require(path.is_file() and path.stat().st_nlink == 1, "通常の記録ファイルを指定してください。")
        doc = read_json(path)
        check_document(doc, code)
        return doc
    except AtlasError as exc:
        raise AtlasError(f"{code} の記録を確認してください。{exc}", 1) from None
    except (OSError, UnicodeError):
        raise AtlasError(f"{code} の記録ファイルを読み取れません。", 1) from None


def save(path, doc):
    raw = exact_json(doc) + "\n"
    require(len(raw) <= MAX_JSON, "保存できる記録の大きさを超えています。")
    # parents=True の中間ディレクトリには mode が適用されない。
    path.parent.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.parent.mkdir(exist_ok=True, mode=0o700)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as tmp:
        try:
            tmp.write(raw)
            tmp.close()
            os.replace(tmp.name, path)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)


def record(args):
    code = region_code(args.region)
    check_scope(code, args.key)
    doc = load_record(code)
    if doc is None:
        doc = {"schema": "tax-atlas/1", "jurisdiction": code,
               "applies": {"kind": "fiscal-year", "year": args.year}, "sources": {}, "values": {}}
    require(doc["applies"]["year"] == args.year,
            "別年度の記録があります。年度を混在させず、既存の記録を保管してから実行してください。", 1)
    try:
        key = string(args.key, "キー", 96)
        source = {"title": args.title, "checked_at": date.today().isoformat()}
        if args.url is not None:
            source["url"] = args.url
            if args.title is None and args.status != "user":
                source["title"] = args.url
        check_source(source, args.status)
        source_key = key
        while source_key in doc["sources"] and doc["sources"][source_key] != source:
            source_key += "_"
        string(source_key, "出典の識別子", 128)
        doc["sources"][source_key] = source
        item = {"value": parse_json(args.value), "unit": args.unit, "source": source_key, "status": args.status}
        if args.quote is not None:
            item["quote"] = args.quote
        old = doc["values"].get(key)
        doc["values"][key] = item
        check_document(doc, code)
        if old and old.get("status", doc.get("status")) in USABLE and args.status not in USABLE:
            warning = f"{key} は確度が不足しているため、既存の記録を残しました。"
            return {"jurisdiction": code, "year": args.year, "key": key, "message": warning, "warnings": [warning]}
        save(path_for(code), doc)
    except AtlasError as exc:
        raise AtlasError(f"記録できません。{exc}", 1) from None
    return {"jurisdiction": code, "year": args.year, "key": key,
            "message": f"{code} の {args.year} 年度の {key} を記録しました。"}
