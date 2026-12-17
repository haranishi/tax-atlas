"""中小法人の概算。月割りの端数は税目ごとに定められた段階で処理する。"""
from calendar import monthrange
from decimal import Decimal

from .catalog import Catalog
from .common import MAX_AMOUNT, AtlasError, boolean, fields, integer, iso_date, require
from .maths import floor100, floor1000, lookup

FLAGS = {
    "multiple_offices": "分割法人",
    "large_parent": "大法人の子会社",
    "cooperative": "協同組合等",
    "in_liquidation": "清算中の法人",
    "group_tax": "グループ通算制度",
}


def month_counts(start, end):
    require(start <= end, "事業年度の終了日が開始日より前です。")
    months = (end.year - start.year) * 12 + end.month - start.month
    last = end.day == monthrange(end.year, end.month)[1]
    # 両端の日を含む。応当日が存在しない月はその末日で満了とする。
    if start.day == 1 and last:
        months += 1
        whole = True
    elif end.day + 1 < start.day and not last:
        months -= 1
        whole = False
    else:
        whole = end.day + 1 == start.day or (last and end.day + 1 < start.day)
    return months + int(not whole), max(1, months)


def reduced_income(income, annual, months):
    # 法人税基本通達16-4-1。月割りの端数は12倍したまま比較する。
    limit, remainder = divmod(annual * months, 12000)
    if remainder > income % 1000 * 12:
        limit += 1
    return min(floor1000(income), limit * 1000)


def corporate_levy(policy, capital, employees, tax, months, pref):
    rule = policy.get("reduced")
    if not rule:
        return policy["rate"]
    eligible = capital <= rule["capital_max"]
    if "corporate_tax_max" in rule:
        small_tax = tax * 12 <= rule["corporate_tax_max"] * months
        eligible = (eligible and small_tax) if rule["logic"] == "and" else (eligible or small_tax)
    if pref == "19" and capital == rule["capital_max"] and employees > 300:
        eligible = False
    return rule["rate"] if eligible else policy["rate"]


def resident_tax(db, capital, basis, employees, tax, months, per_months):
    pref = db["corporate_prefecture"]
    city = db["corporate_municipal"]
    policy = pref["corporate_per_capita"]
    multiplier = next((t["multiplier"] for t in policy["tiers"] if basis > t["over"]), None)
    require(multiplier is not None, "資本金等に対応する均等割の倍率がありません。", 4)
    annual = lookup(db["corporate_per_capita_pref"], basis) * multiplier + policy["flat_add"]
    index = next((i for i, (limit, large, _) in enumerate(db["corporate_per_capita_muni"])
                  if large == (employees > 50) and (limit is None or basis <= limit)), None)
    require(index is not None, "市町村の均等割の区分がありません。", 4)
    muni_annual = city["per_capita"][index]
    levy = pref["corporate_tax_levy"]
    special = db.city.get("special_ward", False)
    if special:
        levy = levy["special_ward"]
        annual += muni_annual
        muni_annual = 0
    pref_fixed = floor100(Decimal(annual) * per_months / 12)
    muni_fixed = floor100(muni_annual * per_months // 12)
    base = floor1000(tax)
    pref_rate = corporate_levy(levy, capital, employees, base, months, db.pref)
    muni_rate = Decimal(0) if special else city["corporate_rate"]
    details = dict(pref_per_capita=pref_fixed, muni_per_capita=muni_fixed, pref_rate=pref_rate,
                   muni_rate=muni_rate, pref_levy=floor100(base * pref_rate), muni_levy=floor100(base * muni_rate))
    if city["uneven"] and not special:
        details["muni_levy_lower"] = floor100(base * db["corporate_levy_rate"]["muni"])
        db.checks.append("不均一課税のため一覧の率で計算しました。市町村の軽減要件と標準税率での下限を確認してください。")
    total = pref_fixed + muni_fixed + details["pref_levy"] + details["muni_levy"]
    return total, details


def business_tax(db, income, capital, months):
    policy = db["corporate_prefecture"]["business_tax"]
    excess = policy["type"] == "excess"
    if excess:
        rule = policy["standard_if"]
        excess = not (capital <= rule["capital_max"] and floor1000(income) * 12 <= rule["income_max"] * months)
    bands = db["corporate_business_tax"]["brackets"]
    # 第6号様式記載の手引。境界は12倍のままにして、差を取った後に千円未満を落とす。
    base = income * 12
    lower = standard = actual = 0
    bases = []
    for index, (limit, rate) in enumerate(bands):
        upper = base if limit is None else min(base, limit * months)
        portion = floor1000((upper - lower) // 12)
        bases.append(portion)
        standard += floor100(portion * rate)
        actual += floor100(portion * (policy["rates"][index] if excess else rate))
        lower = upper
    special = floor100(standard * db["special_corporate_business_tax"])
    return actual, special, {"excess": excess, "standard_business_tax": standard,
                             "business_tax_base": sum(bases), "business_tax_bases": bases}


def corporate(data, allow):
    fields(data, "法人の入力", ["type", "region", "fiscal_year_start", "fiscal_year_end",
                             "capital", "employees", "taxable_income", "flags"],
           ["capital_for_per_capita", "business_income"])
    flags = data["flags"]
    fields(flags, "flags", [], list(FLAGS) + ["excluded_business"])
    for key, value in flags.items():
        if boolean(value, key) and key in FLAGS:
            raise AtlasError(FLAGS[key] + "の計算には対応していません。", 4)
    start = iso_date(data["fiscal_year_start"], "事業年度の開始日")
    end = iso_date(data["fiscal_year_end"], "事業年度の終了日")
    months, per_months = month_counts(start, end)
    require(1 <= months <= 12, "12か月を超える事業年度には対応していません。", 4)
    capital = integer(data["capital"], "資本金", low=-(10**15))
    require(capital > 0, "資本金が0円以下の法人には対応していません。", 4)
    basis = integer(data.get("capital_for_per_capita", capital), "均等割用の資本金等", low=-MAX_AMOUNT)
    require(basis >= capital, "均等割の区分に使う額（capital_for_per_capita）は「資本金等の額」と"
            "「資本金＋資本準備金」の大きい方なので、資本金を下回ることはありません。")
    employees = integer(data["employees"], "従業者数", high=10**8)
    income = integer(data["taxable_income"], "課税所得", low=-MAX_AMOUNT)
    business = integer(data.get("business_income", income), "事業所得", low=-MAX_AMOUNT)
    notes = ["消費税は計算に含めていません。"]
    if income < 0 or business < 0:
        notes.append("赤字のため所得を0として計算しました（欠損金の繰越し・繰戻しは扱いません）。")
        income, business = max(0, income), max(0, business)
    fiscal_year = end.year - int(end.month < 4)
    db = Catalog(data["region"], "corporate", fiscal_year, start, allow, need_city=True)
    require(capital <= db["sme_capital_max"], "資本金が中小法人の上限を超えています。", 4)
    if flags.get("excluded_business"):
        reduced = db["excluded_rate"]
    elif income * 12 > db["high_income_threshold"] * months:
        reduced = db["reduced_rate_high_income"]
    else:
        reduced = db["reduced_rate"]
    base = floor1000(income)
    low = reduced_income(income, db["reduced_band"], months)
    tax = floor100(low * reduced + (base - low) * db["standard_rate"])
    local = floor100(floor1000(tax) * db["local_corporation_tax_rate"])
    defense = db["defense_surtax"]
    surtax = 0
    if start >= iso_date(defense["from"], "防衛特別法人税の開始日"):
        defense_base = max(0, tax * 12 - defense["annual_deduction"] * months) // 12
        surtax = floor100(floor1000(defense_base) * defense["rate"])
    resident, details = resident_tax(db, capital, basis, employees, tax, months, per_months)
    enterprise, special, business_details = business_tax(db, business, capital, months)
    details.update(business_details, reduced_rate=reduced, reduced_income=low, taxable_income=base)
    taxes = dict(corporate_tax=tax, local_corporation_tax=local, defense_surtax=surtax,
                 corporate_resident_tax=resident, corporate_business_tax=enterprise,
                 special_corporate_business_tax=special)
    return {**db.result(), "months": months, "per_capita_months": per_months,
            "taxes": taxes, "details": details, "total": sum(taxes.values()),
            "notes": notes}
