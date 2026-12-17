# `estimate` の入力

`taxatlas estimate --input 入力.json`（`--input -` で標準入力）。見本は `../examples/`。
日本の金額は円単位の整数。**聞いていない値は決めつけず、利用者に確かめてから入れる。**
必須の欄を省くと、足りない欄の名前を返して止まる。

## 個人事業主（`"type": "individual"`）

必須: `year`（所得の年。2026年分なら 2026）、`region`（1月1日の住所）、`age`、`business`、`salary`、
`deductions`、`family`、`national_pension`、`national_health_insurance`。任意: `business_region`（事業所が別の場合）、
`property_tax`（世帯の固定資産税の年額。国保に資産割がある市町村でだけ使う。省くと資産割は未算入になる）。

| 欄 | 中身 |
|---|---|
| `business.revenue` / `expenses` | 事業の売上と経費（年間） |
| `business.blue_deduction` | 青色申告特別控除。650000 / 550000 / 100000 / 0（白色は 0） |
| `business.category` | 個人事業税の区分。`"1"` `"2"` `"3"` `"3-reduced"`、かからない業種は `"exempt"`、不明は `"unknown"` |
| `business.months` | 事業をした月数（1〜12） |
| `salary` | 給与の収入金額（無ければ 0） |
| `deductions` | `mutual_aid`（iDeCo・小規模企業共済）、`medical_paid`、`medical_reimbursed`、`other_income_tax`、`other_resident_tax`（どれも必須。無ければ 0） |
| `deductions.social_insurance` | 任意。払った社会保険料が分かるときに指定する。指定すると国保と年金の試算の代わりに使う |
| `family.spouse` | 任意。`{"age": 40, "income": 0}`（`income` は合計所得金額） |
| `family.dependents` | `[{"age": 4, "income": 0}]`。同居の老親は `"cohabiting_parent": true`。いなければ `[]` |
| `national_health_insurance` | 国民健康保険に入っていれば `true`（会社の健康保険なら `false`） |
| `national_pension` | 世帯の国民年金を試算するときは `true`。家族ごとの指定は下記を参照 |

給与がある人は、給与にかかる社会保険料を `deductions.social_insurance` に入れる（自動では見積もらない）。
個人事業税の区分は、`profile` の「個人事業税の業種」で確かめる。
国保は75歳以上の人を軽減判定からも除く。後期高齢者医療制度の保険料は含まない。

### 国民年金に含める人を指定する

入力の最上位で `"national_pension": true` としたときだけ、20〜59歳の人を対象に年度の月額で12か月分を計算する。
本人は年齢で判定する。配偶者・扶養親族は、それぞれの `age`、`income` と並べて `national_pension` を指定する。

- 配偶者は第1号被保険者なら `true`、厚生年金に加入している場合などは `false`。所得0で省略すると第1号と仮定する。
  所得がある場合は `family.spouse.national_pension` の指定が必要。
- 扶養親族は `true` の人だけを含める。例えば `{"age": 21, "income": 0, "national_pension": true}`。
  省略した人がいれば、試算に含めていない旨を表示する。

## 法人（`"type": "corporate"`）

必須: `region`（本店・事業所の所在地）、`fiscal_year_start`、`fiscal_year_end`（`"2026-04-01"` の形、12か月以内）、
`capital`（資本金）、`employees`（従業者数）、`taxable_income`（課税所得）、`flags`。

事業税の所得が違う場合は `business_income` も指定する。赤字は負の整数で入力できる。
それぞれの所得が負なら0円として計算し、欠損金の繰越し・繰戻しは扱わない。

均等割の区分には「資本金等の額」と「資本金＋資本準備金」の大きい方を使う。
資本金と異なる場合は `capital_for_per_capita` にその額を指定する。資本金未満の値は入力できない。

`flags` は次の当てはまるものを `true` にする（どれでもなければ `{}`）。`excluded_business` 以外は計算の対象外になる。

| 欄 | 意味 |
|---|---|
| `multiple_offices` | 2つ以上の市区町村に事業所がある |
| `large_parent` | 資本金5億円以上の法人などの完全子会社 |
| `excluded_business` | 適用除外事業者（過去3年の平均所得が15億円超） |
| `cooperative` | 協同組合など |
| `in_liquidation` | 清算中 |
| `group_tax` | グループ通算制度 |

## 海外など（`"type": "generic"`）

`{"type": "generic", "region": "US-CA", "year": 2026, "taxable_income": 25000}`。
先に `record` で `component:<名前>` を記録する（`research.md`）。控除は計算しないので、控除後の金額を入れる。
海外は `resolve US-CA` で公式サイトの入口、`profile --region US-CA` で国と地域の記録を確認できる。
合算する税目はすべて同じ通貨を指定するか、すべて省略する。
