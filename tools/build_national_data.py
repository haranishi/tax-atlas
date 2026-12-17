#!/usr/bin/env python3
"""全国の市区町村の一覧表を、保存した公式ファイルと収集結果から作る（保守する人だけが使う）。

入力
  --collect       収集結果のフォルダ（中の */out/ を読む。形は collect の指示書のとおり）
  --cityplanning  総務省「市町村交付金及び都市計画税に関する調」市町村別内訳の xlsx
  --cityplanning-url  その xlsx の URL
  --cityplanning-year その xlsx の年度（西暦）
  --checked       確認日（YYYY-MM-DD）
  --out           skills/tax-atlas/data/jp

値の範囲・公式ドメイン・市区町村コードを検査し、通らない行は理由を出して除く。
スキル本体はこのプログラムを使わず、通信もしない。
"""
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills/tax-atlas/scripts"))
from taxlib import sources as official_sites  # noqa: E402
from taxlib.common import AtlasError  # noqa: E402
from taxlib.sources import check_url  # noqa: E402

NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
COMPONENTS = ("medical", "support", "care", "child")
# 所得割の範囲（％）、均等割の範囲（円）、賦課限度額の上限（円）。離島や一部の町村は率が低い。
INCOME = {"medical": (1, 15), "support": (0.2, 6), "care": (0.2, 6), "child": (0.01, 1.5)}
PER_PERSON = {"medical": (3000, 80000), "support": (1000, 30000), "care": (1000, 35000), "child": (100, 6000)}
CAPS = {"medical": 670000, "support": 260000, "care": 170000, "child": 30000}
# 市町村は法定より低い限度額を決められる。これより低い値は、万円の単位のまま取り込むなどの誤りとみて除く。
CAP_MIN = {"medical": 500000, "support": 150000, "care": 100000, "child": 10000}

# 全国共通の限度額・軽減の基準。地方税法施行令の令和7年度と令和8年度の条文で確かめた（2026-12-17）。
LAW_URL = "https://laws.e-gov.go.jp/law/325CO0000000245"


def rules(caps, half, fifth):
    levels = [{"rate": 0.7, "per_member": 0}, {"rate": 0.5, "per_member": half}, {"rate": 0.2, "per_member": fifth}]
    return {"caps": caps, "reduction": {"base": 430000, "per_extra_earner": 100000, "levels": levels}}


COMMON = {"income_deduction": 430000, "preschool_per_person_reduction": 0.5,
          "years": {"2025": rules({"medical": 660000, "support": 260000, "care": 170000}, 305000, 560000),
                    "2026": rules(CAPS, 310000, 570000)}}


# 収集結果を原本と照らして直した値。原本を開いて確かめた行だけを書く。
CORRECTIONS = {
    # 亘理町の子ども分の均等割。原本の表の画像は1,060円。
    "043613": {"child": {"per_person": 1060}},
    # 中泊町は条例の附則22で、令和8年度の医療・支援金・介護の均等割を半額、平等割を0円にしている（青森県の一覧とも一致）。
    "023876": {"medical": {"per_person": 9900, "per_household": 0},
               "support": {"per_person": 4800, "per_household": 0},
               "care": {"per_person": 6000, "per_household": 0}},
    # 奈良県は県内で共通の料率。町や市のページに残る以前の限度額ではなく、出典（奈良市）の限度額にする。
    "292061": {"medical": {"cap": 660000}, "support": {"cap": 260000}},
    "294411": {"medical": {"cap": 660000}, "support": {"cap": 260000}},
}
# 直した値の根拠として、原本の行の代わりに持つ引用。
QUOTES = {
    "023876": "附則22 令和8年度の国民健康保険税の課税における…第5条中「19,800円」とあるのは「9,900円」と、"
              "第5条の2第1号中「21,000円」とあるのは「0円」と…",
}

EXCERPT_NOTE = "原本を直接取得できず、検索サービスが読み取った本文の抜粋から収録しました。公式ページで確かめてください。"
# robots.txt が自動の取得を断っているページ（2026-12-17 に確認）。ここを出典にする国保の行は収録しない。
ROBOTS_BLOCKED = frozenset({
    "http://www.town.murata.miyagi.jp/kurashi/chouzei/kokuho/santei/index.html",
    "https://www.city.saito.lg.jp/uploads/docs/shiseigyosei2/1793852372_202608koho_saito.pdf",
    "https://www.town.hidaka.hokkaido.jp/assets/images/content/content_20260722_163129.jpg",
    "https://www.vill.kariwa.niigata.jp/reiki_int/reiki_honbun/e478RG00000154.html",
    "https://www.vill.yahiko.niigata.jp/assets/images/content/content_20260522_122225.pdf",
})
NHI_NOTES = {
    "023876": "令和8年度は条例の特例で、均等割が半額、平等割が0円です。次の年度は変わる可能性があります。",
    "292061": "市のページには以前の限度額が載っているため、県内で共通の限度額を使っています。",
    "294411": "町のページには以前の限度額が載っているため、県内で共通の限度額を使っています。",
    "324418": "資料に年度の記載がないため、令和7年度の値として扱っています。",
    "325287": "医療分・支援金分・介護分は、令和8年度は据え置くという町の案内にもとづき、令和7年度のページの値です（医療分の限度額を除く）。",
}
# 県内で共通の料率を別の市の資料から収録した市町村のうち、自分の市町村のページにも同じ値があると確かめたもの。
OWN_PAGE = frozenset("""271403 272035 272043 272051 272132 272159 272183 272205 272213 272221 272248 272256
    272264 272299 272302 272311 273015 292028 292036 292044 292052 292079 292087 292109 292117 292125 293423
    293431 293440 293628 293636 294250 294268 294276 294420 294438 294497""".split())

# 町村の都市計画税の課税標準額がこれ（千円。1兆円）を超えたら、表の行がずれていると見て止める。
TOWN_BASE_LIMIT = Decimal(1_000_000_000)
SOUMU_R7_URL = "https://www.soumu.go.jp/main_content/001077199.xlsx"
CITY_PLANNING_NOTES = {
    "352039": "山口県の一覧の最高税率は0.25％で、総務省の表の値（0.228％）と違います。区域で税率が違う可能性があるため、市の公式ページで確かめてください。",
}


def fraction(text):
    """"8.60" のような百分率の文字列を小数にする。"""
    return float(Decimal(str(text).replace("%", "").replace("％", "").strip()) / 100)


def excerpt(value, limit=110):
    """根拠として持つ原本の抜き書き。引用の範囲にとどめ、省いたら「…」を付ける。"""
    value = " ".join(str(value or "").split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


# 数字と、税の見出し語。都道府県・市区町村のページからは、これに当たる部分だけを抜き出す。
FACTS = (r"[1１一]?(?:人|世帯)(?:あたり|当たり|につき)"
         r"|(?:令和|平成)\s*[0-9０-９元]+\s*年度?"
         r"|[0-9０-９][0-9０-９,，.．]*\s*(?:万円|円|％|%|歳|年度|年|人)?"
         r"|所得割(?:額|率)?|均等割(?:額|率)?|平等割(?:額|率)?|資産割額?|(?:賦課|課税)?限度額|税率|税額|合計|年額|年間"
         r"|医療(?:保険|給付費)?分|後期(?:高齢者)?(?:支援)?(?:金)?(?:等)?分|支援金?分|介護(?:納付金|保険)?分"
         r"|子ども・子育て支援(?:納付)?金?分|子育て支援(?:納付)?金?分|子ども分|医療|後期|介護|子ども|基礎控除額?|基礎課税額"
         r"|固定資産税|都市計画税|標準税率|超過課税|超過税率|超過税額|個人|法人等?|県民税|府民税|道民税|都民税"
         r"|市町村民税|市民税|町民税|村民税|資本金等の額|相当額|加入者|未就学児|区分|加算|上乗せ|以上|以下|未満|から|まで|〜|～")


def facts_only(value, name=""):
    """ページの説明文は持たない。数字と税の見出し語（と団体名）だけを、原本の順に抜き出す。"""
    own = [r"\s*".join(map(re.escape, name))] if name else []
    found = [m.group(0).strip() for m in re.finditer("|".join(own + [FACTS]), str(value or ""))]
    return excerpt(" ".join(found)) if re.search(r"[0-9０-９]", " ".join(found)) else ""


def statute(source):
    """例規集の条例の本文。法令は著作権の対象外（著作権法13条）なので、条文のまま抜き書きする。"""
    return bool(re.search(r"reiki_honbun|/reiki/|d1w_reiki|g-reiki\.net", source["url"]))


def yen(value, name, low=0, high=10_000_000):
    if value is None:
        return None
    amount = Decimal(str(value).replace(",", ""))
    number = int(amount)
    if amount != number or not low <= number <= high:
        raise ValueError(f"{name}={amount} が範囲外")
    return number


def codes():
    doc = json.loads((ROOT / "skills/tax-atlas/data/jp/codes.json").read_text(encoding="utf-8"))
    return {c["code"]: c for c in doc["municipalities"]}


class Sources:
    """収集ファイルごとの出典を、都道府県の番号を付けた通し番号にまとめる。"""

    def __init__(self, checked):
        self.checked = checked
        self.items = {}
        self.index = {}

    def add(self, prefix, source, official=True):
        url = source["url"]
        check_url(url, official)
        key = (url, source["title"])
        if key not in self.index:
            sid = f"{prefix}{len(self.items) + 1}"
            self.index[key] = sid
            self.items[sid] = {"url": url, "title": source["title"], "checked_at": self.checked}
        return self.index[key]


def collected(folder, pattern):
    for path in sorted(folder.glob(f"*/out/{pattern}")):
        try:
            yield path, json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"読めない: {path}: {exc}", file=sys.stderr)


def read_cells(path):
    with zipfile.ZipFile(path) as book:
        shared = []
        for item in ET.fromstring(book.read("xl/sharedStrings.xml")).findall("m:si", NS):
            texts = item.findall("m:t", NS) + item.findall("m:r/m:t", NS)
            shared.append("".join(t.text or "" for t in texts))
        sheet = ET.fromstring(book.read("xl/worksheets/sheet1.xml"))
    for row in sheet.findall(".//m:row", NS):
        cells = {}
        for cell in row.findall("m:c", NS):
            value = cell.find("m:v", NS)
            if value is None:
                continue
            column = re.match(r"[A-Z]+", cell.get("r")).group()
            cells[column] = shared[int(value.text)] if cell.get("t") == "s" else value.text
        yield cells


def city_planning(path, cities):
    """合計の行の実定税率。特別区の行（131008）は23区に当てる。

    令和6年度の表は税率が％の1000倍（300＝0.3％）、令和7年度の表は％で入っている。
    令和7年度の表は、途中で4市町村分が抜けて行がずれているため使わない。同じずれは町村の
    課税標準額が大都市の規模になることで見つかるので、超えたら止める。
    """
    found = {}
    for row in read_cells(path):
        if row.get("F") != "合計":
            continue
        code = str(row.get("A", "")).split(".")[0].zfill(6)
        if code != "131008" and code not in cities:
            raise ValueError(f"団体コード表にない行: {code}")
        rate, base = Decimal(row.get("U") or "0"), Decimal(row.get("T") or "0")
        if bool(rate) != bool(base):
            raise ValueError(f"税率と課税標準額の一方だけが0の行: {code}")
        if code != "131008" and cities[code]["name"].endswith(("町", "村")) and base > TOWN_BASE_LIMIT:
            raise ValueError(f"町村の課税標準額が1兆円を超えています（行のずれの疑い）: {code} {cities[code]['name']}")
        found[code] = rate
    if "131008" not in found:
        raise ValueError("特別区の行がない")
    scale = 1000 if any(rate > 1 for rate in found.values()) else 1
    if scale == 1000 and any(0 < rate < 1 for rate in found.values()):
        raise ValueError("税率の単位が混ざっています")
    # Excel の内部値（0.22500000000000001 など）を丸める。
    found = {code: float(((rate / scale).quantize(Decimal("0.0001")) / 100).normalize())
             for code, rate in found.items()}
    special = found.pop("131008")
    rates = found
    for code, city in cities.items():
        if city.get("special_ward"):
            rates[code] = special
    missing = sorted(set(cities) - set(rates))
    if missing:
        raise ValueError(f"都市計画税の行がない市区町村: {missing[:10]}")
    bad = {c: r for c, r in rates.items() if not 0 <= r <= 0.003}
    if bad:
        raise ValueError(f"制限税率を超える率: {bad}")
    return rates


def component(name, data, year):
    low, high = INCOME[name]
    income = fraction(data["income"])
    if not low / 100 <= income <= high / 100:
        raise ValueError(f"{name}の所得割 {income} が範囲外")
    asset = fraction(data["asset"]) if data.get("asset") not in (None, "", "0", "0.00") else 0
    if not 0 <= asset <= 1:
        raise ValueError(f"{name}の資産割 {asset} が範囲外")
    per_person = yen(data["per_person"], f"{name}の均等割", *PER_PERSON[name])
    per_household = yen(data.get("per_household"), f"{name}の平等割", 0, 60000)
    limit = COMMON["years"].get(str(year), {}).get("caps", {}).get(name, CAPS[name])
    cap = yen(data.get("cap"), f"{name}の限度額", CAP_MIN[name], limit)
    if per_person is None:
        raise ValueError(f"{name}の均等割がない")
    if name == "child":
        extra = yen(data.get("per_adult_extra"), "18歳以上均等割", 0, 3000)
        return [income, asset, per_person, extra, per_household, cap]
    return [income, asset, per_person, per_household, cap]


def excerpt_only(source):
    """原本ではなく、本文の抜粋だけを保存した出典か。"""
    return str(source.get("file", "")).lower().endswith((".txt", ".md"))


def listed(folder, code):
    """固定資産税の収集で使った都道府県の一覧の、出典と原本の行。"""
    for _, doc in collected(folder, "fixed/*.json"):
        for row in doc.get("rows", []):
            if str(row.get("code")) == code:
                return doc["sources"][row["source"]], row.get("raw")
    raise ValueError(f"固定資産税の一覧に行がない: {code}")


def city_planning_changes(folder, cities, sources):
    """全国の表より後の改定と、表の誤記を、都道府県の一覧などの値で上書きする。"""
    r7 = {"url": SOUMU_R7_URL, "title": "総務省 令和7年度 市町村交付金及び都市計画税に関する調（市町村別内訳）"}
    changes, notes, unverified = {}, {}, []
    for code, rate, note in (
            ("093017", 0.0012, None),
            ("234257", 0.003, EXCERPT_NOTE),
            ("262030", 0.001, "総務省の令和6年度の表の値（0.001％）は誤記とみられるため、京都府の一覧の値を使っています。"),
    ):
        source, raw = listed(folder, code)
        changes[code] = [rate, sources.add("c", source), list_year(source["title"], 2025),
                         facts_only(raw, cities[code]["name"])]
        if note:
            notes[code] = [note]
        if excerpt_only(source):
            unverified.append(code)
    # 白鷹町は令和7年度の表で課税がなくなった。この行は表のずれより前にある。
    changes["064025"] = [0.0, sources.add("c", r7), 2025, "白鷹町 合計 課税標準額0 実定税率0"]
    notes["064025"] = ["令和6年度は0.3％でした。町の公式ページで確かめてください。"]
    for code, note in CITY_PLANNING_NOTES.items():
        notes.setdefault(code, []).append(note)
    return changes, notes, unverified


def check_prefecture(url, code):
    """同じ名前の町など、別の都道府県のページから拾った行は取り込まない。"""
    found = official_sites.host_prefectures(urlsplit(url).hostname or "")
    if found and code[:2] not in found:
        raise ValueError(f"出典が別の都道府県のページ: {url}")


def nhi_notes(code, row, refs, source, cities):
    """利用者に伝える注意。限度額や料率を別の資料から取った行は、その資料を示す。"""
    notes = [NHI_NOTES[code]] if code in NHI_NOTES else []
    if excerpt_only(source):
        notes.append(EXCERPT_NOTE)
    if "暫定" in source["title"]:
        notes.append("出典は暫定版の資料です。確定した料率は市区町村で確認してください。")
    remarks = row.get("notes") or []
    for remark in [remarks] if isinstance(remarks, str) else remarks:
        match = re.search(r"限度額は市町村資料 ([\w.-]+) ", remark)
        if match and refs[match[1]]["url"] != source["url"]:
            ref = refs[match[1]]
            check_url(ref["url"], True)
            notes.append(f"限度額は{ref.get('publisher', '市区町村')}の資料の値です: {ref['url']}")
        elif "運営方針改定案" in remark:
            notes.append("限度額は、県の国保運営方針の案にある「全市町村が法定上限を採用」という記述によります。")
    publisher, name = source.get("publisher", ""), cities[code]["name"]
    if publisher.endswith(("市", "町", "村", "区")) and name not in publisher:
        note = f"出典は{publisher}の資料です（都道府県内で共通の料率、または県内の一覧）。"
        if code in OWN_PAGE:
            note += f"{name}のページにも同じ値があります: {refs[code]['url']}"
        notes.append(note)
    return notes


def nhi(folder, cities, sources):
    rows, problems, notes, unverified = {}, [], {}, set()
    for path, doc in collected(folder, "nhi/*.json"):
        refs = {key: value for key, value in doc.get("sources", {}).items()}
        for row in doc.get("rows", []):
            code = str(row.get("code", ""))
            try:
                if code not in cities:
                    raise ValueError("団体コード表にない")
                year = int(row.get("fiscal_year") or doc.get("fiscal_year"))
                if year not in (2025, 2026):
                    raise ValueError(f"年度 {year}")
                # 2周目で取れた新しい年度の行は、前の年度の行を置き換える。
                if code in rows:
                    if rows[code][1] == year:
                        raise ValueError("重複")
                    if rows[code][1] > year:
                        continue
                for name, fix in CORRECTIONS.get(code, {}).items():
                    row[name] = dict(row[name], **fix)
                check_prefecture(refs[row["source"]]["url"], code)
                if refs[row["source"]]["url"] in ROBOTS_BLOCKED:
                    raise ValueError("サイトが robots.txt で自動の取得を断っている")
                sid = sources.add("n" + cities[code]["pref"], refs[row["source"]])
                parts = [component(name, row[name], year) if row.get(name) else None for name in COMPONENTS]
                if None in parts[:3] or (year == 2026 and parts[3] is None):
                    raise ValueError("区分が足りない")
                # 条例の引用と例規集の本文は法令なのでそのまま。ほかのページの行は数字と見出し語だけにする。
                if code in QUOTES or statute(refs[row["source"]]):
                    raw = excerpt(QUOTES.get(code) or row.get("raw"))
                else:
                    raw = facts_only(row.get("raw"), cities[code]["name"])
                if not raw:
                    raise ValueError("原本の行（raw）に数字がない")
                notes[code] = nhi_notes(code, row, refs, refs[row["source"]], cities)
                rows[code] = [sid, year, *parts, raw]
                unverified.discard(code)
                if excerpt_only(refs[row["source"]]):
                    unverified.add(code)
            except (KeyError, ValueError, TypeError, InvalidOperation, AtlasError) as exc:
                problems.append((path.name, code, row.get("name"), f"{type(exc).__name__}: {exc}"))
    notes = {code: list(dict.fromkeys(found)) for code, found in sorted(notes.items()) if found}
    return rows, problems, notes, sorted(unverified)


def list_year(title, fallback):
    """一覧の題名にある年度（令和N年度・令和N年4月）を西暦にする。無ければ収集の記録を使う。"""
    match = re.search(r"令和\s*([0-9０-９]+)\s*年(?:度|\s*[4４]月)", title)
    return 2018 + int(match.group(1)) if match else int(fallback)


def fixed_asset(folder, cities, sources):
    rows, problems, unverified = {}, [], []
    for path, doc in collected(folder, "fixed/*.json"):
        refs = doc.get("sources", {})
        for row in doc.get("rows", []):
            code = str(row.get("code", ""))
            try:
                if code not in cities or code in rows:
                    raise ValueError("団体コードが不明か重複")
                rate = fraction(row["rate"])
                if not 0.014 <= rate <= 0.021:
                    raise ValueError(f"率 {rate} が範囲外")
                year = list_year(refs[row["source"]]["title"], row.get("fiscal_year") or doc.get("fiscal_year"))
                if not 2024 <= year <= 2026:
                    raise ValueError(f"一覧が古いか年度が不明: {year}")
                check_prefecture(refs[row["source"]]["url"], code)
                sid = sources.add("f" + cities[code]["pref"], refs[row["source"]])
                rows[code] = [rate, sid, year, facts_only(row.get("raw"), cities[code]["name"])]
                if excerpt_only(refs[row["source"]]):
                    unverified.append(code)
            except (KeyError, ValueError, TypeError, InvalidOperation, AtlasError) as exc:
                problems.append((path.name, code, row.get("name"), f"{type(exc).__name__}: {exc}"))
    return rows, problems, sorted(unverified)


def grades(folder, cities, sources):
    rows, problems = {}, []
    for path, doc in collected(folder, "grades.json"):
        refs = doc.get("sources", {})
        for row in doc.get("rows", []):
            code, grade = str(row.get("code", "")), str(row.get("grade", ""))
            try:
                if code not in cities or code in rows or not re.fullmatch("[123]-[12]", grade):
                    raise ValueError(f"コードか級地が不正: {grade}")
                rows[code] = [grade, sources.add("g", refs[row["source"]]), excerpt(row.get("raw"))]
            except (KeyError, ValueError, TypeError, AtlasError) as exc:
                problems.append((path.name, code, row.get("name"), f"{type(exc).__name__}: {exc}"))
    return rows, problems


def text(value, limit=200):
    if value is None:
        return None
    value = " ".join(str(value).split())
    return value[:limit] or None


def phone(value):
    value = text(value, 40)
    if value is None:
        return None
    value = value.replace("‐", "-").replace("－", "-").replace("（", "(").replace("）", ")")
    if not re.fullmatch(r"[0-9()\- ]{9,20}(?:[（(]?内線.{0,10})?", value):
        raise ValueError(f"電話番号の形: {value}")
    return value


def street(value):
    """国税庁のページの住所から、英語の表記と送付先の案内を除く。"""
    value = text(value, 400)
    if value is None:
        return None
    value = re.sub(r"^\(Address\)\s*", "", value).split("【")[0]
    value = re.sub(r"\s+[0-9][0-9\-]*\s+[A-Za-z].*$", "", value)
    # 住所の後ろに管轄の市町村が続く資料がある。
    return re.sub(r"\s+\S*[市町村]、.*$", "", value).strip()[:200] or None


def ward_areas(raw, wards):
    """管轄の原文から、受け持つ区を「中区、南区の一部」の形で取り出す。区が読み取れなければ None。"""
    if not raw or not wards:
        return None
    raw = re.sub(r"\s*\([A-Za-z][^)]*\)\s*", "", str(raw)).replace("市のうち", "市、")
    exclusion = r"[（(][^（）()]*除く[^（）()]*[）)]"
    excluded = "".join(re.findall(exclusion, raw))
    body = re.sub(exclusion, "", raw)
    # 「安佐南区を除く」で南区まで除かないように、区名の前は区切りに限る。
    left = {ward for ward in wards if re.search(rf"(?:^|(?<=[\s、,・（(市び])){ward}", excluded)}
    city_except = bool(left)
    found = []
    for ward in wards:
        # 住所の中の区名（浦和区北浦和…）を拾わないように、区名の後ろは区切りに限る。
        match = re.search(rf"(?:^|(?<=[\s、,・（(市び|])){ward}"
                          rf"(?:(?P<part>(?:及び[^、,\s]{{1,6}}区)?(?:の(?:一部|うち)|[（(]一部))"
                          rf"|(?=$|[\s、,・）)|。]|及び))", body)
        if ward in left:
            continue
        if match:
            found.append(ward + ("の一部" if match.group("part") else ""))
        elif city_except:
            found.append(ward)
    return "、".join(found) or None


def all_wards():
    doc = json.loads((ROOT / "skills/tax-atlas/data/jp/codes.json").read_text(encoding="utf-8"))
    wards = {}
    for ward in doc["wards"]:
        wards.setdefault(ward["city"], []).append(ward["name"])
    return wards


def offices(folder, cities, sources, kind):
    """kind は tax（税務署）か pref（県税事務所）。事務所の一覧と、市区町村ごとの番号を返す。"""
    items, index, problems, seen = [], {}, [], set()
    wards = all_wards()
    pattern = "tax-offices.json" if kind == "tax" else "pref-offices/*.json"
    for path, doc in collected(folder, pattern):
        refs = doc.get("sources", {})
        rows = doc.get("rows", [])
        for row in rows:
            try:
                name = text(row["name"], 80)
                entries = [c if isinstance(c, dict) else {"code": c}
                           for c in (row.get("codes") if kind == "tax" else row.get("covers")) or []]
                covers = [str(e["code"]) for e in entries if not e.get("partial")]
                partial = [str(e["code"]) for e in entries if e.get("partial")]
                partial += [str(c["code"] if isinstance(c, dict) else c) for c in row.get("partial_codes") or []]
                if kind == "pref" and row.get("partial"):
                    partial, covers = list(dict.fromkeys(covers + partial)), []
                if not name or not (covers or partial):
                    raise ValueError("名前か管轄がない")
                unknown = [code for code in covers + partial if code not in cities]
                if unknown:
                    raise ValueError(f"団体コード表にない: {unknown[0]}")
                sid = sources.add(("t" if kind == "tax" else "p"), refs[row["source"]])
                number = len(items)
                names = [ward for code in covers + partial for ward in wards.get(code, [])]
                areas = ward_areas(row.get("areas_raw" if kind == "tax" else "raw"), names)
                items.append([name, street(row.get("address")), phone(row.get("phone")), sid,
                              [text(t, 30) for t in row.get("taxes") or []], areas])
                for code, is_partial in [(c, False) for c in covers] + [(c, True) for c in partial]:
                    index.setdefault(code, []).append([number, is_partial])
                    seen.add(code)
            except (KeyError, ValueError, TypeError, AtlasError) as exc:
                problems.append((path.name, "-", row.get("name"), f"{type(exc).__name__}: {exc}"))
    return items, index, problems


def websites(folder, cities, sources):
    sites, problems = {}, []
    for path, doc in collected(folder, "websites/*.json"):
        refs = doc.get("sources", {})
        for row in doc.get("rows", []):
            code = str(row.get("code", ""))
            try:
                if code not in cities or code in sites:
                    raise ValueError("団体コードが不明か重複")
                url = str(row["url"]).strip()
                check_url(url, False)
                sites[code] = [url, sources.add("w", refs[row["source"]])]
            except (KeyError, ValueError, TypeError, AtlasError) as exc:
                problems.append((path.name, code, row.get("name"), f"{type(exc).__name__}: {exc}"))
    return sites, problems


def municipal_desks(folder, cities, sources):
    desks, problems = {}, []
    for path, doc in collected(folder, "muni-offices/*.json"):
        refs = doc.get("sources", {})
        for row in doc.get("rows", []):
            code = str(row.get("code", ""))
            try:
                if code not in cities or code in desks:
                    raise ValueError("団体コードが不明か重複")
                name, number = text(row.get("department"), 80), phone(row.get("phone"))
                if not number:
                    raise ValueError("電話がない")
                # 一覧の種類で、その番号が受け持つ税が違う。
                title = refs[row["source"]]["title"]
                duty = "tax" if "税務担当" in title else "tokucho" if "特別徴収" in title else "resident"
                desks[code] = [name, number, text(row.get("address")), sources.add("m", refs[row["source"]]), duty]
            except (KeyError, ValueError, TypeError, AtlasError) as exc:
                problems.append((path.name, code, row.get("name"), f"{type(exc).__name__}: {exc}"))
    return desks, problems


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    # 差分が読めるように、市区町村ごとに改行する。
    body = re.sub(r'(?<=[\]}"0-9]),(?="\d{6}":)', ",\n", body)
    path.write_text(body + "\n", encoding="utf-8")


def document(applies, sources, **extra):
    return {"schema": "tax-atlas/1", "jurisdiction": "JP", "applies": applies,
            "status": "confirmed", "sources": sources, **extra}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("collect", "cityplanning", "cityplanning-url", "cityplanning-year", "checked", "out"):
        parser.add_argument(f"--{name}", required=True)
    args = parser.parse_args()
    folder, out, cities = Path(args.collect), Path(args.out), codes()
    report = {}

    # 先に公式サイトの一覧を読み、独自ドメインの自治体サイトも以降の行で公式として扱う。
    source = Sources(args.checked)
    sites, site_problems = websites(folder, cities, source)
    owners = {}
    for code, (url, _) in sites.items():
        owners.setdefault((urlsplit(url).hostname or "").removeprefix("www."), set()).add(code[:2])
    official_sites.municipal_hosts = lambda: frozenset(owners)
    official_sites.site_prefectures = lambda: owners
    desks, desk_problems = municipal_desks(folder, cities, source)
    if desks or sites:
        write(out / "offices/municipal.json",
              document({"kind": "any"}, source.items, columns=["department", "phone", "address", "source", "kind"],
                       rows=dict(sorted(desks.items())), websites=dict(sorted(sites.items()))))

    source, listed_year = Sources(args.checked), int(args.cityplanning_year)
    sid = source.add("c", {"url": args.cityplanning_url,
                           "title": f"総務省 令和{listed_year - 2018}年度 市町村交付金及び都市計画税に関する調（市町村別内訳）"})
    rates = city_planning(args.cityplanning, cities)
    changes, remarks, excerpted = city_planning_changes(folder, cities, source)
    write(out / f"local/city-planning-fy{listed_year}.json",
          document({"kind": "fiscal-year", "year": listed_year}, source.items, source=sid,
                   columns=["city_planning_tax_rate"], rows=dict(sorted(rates.items())),
                   changes=dict(sorted(changes.items())), caveats=dict(sorted(remarks.items())),
                   unverified=excerpted))
    report["都市計画税"] = (len(rates), [])

    source = Sources(args.checked)
    rows, problems, remarks, excerpted = nhi(folder, cities, source)
    # 置き換えで使わなくなった出典は残さない。
    used = {row[0] for row in rows.values()}
    source.items = {sid: item for sid, item in source.items.items() if sid in used}
    if rows:
        law = source.add("z", {"url": LAW_URL, "title": "地方税法施行令（第56条の88の2・第56条の89）"})
        write(out / "local/nhi-fy2026.json",
              document({"kind": "fiscal-year", "year": 2026}, source.items, common=dict(COMMON, source=law),
                       columns=["source", "year", "medical", "support", "care", "child", "raw"],
                       rows=dict(sorted(rows.items())), caveats=remarks, unverified=excerpted))
    report["国保"] = (len(rows), problems)

    source = Sources(args.checked)
    rows, problems, excerpted = fixed_asset(folder, cities, source)
    if rows:
        write(out / "local/fixed-asset-fy2026.json",
              document({"kind": "fiscal-year", "year": 2026}, source.items,
                       columns=["rate", "source", "year", "raw"], rows=dict(sorted(rows.items())),
                       caveats={code: [EXCERPT_NOTE] for code in excerpted}, unverified=excerpted))
    report["固定資産税"] = (len(rows), problems)

    source = Sources(args.checked)
    rows, problems = grades(folder, cities, source)
    if rows:
        write(out / "grades.json",
              document({"kind": "any"}, source.items, columns=["grade", "source", "raw"],
                       rows=dict(sorted(rows.items()))))
    report["級地"] = (len(rows), problems)

    for kind, filename, label in (("tax", "tax-offices", "税務署"), ("pref", "pref-offices", "県税事務所")):
        source = Sources(args.checked)
        items, index, problems = offices(folder, cities, source, kind)
        if items:
            write(out / f"offices/{filename}.json",
                  document({"kind": "any"}, source.items, offices=items,
                           columns=["name", "address", "phone", "source", "taxes", "areas"],
                           rows=dict(sorted(index.items()))))
        report[label] = (len(index), problems)

    report["市区町村の税担当課"] = (len(desks), desk_problems)
    report["公式サイト"] = (len(sites), site_problems)

    for label, (count, problems) in report.items():
        print(f"{label}: {count}/{len(cities)} 件、除いた行 {len(problems)}")
        for problem in problems[:15]:
            print("   ", *problem)


if __name__ == "__main__":
    main()
