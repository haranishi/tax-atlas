"""入力種別に応じた概算。"""
from decimal import Decimal, ROUND_HALF_UP

from .catalog import regional_records
from .common import MAX_AMOUNT, USABLE, AtlasError, fields, number, require, year
from .regions import region_code


def estimate(data, allow=False):
    require(isinstance(data, dict), "概算入力は JSON オブジェクトにしてください。")
    kind = data.get("type")
    if kind == "corporate":
        from .corporate import corporate
        return corporate(data, allow)
    if kind == "individual":
        from .individual import individual
        return individual(data)
    if kind == "generic":
        return generic(data)
    raise AtlasError("type は individual・corporate・generic のいずれかです。")


def component_tax(income, value):
    if "amount" in value:
        return Decimal(value["amount"])
    if "rate" in value:
        return income * value["rate"]
    lower = total = Decimal(0)
    for upper, rate in value["brackets"]:
        stop = income if upper is None else min(income, upper)
        total += (stop - lower) * rate
        if stop == income:
            break
        lower = stop
    return total


def generic(data):
    fields(data, "汎用の入力", ["type", "region", "year", "taxable_income"])
    period = year(data["year"])
    income = number(data["taxable_income"], "課税所得", high=MAX_AMOUNT)
    region = region_code(data["region"])
    warnings = []
    entries = regional_records(region, period, warnings)
    used = {k: v for k, v in entries.items() if k.startswith("component:") and v["status"] in USABLE}
    if not used:
        raise AtlasError("指定年度に使える税目の記録がありません。", 4, warnings=warnings)
    currencies = {v["value"].get("currency") for v in used.values()}
    require(len(currencies) == 1, "通貨が異なる税目や、通貨の指定と省略が混在した税目は合算できません。", 4)
    taxes = {k: component_tax(income, entry["value"]) for k, entry in used.items()}
    cents = Decimal("0.01")
    return {"type": "generic", "region": region, "year": period, "currency": next(iter(currencies), None),
            "taxes": {k: v.quantize(cents, ROUND_HALF_UP) for k, v in taxes.items()},
            "total": sum(taxes.values()).quantize(cents, ROUND_HALF_UP), "taxable_income": income,
            "used": used, "warnings": warnings, "missing": [],
            "notes": ["記録のある税目だけを計算しました。控除は計算していません。合計は丸める前の額から求めています。"]}
