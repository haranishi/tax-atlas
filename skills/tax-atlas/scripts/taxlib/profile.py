"""事業形態ごとの税目と手続き。各値に適用期間と根拠を残す。"""
from .catalog import Catalog, regional_records
from .common import USABLE, bundled, require
from .regions import foreign_code, resolve
from .sources import evidence

INDIVIDUAL = {
    "brackets": "所得税の速算表", "reconstruction_rate": "復興特別所得税率", "basic_deduction": "所得税の基礎控除",
    "salary_income": "給与所得の計算", "dependent_income_limit": "扶養の所得上限",
    "dependent_deduction": "所得税の扶養控除", "spouse_deduction": "所得税の配偶者控除",
    "spouse_special": "所得税の配偶者特別控除", "specific_relative": "所得税の特定親族特別控除",
    "blue_deduction_options": "青色申告特別控除", "medical_deduction": "医療費控除",
    "resident_income_rate": "住民税の所得割（標準税率）", "resident_per_capita": "住民税の均等割（標準額）",
    "pref_individual_surtax": "道府県民税の標準との差", "muni_individual_surtax": "市区町村民税の標準との差",
    "forest_environment_tax": "森林環境税", "resident_basic_deduction": "住民税の基礎控除",
    "resident_dependent_income_limit": "住民税の扶養の所得上限", "resident_dependent_deduction": "住民税の扶養控除",
    "resident_spouse_deduction": "住民税の配偶者控除", "resident_spouse_special": "住民税の配偶者特別控除",
    "resident_specific_relative": "住民税の特定親族特別控除", "adjustment_deduction": "住民税の調整控除",
    "exemption_income_levy": "所得割の非課税限度額", "exemption_per_capita": "均等割の非課税限度額",
    "region_grade": "級地", "exemption_special_persons_limit": "障害者等の非課税限度額",
    "business_tax_deduction": "個人事業税の事業主控除", "business_tax_rates": "個人事業税率",
    "business_categories": "個人事業税の業種", "national_health_insurance": "国民健康保険",
    "national_pension_monthly": "国民年金の月額",
}
CORPORATE = {
    "standard_rate": "法人税の標準税率", "sme_capital_max": "中小法人の資本金上限", "reduced_band": "軽減対象の年所得上限",
    "reduced_rate": "法人税の軽減税率", "high_income_threshold": "高所得の判定基準",
    "reduced_rate_high_income": "高所得の場合の軽減税率", "excluded_rate": "適用除外事業者の税率",
    "local_corporation_tax_rate": "地方法人税率", "defense_surtax": "防衛特別法人税",
    "corporate_levy_rate": "法人税割の標準税率と上限", "corporate_per_capita_pref": "道府県民税の均等割（標準額）",
    "corporate_per_capita_muni": "市町村民税の均等割（標準額）", "corporate_prefecture": "法人の道府県民税・事業税",
    "corporate_municipal": "法人の市町村民税", "corporate_business_tax": "法人事業税の標準税率",
    "special_corporate_business_tax": "特別法人事業税率",
}
BOTH = {
    "property_tax": "固定資産税の標準税率と免税点", "property_tax_rate": "固定資産税率（市区町村）",
    "city_planning_tax": "都市計画税", "city_planning_tax_limit": "都市計画税率の上限",
    "health_insurance_rate": "協会けんぽの保険料率（労使合計）", "nursing_care_rate": "介護保険料率（労使合計）",
    "child_support_rate": "子ども・子育て支援金率（労使合計）", "offices": "窓口",
}
LABELS = {**INDIVIDUAL, **CORPORATE, **BOTH}


def profile(region, kind, year):
    if foreign_code(region):
        resolved = resolve(region)
        warnings = [resolved["message"]]
        values = regional_records(region, year, warnings)
        checks = []
        if not values:
            checks.append("指定年度の記録がありません。公式情報を確認し、record で税目や注記を記録してください。")
        return dict(region=region, year=year, type=kind or "generic", values=values, procedures=[],
                    sources=resolved["sources"], warnings=warnings, checks=checks)
    require(kind, "日本の地域は --type individual または --type corporate を指定してください。")
    db = Catalog(region, kind, year)
    doc = bundled("jp/procedures.json")
    procedures = [{**row, **evidence(doc, row)} for row in doc["items"] if row["applies_to"] in (kind, "both")]
    labels = INDIVIDUAL if kind == "individual" else CORPORATE
    keys = [*labels, *BOTH, *(k for k in db.values if k.startswith("note:"))]
    values = {}
    for key in keys:
        if key not in db.values:
            if key not in ("pref_individual_surtax", "muni_individual_surtax", "region_grade"):
                how = ("市区町村の公式サイトで確かめ、record で記録できます。"
                       if key in ("national_health_insurance", "city_planning_tax", "offices") else "")
                db.checks.append(f"{LABELS[key]}のデータがありません。{how}")
            continue
        entry = db.values[key]
        if key == "health_insurance_rate":
            entry = dict(entry, value=entry["value"][db.pref])
        values[key] = entry
        db.surface(entry)
        if entry["status"] not in USABLE:
            db.checks.append(f"{LABELS.get(key, key)}は確度が不足しているため概算には使えません。")
    if not db.city:
        db.checks.append("市区町村を指定して、地域固有の額と窓口を確認してください。")
    if values["property_tax_rate"].get("fallback"):
        db.checks.append("固定資産税は標準税率です。対象の市区町村の税率を確認してください。")
    if kind == "corporate":
        if db.city.get("special_ward"):
            db.checks.append("東京23区の法人税割は都にまとめて納めます。特別区の均等割も確認してください。")
        elif "corporate_municipal" in values and values["corporate_municipal"]["value"]["uneven"]:
            db.checks.append("法人市町村民税は不均一課税です。軽減の対象になるか確認してください。")
    result = db.result()
    result.pop("used")
    return dict(result, values=values, procedures=procedures)
