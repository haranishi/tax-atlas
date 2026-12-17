"""自治体の詳細・利用者の値に共通する形の検査。"""
import re
from decimal import Decimal

from .common import MAX_AMOUNT, AtlasError, array, boolean, fields, integer, number, require, string


def component(value):
    choices = {"rate", "amount", "brackets"}
    fields(value, "税目", ["label"], choices | {"currency"})
    string(value["label"], "税目名")
    if "currency" in value:
        string(value["currency"], "通貨", 16)
    require(len(choices.intersection(value)) == 1, "rate・amount・brackets のどれか一つが必要です。")
    if "rate" in value:
        number(value["rate"], "率")
    elif "amount" in value:
        number(value["amount"], "額", high=MAX_AMOUNT)
    else:
        rows = array(value["brackets"], "税率区分", 1)
        prev = 0
        for index, row in enumerate(rows):
            upper, rate = array(row, "税率区分の行", 2, 2)
            number(rate, "区分の率")
            if index == len(rows) - 1:
                require(upper is None, "最後の区分の上限は null にしてください。")
            else:
                upper = number(upper, "区分の上限", high=MAX_AMOUNT)
                require(upper > prev, "区分の上限は正の数で昇順にしてください。")
                prev = upper


def insurance(value):
    fields(value, "国保", ["components", "income_deduction", "reduction", "preschool_per_person_reduction"])
    integer(value["income_deduction"], "国保の所得控除")
    number(value["preschool_per_person_reduction"], "未就学児の軽減率")
    ids = set()
    for part in array(value["components"], "国保の区分", 1, 4):
        amounts = ["per_person", "per_household", "cap"]
        fields(part, "国保の区分", ["id", "label", "income_rate"] + amounts,
               ["age_min", "age_max", "per_adult_extra", "under18_per_person_free", "asset_rate"])
        if "asset_rate" in part:
            number(part["asset_rate"], "国保の資産割率")
        key = string(part["id"], "国保の区分名")
        require(key in ("medical", "support", "care", "child") and key not in ids, "国保の区分が不明か重複しています。")
        ids.add(key)
        string(part["label"], "国保の名称")
        for name in amounts:
            integer(part[name], name)
        number(part["income_rate"], "国保の所得割率")
        if key == "care" or "age_min" in part or "age_max" in part:
            minimum = integer(part.get("age_min"), "対象年齢の下限", 0, 150)
            integer(part.get("age_max"), "対象年齢の上限", minimum, 150)
        if key == "child" or "per_adult_extra" in part or "under18_per_person_free" in part:
            integer(part.get("per_adult_extra"), "大人の加算")
            boolean(part.get("under18_per_person_free"), "子どもの均等割免除")
    reduction = value["reduction"]
    fields(reduction, "国保軽減", ["base", "per_extra_earner", "levels"])
    integer(reduction["base"], "軽減基準")
    integer(reduction["per_extra_earner"], "給与者加算")
    prev = -1
    for level in array(reduction["levels"], "軽減の段階", 1):
        fields(level, "軽減の段階", ["rate", "per_member"])
        number(level["rate"], "軽減率")
        prev = integer(level["per_member"], "人数加算", prev + 1)


def corporate_row(value, standard):
    fields(value, "法人市町村民税", ["per_capita", "corporate_rate", "uneven"])
    for amount in array(value["per_capita"], "均等割", 9, 9):
        integer(amount, "均等割")
    if standard:
        limits = standard["corporate_levy_rate"]["value"]
        number(value["corporate_rate"], "法人税割率", limits["muni"], limits["muni_limit"])
    else:
        number(value["corporate_rate"], "法人税割率")
    boolean(value["uneven"], "不均一課税")


def municipality_value(row):
    amounts, rate, uneven = array(row, "法人市町村民税の行", 3, 3)
    return {"per_capita": amounts, "corporate_rate": rate, "uneven": uneven}


def check_surtax(value, standard, level, designated):
    fields(value, "個人住民税の上乗せ", ["per_capita", "income_rate"])
    fixed = integer(value["per_capita"], "均等割の差額", -MAX_AMOUNT)
    rate = number(value["income_rate"], "所得割の差", -1)
    if not standard:
        require(fixed >= 0 and rate >= 0, "標準額・標準税率を確認できない年度には減税を記録できません。")
        return
    # 道府県の差額は、指定都市があれば通常の配分と指定都市の配分の両方に適用される。
    bands = [level + "_designated"] if designated else [level]
    if level == "pref" and designated:
        bands.append("pref")
    rates = standard["resident_income_rate"]["value"]
    require(all(0 <= rates[band] + rate <= 1 for band in bands)
            and standard["resident_per_capita"]["value"][level] + fixed >= 0,
            "差額を反映した住民税の率または均等割が範囲外です。")


def check_value(key, value, standard, *, level="muni", designated=False):
    if key == "property_tax_rate":
        number(value, "固定資産税率")
    elif key == "city_planning_tax":
        fields(value, "都市計画税", ["rate", "area"])
        number(value["rate"], "都市計画税率", high=standard["city_planning_tax_limit"]["value"] if standard else 1)
        string(value["area"], "課税区域")
    elif key == "region_grade":
        require(value in ("1", "2", "3"), "級地は文字列の 1・2・3 で指定してください。")
    elif key == "exemption_per_capita":
        fields(value, "均等割の非課税限度額", ["per_person", "base", "dependents_add"])
        for name, amount in value.items():
            integer(amount, name)
    elif key == "individual_surtax":
        check_surtax(value, standard, level, designated)
    elif key == "corporate_municipal":
        corporate_row(value, standard)
    elif key == "national_health_insurance":
        insurance(value)
    elif key == "offices":
        for office in array(value, "窓口", 1):
            fields(office, "窓口", ["for", "name"], ["address", "phone", "source"])
            for tax in array(office["for"], "窓口の対象", 1):
                string(tax, "税目")
            string(office["name"], "窓口名")
            for name in ("address", "phone"):
                if office.get(name) is not None:
                    string(office[name], name)
    elif re.fullmatch(r"component:[\w.-]+", key):
        component(value)
    elif re.fullmatch(r"note:[\w.-]+", key):
        string(value, "注記")
    else:
        raise AtlasError("記録できないキーです。キーの名前と識別子を確認してください。")


def has_number(value):
    if isinstance(value, dict):
        return any(has_number(item) for item in value.values())
    if isinstance(value, list):
        return any(has_number(item) for item in value)
    return type(value) in (int, Decimal)
