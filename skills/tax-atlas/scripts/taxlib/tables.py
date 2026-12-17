"""同梱する税額表の必須項目、区分の並び、率と金額の検査。"""
from .common import MAX_AMOUNT, array, boolean, fields, integer, iso_date, number, require, string
from .sources import fact


def amounts(mapping, keys):
    fields(mapping, "金額表", keys)
    for key, value in mapping.items():
        integer(value, key)


def rates(mapping, keys):
    fields(mapping, "税率表", keys)
    for key, value in mapping.items():
        number(value, key)


def table(rows, columns, open_end=False):
    previous = -1
    for index, row in enumerate(array(rows, "区分表", 1)):
        size = len(columns) + 1
        upper, *values = array(row, "区分表の行", size, size)
        if open_end and index == len(rows) - 1:
            require(upper is None, "最後の区分の上限は null にしてください。")
        else:
            previous = integer(upper, "区分の上限", previous + 1)
        for value, check in zip(values, columns):
            check(value, "区分の値")


def values(doc, mandatory):
    items = doc["values"]
    fields(items, "税額表", mandatory.split())
    for key, entry in items.items():
        fact(doc, entry)
    return {k: v["value"] for k, v in items.items()}


def income(doc):
    v = values(doc, """brackets reconstruction_rate basic_deduction salary_income dependent_income_limit
               dependent_deduction spouse_deduction spouse_special specific_relative resident_spouse_special
               resident_specific_relative resident_dependent_income_limit blue_deduction_options medical_deduction""")
    table(v["brackets"], [number, integer], True)
    number(v["reconstruction_rate"], "復興税率")
    table(v["basic_deduction"], [integer])
    table(v["spouse_deduction"], [integer, integer])
    for prefix in ("", "resident_"):
        table(v[prefix + "spouse_special"], [integer] * len(v["spouse_deduction"]))
        table(v[prefix + "specific_relative"], [integer])
        integer(v[prefix + "dependent_income_limit"], "扶養の所得上限")
    amounts(v["dependent_deduction"], ["general", "specific", "elderly", "elderly_cohabiting"])
    for option in array(v["blue_deduction_options"], "青色申告特別控除", 1):
        integer(option, "青色申告特別控除")
    medical = v["medical_deduction"]
    integer(medical["floor"], "医療費控除の基準額")
    integer(medical["cap"], "医療費控除の上限")
    number(medical["floor_rate"], "医療費控除の率")
    salary = v["salary_income"]
    for key in ("zero_below", "flat_below", "flat_deduction", "top_deduction"):
        integer(salary[key], key)
    table(salary["steps"], [integer])

    def signed(value, name):
        integer(value, name, low=-MAX_AMOUNT)

    table(salary["quarter_bands"], [lambda x, k: number(x, k, high=4), signed])
    table(salary["rate_bands"], [number, signed])


def corporate(doc):
    v = values(doc, """standard_rate sme_capital_max reduced_band reduced_rate reduced_rate_high_income
               high_income_threshold excluded_rate local_corporation_tax_rate defense_surtax""")
    defense = v.pop("defense_surtax")
    iso_date(defense["from"], "適用開始日")
    number(defense["rate"], "防衛特別法人税率")
    integer(defense["annual_deduction"], "防衛特別法人税の控除額")
    for key, value in v.items():
        (number if "rate" in key else integer)(value, key)


def insurance(doc, prefectures):
    v = values(doc, "national_pension_monthly health_insurance_rate nursing_care_rate child_support_rate")
    integer(v["national_pension_monthly"], "年金の月額")
    rates(v["health_insurance_rate"], prefectures)
    number(v["nursing_care_rate"], "介護保険料率")
    number(v["child_support_rate"], "支援金率")


def standard(doc):
    v = values(doc, """resident_income_rate resident_per_capita forest_environment_tax resident_basic_deduction
               resident_spouse_deduction resident_dependent_deduction dependent_income_limit adjustment_deduction
               exemption_income_levy exemption_per_capita exemption_special_persons_limit business_tax_deduction
               business_tax_rates business_categories corporate_per_capita_pref corporate_per_capita_muni
               corporate_levy_rate corporate_business_tax special_corporate_business_tax property_tax city_planning_tax_limit""")
    for key in ("forest_environment_tax", "dependent_income_limit", "exemption_special_persons_limit", "business_tax_deduction"):
        integer(v[key], key)
    split = ["pref", "muni", "pref_designated", "muni_designated"]
    rates(v["resident_income_rate"], split)
    amounts(v["resident_per_capita"], ["pref", "muni"])
    table(v["resident_basic_deduction"], [integer])
    table(v["resident_spouse_deduction"], [integer, integer])
    kinds = ["general", "specific", "elderly", "elderly_cohabiting"]
    amounts(v["resident_dependent_deduction"], kinds)
    adj = v["adjustment_deduction"]
    for key in ("income_limit", "threshold", "floor"):
        integer(adj[key], key)
    rates(adj["rate"], split)
    amounts(adj["difference"], ["basic", *("dependent_" + k for k in kinds)])
    table(adj["spouse_difference"], [integer, integer])
    for name in ("exemption_income_levy", "exemption_per_capita"):
        for key in ("per_person", "base", "dependents_add"):
            integer(v[name][key], key)
    rates(v["exemption_per_capita"]["grade_ratio"], ["1", "2", "3"])
    rates(v["business_tax_rates"], ["1", "2", "3", "3-reduced"])
    for category in v["business_tax_rates"]:
        for industry in array(v["business_categories"][category], "業種", 1):
            string(industry, "業種")
    table(v["corporate_per_capita_pref"], [integer], True)
    tiers = array(v["corporate_per_capita_muni"], "市町村の均等割", 9, 9)
    for row in tiers:
        array(row, "市町村の均等割の行", 3, 3)
        boolean(row[1], "従業者の区分")
    for large in (False, True):
        table([row for row in tiers if row[1] == large], [boolean, integer], True)
    limits = v["corporate_levy_rate"]
    rates(limits, ["pref", "muni", "pref_limit", "muni_limit"])
    for side in ("pref", "muni"):
        require(limits[side] <= limits[side + "_limit"], "標準税率が上限を超えています。")
    table(v["corporate_business_tax"]["brackets"], [number], True)
    number(v["special_corporate_business_tax"], "特別法人事業税率")
    number(v["property_tax"]["rate"], "固定資産税率")
    amounts(v["property_tax"]["exemption"], ["land", "house", "depreciable"])
    number(v["city_planning_tax_limit"], "都市計画税率の上限")


def levy(policy, limits, combined=False):
    low = limits["pref"] + (limits["muni"] if combined else 0)
    high = limits["pref_limit"] + (limits["muni_limit"] if combined else 0)
    number(policy["rate"], "都道府県の法人税割率", low, high)
    if "reduced" in policy:
        rule = policy["reduced"]
        number(rule["rate"], "法人税割の軽減税率", low, policy["rate"])
        integer(rule["capital_max"], "資本金の上限")
        require(rule["logic"] in ("and", "or"), "軽減の条件を確認してください。")
        if "corporate_tax_max" in rule:
            integer(rule["corporate_tax_max"], "法人税額の上限")


def prefecture(row, std, special):
    limits = std["corporate_levy_rate"]["value"]
    levy(row["corporate_tax_levy"], limits)
    if special:
        levy(row["corporate_tax_levy"]["special_ward"], limits, True)
    policy = row["corporate_per_capita"]
    integer(policy["flat_add"], "均等割の加算")
    previous = MAX_AMOUNT + 1
    for tier in array(policy["tiers"], "均等割の倍率", 1):
        previous = integer(tier["over"], "資本金の下限", high=previous - 1)
        number(tier["multiplier"], "均等割の倍率", 1, MAX_AMOUNT)
    require(previous == 0, "均等割に最小の区分がありません。")
    business = row["business_tax"]
    if business["type"] == "standard":
        return
    require(business["type"] == "excess", "法人事業税の区分が不明です。")
    amounts(business["standard_if"], ["capital_max", "income_max"])
    brackets = std["corporate_business_tax"]["value"]["brackets"]
    for rate, (_, base) in zip(array(business["rates"], "超過税率", len(brackets), len(brackets)), brackets):
        number(rate, "超過税率", low=base)
