# 設計: 計算の手順

税率・金額は `data/` から読む（キー名は実ファイルが正本）。金額は整数の円、率は `Decimal`。
`floor100` は100円未満切捨て、`floor1000` は1,000円未満切捨て。使うのは `confirmed` と `user` の値だけ。

## 個人（`type: individual`）
入力: `year, region, business_region?, age,
business{revenue,expenses,blue_deduction,category("1"|"2"|"3"|"3-reduced"|"exempt"|"unknown"),months},
salary, deductions{social_insurance?,mutual_aid,medical_paid,medical_reimbursed,other_income_tax,other_resident_tax},
family{spouse?{age,income,national_pension?},dependents[{age,income,cohabiting_parent?,national_pension?}]},
national_health_insurance(bool), national_pension(bool)`。
`income` は合計所得金額。数値の負・区分外の青色控除は使い方の誤り（終了2）。
1. 事業: `profit = 売上−経費`、`blue = min(青色控除, max(0,profit))`、`事業所得 = profit−blue`。
   給与所得は `salary_income` の表（quarter_bands は `A = floor(収入/4000)*1000` に倍率と加減）。
   給与が850万円超なら所得金額調整控除は未対応と注記。合計所得 = max(0, 事業所得+給与所得)。
2. 社会保険料は指定額を優先する。指定がなければ試算を依頼された国民年金と国保を足す。給与分の未計上は明記する。
   国民年金は月額×12。対象は20〜59歳の本人と、個別に true を指定した配偶者・扶養親族。
   配偶者の指定がなく所得0なら第1号と仮定し、所得があれば指定を求める（終了2）。扶養親族の省略は除外と注記する。
3. 医療費控除 = min(cap, max(0, 支払−補填 − min(floor, int(合計所得×floor_rate))))。5%の額で円未満を切り捨てる。
4. 所得税: 基礎控除（表）、配偶者（本人1,000万円以下。所得が dependent_income_limit 以下なら控除、70歳以上は
   老人の列／超えて133万円以下なら `spouse_special`）、扶養（16歳未満0、19〜22特定、70歳以上老人、同居老親）、
   19〜22歳で上限超〜123万円は `specific_relative`。課税所得 floor1000 → 速算表 → 復興税（1円未満切捨て）→ floor100。
5. 住民税: 基礎・配偶者・扶養は住民税の表（配偶者特別・特定親族は `resident_*`、所得の上限は
   `resident_dependent_income_limit`）。道府県分と市町村分を別に: 課税所得×(標準税率+上乗せ) − 調整控除 → floor100。
   指定都市は配分が変わる。調整控除は合計所得2,500万円以下: 差額D = 基礎+扶養+配偶者（扶養の上限内のみ）。
   課税所得200万円以下は min(D,課税所得)、超は max(D−(課税所得−200万), floor) に率。
   均等割 = 道府県(標準+上乗せ) + 市町村(標準+上乗せ) + 森林環境税。上乗せの表に無ければ標準として「要確認」。
   非課税: n = 同一生計配偶者 + 16歳未満 + 控除対象扶養。合計所得 ≤ per_person×(n+1)+base+(n>0なら加算) なら
   均等割と森林環境税も0。自治体の額を優先し、なければ級地の倍率を per_person と dependents_add だけに掛ける
   （地方税法施行令47条の3）。級地も不明なら1級地と仮定する。所得割には `exemption_income_levy` を使う。
   18歳未満で合計所得が `exemption_special_persons_limit` 以下なら両割と森林環境税を免除する。
   障害者・寡婦・ひとり親の非課税判定には対応しない。
6. 個人事業税は事業主控除×months/12 を千円単位で切り上げ、floor1000(max(0, profit − 控除)) × 率 → floor100。
   `exempt` は0、`unknown` は不足。
7. 国保は本人・配偶者・扶養親族から75歳以上（後期高齢者医療制度）を除く。軽減の人数と所得も同じ範囲とする。
   区分ごと: 所得割 = Σ max(0,所得−income_deduction)×率（care は年齢内だけ）、均等割は人数分、平等割は世帯に1つ。
   child は18歳未満の均等割0・18歳以上は per_adult_extra を足す。6歳未満は preschool 軽減。
   軽減: 世帯の合計所得 ≤ base + per_member×加入者数 + per_extra_earner×max(0,給与者数−1) の率を均等割と平等割に適用
   （給与者 = 給与収入55万円超の本人）。18歳以上の加算にも同じ軽減がかかる。区分ごとに min(cap, 合計) → floor100。
   本人以外に所得があれば給与所得者数の仮定を示す。国保の料率がなければ不足に挙げ、税額への影響を明記する。
8. 税目別の内訳・使った値と出典・合計・手取りを示す。不足があるときは未算入分を引く前の手取りと明記する。
   消費税は含めない。別の市区町村に事業所があれば、その均等割も含めない旨を伝える。

## 法人（`type: corporate`）
入力: `region, fiscal_year_start, fiscal_year_end, capital, capital_for_per_capita?, employees, taxable_income,
business_income?, flags{multiple_offices,large_parent,excluded_business,cooperative,in_liquidation,group_tax}`。
対応外（終了4と理由）: 上記 excluded_business 以外の flags、資本金0以下または1億円超、12か月超の事業年度。
月数: 按分用は端数を1月に切り上げ。均等割用は端数切捨て（1月未満は1月）。
適用: 国の率は開始日、地方の率は終了日が年度内のもの。範囲外は終了4（`--allow-year-fallback` で警告して使う）。
赤字は法人税・事業税それぞれの所得を0として扱う。欠損金の繰越し・繰戻しは計算しない。
均等割の区分には資本金等の額と資本金＋資本準備金の大きい方を使い、資本金未満の入力は終了2とする。
1. 法人税基本通達16-4-1 に従い、軽減枠は floor1000(800万×m/12)。枠の切捨額が所得の切捨額を超えたら千円を足す。
   floor1000(所得) のうち枠内は軽減率（所得が10億円×m/12超は high、excluded_business は excluded_rate）、
   超過分は標準税率。合計に一度だけ floor100 を適用する。
2. 地方法人税 = floor100(floor1000(法人税額)×率)。
3. 防衛特別法人税 = 開始日が from 以後なら floor100(floor1000(法人税額−500万×m/12)×率)、負は0。
4. 均等割: 道府県 = 標準の区分額×(`tiers` の資本金が over を超える最初の倍率)+flat_add、市町村 = 一覧の
   9区分（`corporate_per_capita_muni` の順）。それぞれ floor100(年額×月数/12)。
5. 法人税割: floor1000(法人税額)×率 → floor100。軽減は capital と floor1000(法人税額) の年換算額で判定
   （corporate_tax_max が無ければ資本金だけ。山梨は資本金1億円ちょうどで従業者300人超なら対象外）。
   市町村が uneven なら一覧の率で計算し、標準税率の下限も示す。
6. 法人事業税は第6号様式記載の手引に従う。丸める前の所得を400万×m/12、800万×m/12 の境で分ける。
   段階ごとに floor100(floor1000(その段階の所得)×率) を求めて足す。境の額は丸めない。
   超過税率の `standard_if` には資本金と floor1000(事業所得) の年換算額を使う。
7. 特別法人事業税も同じ手順で標準税率の所得割を求め、合計に率を掛けて floor100 とする。
8. 東京23区は法人税割に `special_ward` を使う。都民税均等割は道府県分と特別区分の年額を足してから月割し、
   一度だけ floor100 を適用する。市区町村分は両方とも0。

## 汎用（`type: generic`・海外など）
入力: `region("US-CA"など), year, taxable_income`。利用者の記録 `component:<id>` を国→地域の順に集め、
`brackets[[上限,率]]`（超過累進。最後の上限は null）・`rate`・`amount` だけで計算し、合計を出す。
合計は丸める前の額から求め、表示は小数2桁。控除は計算しない。使える記録がない場合と、
通貨が異なる場合（指定と省略の混在を含む）は終了4。
