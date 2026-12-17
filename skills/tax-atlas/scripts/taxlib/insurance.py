"""国民年金と国保の世帯別概算。"""
from decimal import Decimal

from .common import require
from .maths import floor100


def health_premiums(rule, members, property_tax=0):
    """資産割は世帯の固定資産税額にかける（軽減の対象外）。"""
    household_income = sum(p["income"] for p in members)
    reduction = rule["reduction"]
    # 給与収入の入力は本人分のみ。給与者数は最大1人なので2人目からの加算は常に0。
    discount = next((r["rate"] for r in reduction["levels"]
                     if household_income <= reduction["base"] + r["per_member"] * len(members)), 0)
    amounts = {}
    for part in rule["components"]:
        eligible = [p for p in members if "age_min" not in part or part["age_min"] <= p["age"] <= part["age_max"]]
        base = sum(max(0, p["income"] - rule["income_deduction"]) for p in eligible)
        fixed = Decimal(part["per_household"]) if eligible else Decimal(0)
        for person in eligible:
            age = person["age"]
            if age < 18 and part.get("under18_per_person_free"):
                continue
            amount = part["per_person"]
            if age < 6:
                amount *= 1 - rule["preschool_per_person_reduction"]
            if age >= 18:
                amount += part.get("per_adult_extra", 0)
            fixed += amount
        charge = base * part["income_rate"] + fixed * (1 - discount)
        if eligible:
            charge += property_tax * part.get("asset_rate", 0)
        amounts[part["id"]] = floor100(min(part["cap"], charge))
    return amounts, discount


def pension_members(data, notes):
    family = data["family"]
    count = int(20 <= data["age"] < 60)
    spouse = family.get("spouse")
    if spouse and 20 <= spouse["age"] < 60:
        if "national_pension" not in spouse:
            require(spouse["income"] == 0,
                    "配偶者に所得があります。family.spouse.national_pension に true または false を指定してください。")
            notes.append("配偶者は国民年金の第1号被保険者として含めました（厚生年金に入っている場合は "
                         "family.spouse.national_pension を false にしてください）。")
        count += int(spouse.get("national_pension", True))
    adults = [p for p in family["dependents"] if 20 <= p["age"] < 60]
    if any("national_pension" not in p for p in adults):
        notes.append("20〜59歳の扶養親族のうち、national_pension を省略した人の国民年金は含めていません。")
    return count + sum(p.get("national_pension", False) for p in adults)


def insurance(db, data, income, details, notes, missing):
    family = data["family"]
    # 社会保険料が指定されていれば、年金と国保の試算は参考額。出せなくても「未算入」にはしない。
    explicit = "social_insurance" in data["deductions"]
    payments = {"national_pension": 0, "national_health_insurance": 0}
    if data["national_pension"]:
        count = pension_members(data, notes)
        if count:
            payments["national_pension"] = db["national_pension_monthly"] * count * 12
            period = db.values["national_pension_monthly"]["year"]
            notes.append(f"国民年金は{period}年度の月額で12か月分の概算です。")
    if data["national_health_insurance"]:
        person = {"age": data["age"], "income": income}
        household = [person, *family["dependents"]]
        if "spouse" in family:
            household.append(family["spouse"])
        members = [p for p in household if p["age"] < 75]
        if len(members) != len(household):
            notes.append("75歳以上の人は後期高齢者医療制度の対象のため国保の試算から除きました"
                         "（その保険料は含めていません。軽減の判定でも数えていません）。")
        key = "national_health_insurance"
        if members and db.usable(key):
            rule = db[key]
            property_tax = data.get("property_tax")
            amounts, discount = health_premiums(rule, members, property_tax or 0)
            details.update(health_components=amounts, health_reduction=discount)
            payments[key] = sum(amounts.values())
            notes.append("国民健康保険は今年の所得を使った加入者分の目安です。")
            legal = db.values[key].get("legal")
            if legal:
                notes.append(f"国保の軽減の基準と、資料に無い限度額は地方税法施行令の値です: {legal}")
            if any(part.get("asset_rate") for part in rule["components"]):
                if property_tax is None:
                    (notes if explicit else missing).append("国保の資産割は固定資産税額の指定がないため未算入です（入力の property_tax に"
                                   "世帯の固定資産税額を指定できます）。")
                else:
                    notes.append("国保の資産割は指定の固定資産税額で計算しました。対象の資産の範囲は市区町村で確認してください。")
            if any(p is not person and p["income"] for p in members):
                notes.append("国保の軽減判定では、給与所得者等の数を最大1人として計算しています。")
        elif members:
            payments[key] = None
            if explicit:
                notes.append("国民健康保険の確認済み料率がないため、参考の国保は試算していません。")
            else:
                missing.append("国民健康保険の確認済み料率がないため、国保の試算は未算入です。")
                notes.append("国民健康保険が未算入のため、所得税・住民税は実際より高く出ています。")
    if explicit:
        details["insurance_estimates"] = payments
        notes.append("社会保険料の控除と支出には指定額を使いました。年金・国保の試算は参考額です。")
        return {"social_insurance": data["deductions"]["social_insurance"]}
    return payments
