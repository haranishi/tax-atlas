"""個人の所得、所得控除、住民税、事業税。保険は世帯ごとに集計する。"""
from .catalog import Catalog
from .common import AtlasError, array, boolean, fields, integer, require, string, year
from .insurance import insurance
from .maths import floor100, floor1000, lookup
from .regions import resolve


def check_input(data):
    fields(data, "個人の入力", ["type", "region", "year", "age", "business", "salary", "deductions",
                             "family", "national_pension", "national_health_insurance"],
           ["business_region", "property_tax"])
    year(data["year"])
    integer(data["age"], "年齢", 0, 150)
    integer(data["salary"], "給与収入")
    if "property_tax" in data:
        integer(data["property_tax"], "固定資産税額")
    for key in ("national_health_insurance", "national_pension"):
        boolean(data[key], key)
    business = data["business"]
    fields(business, "事業", ["revenue", "expenses", "blue_deduction", "months", "category"])
    for key in ("revenue", "expenses", "blue_deduction"):
        integer(business[key], key)
    string(business["category"], "事業区分")
    integer(business["months"], "事業月数", 1, 12)
    fields(data["deductions"], "控除", ["mutual_aid", "medical_paid", "medical_reimbursed",
                                   "other_income_tax", "other_resident_tax"], ["social_insurance"])
    for key, value in data["deductions"].items():
        integer(value, key)
    family = data["family"]
    fields(family, "家族", ["dependents"], ["spouse"])
    if "spouse" in family:
        check_member(family["spouse"], "配偶者", [])
    for person in array(family["dependents"], "扶養親族"):
        check_member(person, "扶養親族", ["cohabiting_parent"])


def check_member(person, name, optional):
    fields(person, name, ["age", "income"], optional + ["national_pension"])
    integer(person["age"], name + "の年齢", 0, 150)
    integer(person["income"], name + "の所得")
    if "national_pension" in person:
        boolean(person["national_pension"], name + "の national_pension")
    if "cohabiting_parent" in person:
        boolean(person["cohabiting_parent"], "同居老親等")


def salary_income(revenue, table, notes):
    if revenue < table["zero_below"]:
        return 0
    if revenue < table["flat_below"]:
        return revenue - table["flat_deduction"]
    for upper, amount in table["steps"]:
        if revenue < upper:
            return amount
    for upper, factor, offset in table["quarter_bands"]:
        if revenue < upper:
            return int((revenue // 4000 * 1000) * factor + offset)
    for upper, rate, offset in table["rate_bands"]:
        if revenue <= upper:
            return int(revenue * rate + offset)
    notes.append("給与所得の所得金額調整控除には対応していません。")
    return revenue - table["top_deduction"]


def dependent_type(person):
    age = person["age"]
    if age < 16:
        return None
    if 19 <= age <= 22:
        return "specific"
    if age >= 70:
        return "elderly_cohabiting" if person.get("cohabiting_parent") else "elderly"
    return "general"


def family_deductions(db, income, family, resident, details):
    prefix = "resident_" if resident else ""
    tag = prefix or "income_"
    limit = db[prefix + "dependent_income_limit"]
    basic = lookup(db[prefix + "basic_deduction"], income)
    adj = db["adjustment_deduction"] if resident else None
    diff = adj["difference"]["basic"] if resident else 0
    count = spouse_amount = dependent_amount = 0
    spouse = family.get("spouse")
    if spouse:
        ordinary = spouse["income"] <= limit
        count += int(ordinary)
        table = db[prefix + "spouse_deduction"]
        for index, row in enumerate(table):
            if income <= row[0]:
                if ordinary:
                    column = 2 if spouse["age"] >= 70 else 1
                    spouse_amount = row[column]
                    if resident:
                        diff += lookup(adj["spouse_difference"], income, column)
                else:
                    spouse_amount = lookup(db[prefix + "spouse_special"], spouse["income"], index + 1)
                break
    for person in family["dependents"]:
        kind = dependent_type(person)
        if person["income"] <= limit:
            count += 1
            if kind:
                dependent_amount += db[prefix + "dependent_deduction"][kind]
                if resident:
                    diff += adj["difference"]["dependent_" + kind]
        elif kind == "specific":
            dependent_amount += lookup(db[prefix + "specific_relative"], person["income"])
    details.update({tag + "basic": basic, tag + "spouse": spouse_amount, tag + "dependents": dependent_amount})
    return basic + spouse_amount + dependent_amount, count, diff


def income_tax(db, income, family, deductions, details):
    personal, _, _ = family_deductions(db, income, family, False, details)
    base = floor1000(max(0, income - personal - deductions))
    rate, offset = next((r, d) for limit, r, d in db["brackets"] if limit is None or base <= limit)
    tax = int(base * rate - offset)
    extra = int(tax * db["reconstruction_rate"])
    details.update(income_tax_base=base, income_rate=rate, income_tax_before_surtax=tax, reconstruction_tax=extra)
    return floor100(tax + extra)


def exemption(rule, dependents):
    return rule["per_person"] * (1 + dependents) + rule["base"] + (rule["dependents_add"] if dependents else 0)


def resident_tax(db, income, family, deductions, details, minor_exempt):
    personal, count, difference = family_deductions(db, income, family, True, details)
    base = floor1000(max(0, income - personal - deductions))
    adj = db["adjustment_deduction"]
    if income > adj["income_limit"]:
        adjustment = 0
    elif base <= adj["threshold"]:
        adjustment = min(difference, base)
    else:
        adjustment = max(difference - (base - adj["threshold"]), adj["floor"])
    fixed_limit = exemption(db["exemption_per_capita"], count)
    levy_limit = exemption(db["exemption_income_levy"], count)
    fixed_due = not minor_exempt and income > fixed_limit
    levy_due = not minor_exempt and income > levy_limit
    forest = db["forest_environment_tax"] if fixed_due else 0
    details.update(resident_tax_base=base, exemption_per_capita=fixed_limit, exemption_income_levy=levy_limit,
                   forest_environment_tax=forest, adjustment_base=adjustment)
    total = forest
    for level in ("pref", "muni"):
        band = level + ("_designated" if db.city.get("designated") else "")
        key = level + "_individual_surtax"
        extra = db[key] if db.usable(key) else {}
        rate = db["resident_income_rate"][band] + extra.get("income_rate", 0)
        fixed = db["resident_per_capita"][level] + extra.get("per_capita", 0) if fixed_due else 0
        credit = adjustment * adj["rate"][band] if levy_due else 0
        levy = floor100(max(0, base * rate - credit)) if levy_due else 0
        total += levy + fixed
        details.update({level + "_rate": rate, level + "_adjustment": int(credit),
                        level + "_levy": levy, level + "_per_capita": fixed})
    return total


def business_tax(db, business, profit, details, missing):
    category = business["category"]
    if category == "unknown":
        missing.append("事業区分が不明のため個人事業税は未算入です。")
        return None
    if category == "exempt":
        return 0
    rates = db["business_tax_rates"]
    require(category in rates, "事業区分は " + "・".join(rates) + "・exempt・unknown から選んでください。")
    # 月割りした事業主控除を千円単位で切り上げる。
    deduction = (db["business_tax_deduction"] * business["months"] + 11999) // 12000 * 1000
    base = floor1000(max(0, profit - deduction))
    details.update(business_tax_deduction=deduction, business_tax_base=base, business_rate=rates[category])
    return floor100(base * rates[category])


def individual(data):
    check_input(data)
    db = Catalog(data["region"], "individual", data["year"], need_city=True)
    office = resolve(data["business_region"]) if "business_region" in data else db.region
    if office["country"] != "JP":
        raise AtlasError("国内の事業所を指定してください。", 3)
    notes = ["消費税は計算に含めていません。", "障害者・寡婦・ひとり親の非課税判定には対応していません。"]
    if "municipality" in office and office["code"] != db.code:
        notes.append("事業所のある市区町村の住民税均等割は含めていません。")
    if data["salary"] and "social_insurance" not in data["deductions"]:
        notes.append("給与から引かれる社会保険料を含めていません。源泉徴収票の金額を deductions.social_insurance に指定してください。")
    missing = []
    b = data["business"]
    require(b["blue_deduction"] in db["blue_deduction_options"], "青色申告特別控除の金額が選択肢にありません。")
    profit = b["revenue"] - b["expenses"]
    blue = min(b["blue_deduction"], max(0, profit))
    salary = salary_income(data["salary"], db["salary_income"], notes)
    income = max(0, profit - blue + salary)
    minor_exempt = data["age"] < 18 and income <= db["exemption_special_persons_limit"]
    if minor_exempt:
        notes.append("未成年者の非課税限度額以下のため、住民税（均等割・所得割）と森林環境税は0円です。")
    details = dict(profit=profit, blue_deduction=blue, business_income=profit - blue,
                   salary_income=salary, total_income=income)
    d = data["deductions"]
    payments = insurance(db, data, income, details, notes, missing)
    social = sum(value for value in payments.values() if value is not None)
    rule = db["medical_deduction"]
    threshold = min(rule["floor"], int(income * rule["floor_rate"]))
    medical = min(rule["cap"], max(0, d["medical_paid"] - d["medical_reimbursed"] - threshold))
    details.update(social_insurance=social, medical_deduction=medical, mutual_aid=d["mutual_aid"])
    common = social + medical + d["mutual_aid"]
    taxes = {
        "income_tax": income_tax(db, income, data["family"], common + d["other_income_tax"], details),
        "resident_tax": resident_tax(db, income, data["family"], common + d["other_resident_tax"], details, minor_exempt),
        "individual_business_tax": business_tax(db, b, profit, details, missing),
        **payments,
    }
    total = sum(value for value in taxes.values() if value is not None)
    return {**db.result(), "business_region": office, "taxes": taxes, "total": total, "details": details,
            "take_home": profit + data["salary"] - total, "missing": missing, "notes": notes}
