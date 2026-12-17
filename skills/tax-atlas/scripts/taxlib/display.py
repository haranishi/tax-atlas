"""コマンドの日本語表示。出典は表中の番号で参照する。"""
from decimal import Decimal

from .common import STATUSES
from .profile import LABELS

TAXES = {
    "income_tax": "所得税・復興特別所得税", "resident_tax": "住民税・森林環境税",
    "individual_business_tax": "個人事業税", "national_pension": "国民年金",
    "national_health_insurance": "国民健康保険", "social_insurance": "社会保険料（指定額）",
    "corporate_tax": "法人税", "local_corporation_tax": "地方法人税", "defense_surtax": "防衛特別法人税",
    "corporate_resident_tax": "法人住民税", "corporate_business_tax": "法人事業税",
    "special_corporate_business_tax": "特別法人事業税",
}
DETAILS = {
    "profit": "青色申告特別控除前の利益", "blue_deduction": "適用した青色申告特別控除",
    "business_income": "事業所得", "salary_income": "給与所得", "total_income": "合計所得",
    "income_basic": "所得税の基礎控除", "income_spouse": "所得税の配偶者控除・配偶者特別控除",
    "income_dependents": "所得税の扶養控除・特定親族特別控除",
    "resident_basic": "住民税の基礎控除", "resident_spouse": "住民税の配偶者控除・配偶者特別控除",
    "resident_dependents": "住民税の扶養控除・特定親族特別控除",
    "social_insurance": "社会保険料控除", "medical_deduction": "医療費控除", "income_tax_base": "所得税の課税所得",
    "reconstruction_tax": "うち復興特別所得税", "resident_tax_base": "住民税の課税所得",
    "taxable_income": "法人税の課税所得", "pref_per_capita": "都道府県の均等割", "muni_per_capita": "市区町村の均等割",
    "pref_levy": "都道府県の", "muni_levy": "市区町村の",
    "muni_levy_lower": "市町村の法人税割の下限（標準税率）", "forest_environment_tax": "森林環境税",
    "business_tax_deduction": "月割り後の事業主控除", "business_tax_base": "事業税の課税所得",
    "standard_business_tax": "標準税率での法人事業税",
}


def cell(value):
    return str(value).replace("|", "｜").replace("<", "＜").replace(">", "＞").replace("\n", " ")


def yen(value):
    return f"{value:,}円"


def pct(rate):
    return format((Decimal(rate) * 100).normalize(), "f") + "%"


def bands(rows, rates=False):
    parts = []
    for upper, *items in rows:
        limit = yen(upper) + "以下" if upper is not None else "それ以上"
        parts.append(limit + " " + "／".join(pct(x) if rates and i == 0 else yen(x)
                                             for i, x in enumerate(items)))
    return "、".join(parts)


def levy_text(levy):
    text = pct(levy["rate"])
    if "reduced" in levy:
        rule = levy["reduced"]
        condition = "資本金" + yen(rule["capital_max"]) + "以下"
        if "corporate_tax_max" in rule:
            condition += "かつ" if rule["logic"] == "and" else "または"
            condition += "年換算の法人税額" + yen(rule["corporate_tax_max"]) + "以下"
        text += f"（{condition}なら{pct(rule['rate'])}）"
    return text + levy.get("note", "")


def pref_text(v, city):
    levy = v["corporate_tax_levy"]
    per = v["corporate_per_capita"]
    if "special_ward" in levy and not city:
        text = "法人税割（23区） " + levy_text(levy["special_ward"]) + "、法人税割（市町村） " + levy_text(levy)
    else:
        text = "法人税割 " + levy_text(levy["special_ward"] if city.get("special_ward") else levy)
    text += "。均等割 " + "、".join((f"{yen(t['over'])}超で" if t["over"] else "") +
                                   ("標準額" if t["multiplier"] == 1 else f"標準の{t['multiplier']}倍")
                                   for t in per["tiers"])
    if per["flat_add"]:
        text += "＋" + yen(per["flat_add"])
    tax = v["business_tax"]
    if tax["type"] == "standard":
        return text + "。事業税は標準税率"
    rule = tax["standard_if"]
    return (text + "。事業税 " + "／".join(map(pct, tax["rates"])) +
            f"（資本金{yen(rule['capital_max'])}以下かつ年換算所得{yen(rule['income_max'])}以下なら標準税率）")


def describe(key, entry, city):
    v = entry["value"]
    if key.startswith("component:"):
        if "brackets" in v:
            return "、".join(("超過分" if bound is None else f"{bound:,}以下") + " " + pct(rate)
                            for bound, rate in v["brackets"])
        return pct(v["rate"]) if "rate" in v else str(v["amount"])
    if key.startswith("note:"):
        return v
    if key == "region_grade":
        return v + "級地"
    if key == "defense_surtax":
        return f"{v['from']}開始分から {pct(v['rate'])}、基礎控除は年{yen(v['annual_deduction'])}"
    if key == "corporate_prefecture":
        return pref_text(v, city)
    if key == "corporate_municipal":
        levy = "都に合算" if city.get("special_ward") else pct(v["corporate_rate"]) + ("（不均一）" if v["uneven"] else "")
        return "法人税割 " + levy + "、均等割 " + "／".join(map(yen, v["per_capita"]))
    if key == "corporate_business_tax":
        return bands(v["brackets"], True)
    if key == "corporate_levy_rate":
        return (f"道府県 {pct(v['pref'])}（上限{pct(v['pref_limit'])}）、"
                f"市町村 {pct(v['muni'])}（上限{pct(v['muni_limit'])}）")
    if key == "corporate_per_capita_muni":
        return "、".join((yen(limit) + "以下" if limit else "上限なし") +
                         ("・50人超 " if large else "・50人以下 ") + yen(amount) for limit, large, amount in v)
    if key == "city_planning_tax":
        return (pct(v["rate"]) if v["rate"] else "課税なし") + "　" + v["area"]
    if key == "property_tax":
        e = v["exemption"]
        return f"{pct(v['rate'])}、土地{yen(e['land'])}・家屋{yen(e['house'])}・償却資産{yen(e['depreciable'])}未満"
    if key == "national_health_insurance":
        parts = []
        for p in v["components"]:
            per = "1人" + yen(p["per_person"])
            if p.get("under18_per_person_free"):
                per = "18歳以上" + per
            if p.get("per_adult_extra"):
                per += "（大人は別途" + yen(p["per_adult_extra"]) + "加算）"
            asset = f"＋資産割{pct(p['asset_rate'])}" if p.get("asset_rate") else ""
            parts.append(f"{p['label']} {pct(p['income_rate'])}{asset}＋{per}＋世帯{yen(p['per_household'])}"
                         f"（上限{yen(p['cap'])}）")
        return "、".join(parts)
    if key == "resident_income_rate":
        suffix = "_designated" if city.get("designated") else ""
        return "道府県 " + pct(v["pref" + suffix]) + "、市町村 " + pct(v["muni" + suffix])
    if key == "resident_per_capita":
        return f"道府県 {yen(v['pref'])}、市町村 {yen(v['muni'])}"
    if key.endswith("individual_surtax"):
        return f"均等割 {yen(v['per_capita'])}、所得割 {pct(v['income_rate'])}"
    if key in ("exemption_per_capita", "exemption_income_levy"):
        return f"1人{yen(v['per_person'])}＋{yen(v['base'])}、扶養ありならさらに{yen(v['dependents_add'])}"
    if key == "adjustment_deduction":
        return f"所得{yen(v['income_limit'])}以下。課税所得{yen(v['threshold'])}を境に計算方法が変わります"
    if key == "medical_deduction":
        return f"上限{yen(v['cap'])}、差引額は{yen(v['floor'])}と所得の{pct(v['floor_rate'])}の小さい方"
    if key == "salary_income":
        return f"給与収入{yen(v['zero_below'])}未満は所得0円、控除の上限は{yen(v['top_deduction'])}"
    if key == "blue_deduction_options":
        return "／".join(map(yen, v))
    if key.endswith("dependent_deduction"):
        return (f"一般{yen(v['general'])}、特定{yen(v['specific'])}、老人{yen(v['elderly'])}、"
                f"同居老親等{yen(v['elderly_cohabiting'])}")
    if key == "business_tax_rates":
        return "、".join(f"第{k}種 {pct(rate)}" if k.isdigit() else f"第3種の軽減 {pct(rate)}" for k, rate in v.items())
    if key == "business_categories":
        return "、".join(f"{k}　{'・'.join(names)}" for k, names in v.items())
    if isinstance(v, list):
        return entry["unit"] + "　" + bands(v, key == "brackets")
    return pct(v) if key == "property_tax_rate" or entry["unit"].startswith("rate") else yen(v)


def period(applies):
    if "from" in applies:
        return f"{applies['from']}〜{applies['to']}開始"
    if "year" in applies:
        return str(applies["year"]) + ("年分" if applies["kind"] == "income-year" else "年度")
    return "年度指定なし"


def entrances(sources):
    return [f"- {code}　{cell(s['title'])}（{s['checked_at']}確認）　{cell(s['url'])}"
            for code, s in sources.items()]


def amounts(result):
    unit = (result.get("currency") or "") if result["type"] == "generic" else "円"
    lines = ["", "## 概算", "", "| 税目・保険料 | 金額 |", "|---|---:|"]
    for key, value in result["taxes"].items():
        name = TAXES[key] if key in TAXES else result["used"][key]["value"]["label"]
        amount = "未算入" if value is None else f"{value:,}{unit}"
        lines.append(f"| {cell(name)} | {cell(amount)} |")
    label = "算入分の合計" if result.get("missing") else "合計"
    lines.append(f"| **{label}** | **{result['total']:,}{cell(unit)}** |")
    if "take_home" in result:
        suffix = "（未算入の税・保険料を引く前）" if result.get("missing") else ""
        lines.append(f"\n手取りの目安は{yen(result['take_home'])}です{suffix}。")
    if "months" in result:
        lines.append(f"\n所得の按分は{result['months']}か月、均等割は{result['per_capita_months']}か月です。")
    if "details" in result:
        d = result["details"]
        corporate = result["type"] == "corporate"
        special = corporate and result["region"]["municipality"].get("special_ward")
        lines.extend(["", "### 計算の内訳", ""])
        for key, label in DETAILS.items():
            if key in d:
                if key in ("pref_levy", "muni_levy"):
                    label += "法人税割" if corporate else "所得割"
                if special and key == "pref_per_capita":
                    label = "都民税均等割（特別区分を含む）"
                if special and key == "muni_per_capita":
                    continue
                lines.append(f"- {label}　{yen(d[key])}")
        if "health_components" in d:
            for part in result["used"]["national_health_insurance"]["value"]["components"]:
                lines.append(f"- 国保の{cell(part['label'])}　{yen(d['health_components'][part['id']])}")
    return lines


def report(command, result):
    sources = {}

    def reference(entry):
        source = entry["source"]
        label = f"{cell(source['title'])}（{source['checked_at']}確認）"
        if source.get("url"):
            label += "　" + cell(source["url"])
        index = sources.setdefault(label, len(sources) + 1)
        return f"{period(entry['applies'])}・{STATUSES[entry['status']]}〔{index}〕"

    region = result["region"]
    name = region["name"] if isinstance(region, dict) else region
    city = region.get("municipality", {}) if isinstance(region, dict) else {}
    kind = {"individual": "個人", "corporate": "法人", "generic": "記録した税目"}[result["type"]]
    lines = [f"\n# {name}　{kind}　{result['year']}年" + ("度" if result["type"] == "corporate" else "分")]
    if "business_region" in result and region != result["business_region"]:
        lines.append("事業所　" + result["business_region"]["name"])
    if command == "estimate":
        lines.extend(amounts(result))
    for key, heading in (("missing", "不足している項目"), ("warnings", "警告"), ("checks", "確認が必要な項目"),
                         ("notes", "計算上の注意")):
        items = result.get(key, [])
        if items or key == "checks" and command == "profile":
            lines.extend(["", "## " + heading, ""])
            lines.extend("- " + cell(item) for item in items or ["該当なし"])
    if result.get("sources"):
        lines.extend(["", "## 公式サイトの入口", "", *entrances(result["sources"])])
    if command == "profile" and result["procedures"]:
        lines.extend(["", "## 申告と納付", "", "| 税目 | 申告先 | 期限 | 書類 | 根拠 |", "|---|---|---|---|---|"])
        for p in result["procedures"]:
            row = [p["tax"], p["office"], p["deadline"], "、".join(p["documents"]), reference(p)]
            lines.append("| " + " | ".join(map(cell, row)) + " |")
    values = result.get("values", result.get("used", {}))
    if values:
        lines.extend(["", "## 税率・金額と根拠", "", "| 項目 | 値 | 適用期間・確度・出典 |", "|---|---|---|"])
    for key, entry in values.items():
        if key == "offices":
            continue
        label = LABELS.get(key, "注記")
        if key.startswith("component:"):
            label = entry["value"]["label"]
            if "currency" in entry["value"]:
                label += f"（{entry['value']['currency']}）"
        if entry.get("fallback"):
            label += "（標準値・要確認）"
        if entry.get("origin") == "record":
            label += "（記録）"
        lines.append(f"| {cell(label)} | {cell(describe(key, entry, city))} | {reference(entry)} |")
    if "offices" in values:
        offices = values["offices"]
        lines.extend(["", "## 窓口", "", "| 対象 | 窓口名 | 住所 | 電話 | 根拠 |", "|---|---|---|---|---|"])
        for office in offices["value"]:
            source = offices["sources"][office["source"]] if "source" in office else offices["source"]
            name = office["name"] + (f"（{office['url']}）" if office.get("url") else "")
            row = ["・".join(office["for"]), name, office.get("address") or "—", office.get("phone") or "—",
                   reference(dict(offices, source=source, status=office.get("status", offices["status"])))]
            lines.append("| " + " | ".join(map(cell, row)) + " |")
    if sources:
        lines.extend(["", "## 出典", ""])
    lines.extend(f"{index}. {source}" for source, index in sources.items())
    return "\n".join(lines)
