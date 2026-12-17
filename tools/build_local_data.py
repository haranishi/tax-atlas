#!/usr/bin/env python3
"""Build the bundled local tax data from official files saved on disk (maintainers only).

Inputs
  --codes   総務省「全国地方公共団体コード」の xlsx
  --hojin   総務省「法人住民税・法人事業税の税率一覧表」の PDF を `pdftotext -raw` で文字にしたもの
  --year    年度（西暦）
  --url     税率一覧表の URL
  --checked 確認日（YYYY-MM-DD）
  --out     skills/tax-atlas/data/jp

The skill itself never runs this file and never downloads anything.
Rows that the PDF lays out irregularly are written out below (SPECIAL_*) and were
read from the PDF; re-read them every year.
"""
import argparse
import json
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal
from pathlib import Path

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
CODES_URL = "https://www.soumu.go.jp/denshijiti/code.html"
OKU = 100_000_000
MAN = 10_000

# 法人道府県民税 法人税割: rows that do not fit on one line of the PDF text.
SPECIAL_LEVY = {
    # 東京都の一覧は 23区（市町村分を含む）と、それ以外（道府県分）の2段で書かれている。
    "13": {
        "rate": "0.02",
        "reduced": {"rate": "0.01", "capital_max": OKU, "corporate_tax_max": 1000 * MAN, "logic": "and"},
        "special_ward": {
            "rate": "0.104",
            "reduced": {"rate": "0.07", "capital_max": OKU, "corporate_tax_max": 1000 * MAN, "logic": "and"},
        },
    },
    "19": {"rate": "0.018",
           "reduced": {"rate": "0.01", "capital_max": OKU, "logic": "and"},
           "note": "資本金1億円で従業者が300人を超える法人は軽減の対象外"},
    "22": {"rate": "0.01"},
    "26": {"rate": "0.018",
           "reduced": {"rate": "0.01", "capital_max": 3 * OKU, "corporate_tax_max": 1600 * MAN, "logic": "and"},
           "note": "中小企業団体の組織に関する法律第3条の法人も軽減の対象"},
    "43": {"rate": "0.018",
           "reduced": {"rate": "0.01", "capital_max": OKU, "corporate_tax_max": 1000 * MAN, "logic": "and"},
           "note": "農業協同組合などの合併法人には別の判定がある"},
}

# 法人道府県民税 均等割の超過課税: rows with tiers or a flat amount.
SPECIAL_PER_CAPITA = {
    "16": {"tiers": [{"over": 100 * OKU, "multiplier": "1.125"}, {"over": 50 * OKU, "multiplier": "1.1"},
                     {"over": 10 * OKU, "multiplier": "1.075"}, {"over": 0, "multiplier": "1.05"}]},
    "27": {"tiers": [{"over": OKU, "multiplier": "2"}, {"over": 1000 * MAN, "multiplier": "1.5"},
                     {"over": 0, "multiplier": "1"}]},
    "39": {"tiers": [{"over": 0, "multiplier": "1"}], "flat_add": 500},
}

# 法人事業税の超過課税（外形標準課税の対象でない普通法人の所得割）。standard_if を満たす法人は標準税率。
EXCESS_BUSINESS = {
    "04": (["0.0375", "0.05665", "0.0748"], OKU, 4000 * MAN),
    "13": (["0.0375", "0.05665", "0.0748"], OKU, 2500 * MAN),
    "14": (["0.0371", "0.05618", "0.0742"], 2 * OKU, 15000 * MAN),
    "22": (["0.0375", "0.05665", "0.0748"], OKU, 3000 * MAN),
    "23": (["0.03650", "0.05519", "0.07288"], OKU, 5000 * MAN),
    "26": (["0.0375", "0.05665", "0.0748"], 3 * OKU, 4000 * MAN),
    "27": (["0.0375", "0.05665", "0.0748"], OKU, 5000 * MAN),
    "28": (["0.0375", "0.05665", "0.0748"], OKU, 7000 * MAN),
}


def clean(text):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text or ""))


def number(text):
    """Keep JSON numbers exact: the decimal is written as given."""
    value = Decimal(text)
    return int(value) if value == value.to_integral_value() else float(value)


def read_sheet(path, sheet):
    with zipfile.ZipFile(path) as book:
        # カナの読み（rPh）は名前に含めないので、本文の要素だけを読む。
        shared = []
        for item in ET.fromstring(book.read("xl/sharedStrings.xml")).findall("m:si", NS):
            texts = item.findall("m:t", NS) + item.findall("m:r/m:t", NS)
            shared.append("".join(t.text or "" for t in texts))
        rows = []
        for row in ET.fromstring(book.read(sheet)).findall(".//m:row", NS):
            cells = {}
            for cell in row.findall("m:c", NS):
                value = cell.find("m:v", NS)
                if value is None:
                    continue
                column = re.match(r"[A-Z]+", cell.get("r")).group()
                cells[column] = shared[int(value.text)] if cell.get("t") == "s" else value.text
            rows.append(cells)
    return rows[1:]


def load_codes(path):
    prefectures, municipalities, wards = {}, [], []
    for row in read_sheet(path, "xl/worksheets/sheet1.xml"):
        code, pref, muni = clean(row.get("A")).zfill(6), clean(row.get("B")), clean(row.get("C"))
        if not pref:
            continue
        if not muni:
            prefectures[code[:2]] = pref
        elif not "016950" <= code <= "017009":  # 北方領土の6村は自治体として扱わない
            # 読み仮名は、旧来の地域型ドメイン（city.<読み>.<県>.jp）を確かめるのに使う。
            entry = {"code": code, "pref": code[:2], "name": muni, "kana": clean(row.get("E"))}
            if not entry["kana"]:
                sys.exit(f"municipality without a reading: {code} {muni}")
            if code[:2] == "13" and muni.endswith("区"):
                entry["special_ward"] = True
            municipalities.append(entry)
    cities = {m["code"]: m for m in municipalities}
    for row in read_sheet(path, "xl/worksheets/sheet2.xml"):
        code, name = clean(row.get("A")).zfill(6), clean(row.get("C"))
        if not name or code in cities:
            continue
        city = next((c for c in cities.values() if c["code"][:2] == code[:2] and name.startswith(c["name"])), None)
        if city is None:
            sys.exit(f"ward without a city: {code} {name}")
        city["designated"] = True
        wards.append({"code": code, "city": city["code"], "name": name[len(city["name"]):]})
    return prefectures, municipalities, wards


MUNI_ROW = re.compile(
    r"^(?P<name>.*?\D)\s+(?P<nums>(?:\d[\d,]*(?:\.\d+)?\s+){9})(?P<uneven>不\s*)?(?P<rate>\d+(?:\.\d+)?)(?:\s|$)"
)


def parse_municipal(lines, prefectures, municipalities):
    """The table lists municipalities in code order; match by name suffix, prefecture by prefecture."""
    order = sorted(prefectures)
    pending = {p: {m["name"]: m["code"] for m in municipalities if m["pref"] == p} for p in order}
    start = next(i for i, line in enumerate(lines) if "法人市町村民税" in line)
    rows, special_wards, cursor = {}, None, 0
    for line in lines[start:]:
        match = MUNI_ROW.match(unicodedata.normalize("NFKC", line))
        if not match:
            continue
        name = clean(match["name"]).replace("〃", "")
        yen = [int(Decimal(v.replace(",", "")) * 1000) for v in match["nums"].split()]
        value = [yen, float(Decimal(match["rate"]) / 100), bool(match["uneven"])]
        if name.endswith("特別区"):
            special_wards = value
            continue
        for offset in range(3):
            if cursor + offset < len(order):
                found = [n for n in pending[order[cursor + offset]] if name.endswith(n)]
                if found:
                    cursor += offset
                    rows[pending[order[cursor]].pop(max(found, key=len))] = value
                    break
        else:
            sys.exit(f"unmatched municipal row: {line}")
    missing = [n for p in order if p != "13" for n in pending[p]]
    missing += [n for n in pending["13"] if not n.endswith("区")]
    if missing or special_wards is None:
        sys.exit(f"municipal table incomplete: missing={missing[:10]} special_wards={special_wards}")
    return rows, special_wards


def section(lines, start_marker, end_marker):
    start = next(i for i, line in enumerate(lines) if start_marker in line)
    end = next(i for i, line in enumerate(lines[start + 1:], start + 1) if end_marker in line)
    return [unicodedata.normalize("NFKC", line).strip() for line in lines[start:end + 1]]


LEVY_ROW = re.compile(
    r"^(?P<pref>\S+?[都道府県]) (?P<rate>\d\.\d) 資本金(?:等の額)?(?P<cap>[\d,]+)(?P<unit>億|万)円以下"
    r"(?:で、かつ法人税額年(?P<and>[\d,]+)万円以下の法人|の法人又は法人税額年(?P<or>[\d,]+)万円以下の法人)"
    r" (?P<reduced>\d\.\d)"
)
PER_CAPITA_ROW = re.compile(r"^(?P<pref>\S+?[道府県]) 全ての区分 ×(?P<multiplier>\d\.\d+) ")


def with_numbers(entry):
    """Turn the rates written as strings in the tables above into JSON numbers."""
    out = dict(entry)
    out["rate"] = number(out["rate"])
    for key in ("reduced", "special_ward"):
        if key in out:
            out[key] = with_numbers(out[key])
    return out


def parse_prefectures(lines, prefectures):
    codes = {name: code for code, name in prefectures.items()}
    levy = {}
    for line in section(lines, "法人道府県民税の法人税割", "法人道府県民税の均等割"):
        match = LEVY_ROW.match(line)
        if match and match["pref"] in codes:
            cap = int(match["cap"].replace(",", "")) * (OKU if match["unit"] == "億" else MAN)
            tax = match["and"] or match["or"]
            levy[codes[match["pref"]]] = {
                "rate": float(Decimal(match["rate"]) / 100),
                "reduced": {"rate": float(Decimal(match["reduced"]) / 100), "capital_max": cap,
                            "corporate_tax_max": int(tax.replace(",", "")) * MAN,
                            "logic": "and" if match["and"] else "or"},
            }
    per_capita = {}
    for line in section(lines, "法人道府県民税の均等割", "法人事業税"):
        match = PER_CAPITA_ROW.match(line)
        if match and match["pref"] in codes:
            per_capita[codes[match["pref"]]] = {"tiers": [{"over": 0, "multiplier": match["multiplier"]}]}
    per_capita.update(SPECIAL_PER_CAPITA)
    levy.update({code: with_numbers(entry) for code, entry in SPECIAL_LEVY.items()})
    if sorted(levy) != sorted(prefectures):
        sys.exit(f"corporate tax levy: missing {sorted(set(prefectures) - set(levy))}")
    # 一覧の注記どおりなら、均等割の超過課税は35府県。
    if len(per_capita) != 35:
        sys.exit(f"per capita surtax: expected 35 prefectures, got {len(per_capita)}")

    result = {}
    for code in sorted(prefectures):
        tiers = per_capita.get(code, {"tiers": [{"over": 0, "multiplier": "1"}]})
        business = EXCESS_BUSINESS.get(code)
        result[code] = {
            "name": prefectures[code],
            "corporate_tax_levy": levy[code],
            "corporate_per_capita": {
                "tiers": [{"over": t["over"], "multiplier": number(t["multiplier"])} for t in tiers["tiers"]],
                "flat_add": tiers.get("flat_add", 0),
            },
            "business_tax": {"type": "standard"} if business is None else {
                "type": "excess", "rates": [number(r) for r in business[0]],
                "standard_if": {"capital_max": business[1], "income_max": business[2]},
            },
        }
    return result


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # 一覧は1行に1件にして、差分を読めるようにする。
    text = re.sub(r'(?<=[\]}]),(?="\d{2,6}":)', ",\n", text)
    text = re.sub(r'(?<=\}),(?=\{"code":)', ",\n", text)
    path.write_text(text + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("codes", "hojin", "url", "checked", "out"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--year", type=int, required=True)
    args = parser.parse_args()
    out = Path(args.out)

    prefectures, municipalities, wards = load_codes(args.codes)
    lines = Path(args.hojin).read_text(encoding="utf-8").splitlines()
    rows, special_wards = parse_municipal(lines, prefectures, municipalities)
    pref_rows = parse_prefectures(lines, prefectures)

    header = {"schema": "tax-atlas/1", "jurisdiction": "JP"}
    table_source = {"url": args.url, "title": f"総務省 {args.year}年度 法人住民税・法人事業税の税率一覧表",
                    "checked_at": args.checked}
    write(out / "codes.json", {
        **header, "applies": {"kind": "any"},
        "sources": {"codes": {"url": CODES_URL, "title": "総務省 全国地方公共団体コード", "checked_at": args.checked}},
        "status": "confirmed", "source": "codes",
        "prefectures": [{"code": c, "name": n} for c, n in sorted(prefectures.items())],
        "municipalities": municipalities, "wards": wards,
    })
    table = {**header, "applies": {"kind": "fiscal-year", "year": args.year},
             "sources": {"soumu": table_source}, "status": "confirmed", "source": "soumu"}
    write(out / "local" / f"municipal-corporate-fy{args.year}.json",
          {**table, "columns": ["per_capita_yen", "corporate_tax_rate", "uneven"],
           "rows": rows, "special_wards": special_wards})
    write(out / "local" / f"prefectures-fy{args.year}.json", {**table, "prefectures": pref_rows})
    print(f"prefectures={len(prefectures)} municipalities={len(municipalities)} wards={len(wards)} rows={len(rows)}")


if __name__ == "__main__":
    main()
