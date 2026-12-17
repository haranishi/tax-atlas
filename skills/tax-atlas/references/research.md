# 無い値を公式サイトから調べて記録する

## 根拠にしてよいページ

国内は `go.jp`、`lg.jp` の下、`pref.<都道府県>.jp`、`city.<指定都市>.jp`、`metro.tokyo.jp`、協会けんぽなど。
地域型は市・特別区なら `city.<自治体>.<都道府県>.jp`、町なら `town`、村なら `vill` で始まる部分を団体コード表と照合する。
海外は `*.gov`、`gov.uk`、`gob.mx`、`gouv.fr`、`go.kr` など、登録された政府専用のドメインに限る。
`taxatlas resolve US-CA` のように指定すると、[公式サイトの一覧](../data/intl/sources.json)から該当する入口が出る。

ブログ・まとめサイト・AIの要約は根拠にしない。見つからないときは「見つからない」と伝え、
市区町村の税務課の電話番号を案内する。

## 調べるときの注意

- 対象の**年度**がページに書かれているかを見る。古い年度のページが残っていることがある。
- 条例（例規集）があれば、税率は条例で確かめる。
- ページを自分で開いて、数値が原文にあることを確かめる。検索結果の抜粋だけで記録しない。
- 開けないページを何度も取りに行かない。別の公式ページを探すか、窓口を案内する。
- 検索語には地域名と税目だけを使う。利用者の氏名・住所・金額は入れない。

## 何を調べるか

| 記録のキー | 検索の例 | 値の形 |
|---|---|---|
| `national_health_insurance` | ○○市 国民健康保険税 税率 令和8年度 | `../data/jp/local/detail/052108.json` が見本 |
| `property_tax_rate` | ○○市 固定資産税率 | 数値。例 `0.014` |
| `city_planning_tax` | ○○市 都市計画税条例 税率 | `{"rate": 率, "area": "課税される区域"}` |
| `region_grade` | ○○市 生活保護 級地 | 文字列 `"1"`、`"2"`、`"3"` のいずれか |
| `exemption_per_capita` | ○○市 市民税 均等割 非課税 扶養 | `{"per_person": 円, "base": 円, "dependents_add": 円}` |
| `individual_surtax` | ○○県 県民税 超過課税／○○市 市民税 税率 | `{"per_capita": 円, "income_rate": 率}`（標準との差） |
| `corporate_municipal` | ○○市 法人市民税 | `{"per_capita": [均等割9区分の年額], "corporate_rate": 率, "uneven": false}` |
| `offices` | ○○市 税務課／○○県 県税事務所 管轄 | `[{"for": ["市民税"], "name": "市役所税務課", "phone": null}]` |
| `note:<id>` | ○○市 申告時の注意 | 文字列。例 `"受付場所は年度ごとに確認"` |
| `component:<id>` | 海外の税務当局の税率ページ | 税目名と税率・定額・区分表のいずれか。下記参照 |

率は小数で書く（6% は `0.06`）。`individual_surtax` の減税は負の差額で記録する。
例えば `{"per_capita": -200, "income_rate": -0.003}`。標準に足した結果はどちらも0以上とする。
法人の均等割は標準の9区分の順に並べる。`uneven` は不均一課税なら `true`。
窓口の住所と電話は不明なら省くか `null`。行ごとの `source` は同じ記録の `sources` のキーを指定し、省略すれば窓口全体の出典を使う。

## 国と地域の税目を重ねる

海外では `profile --region US-CA` で `US` と `US-CA` の同じ年度の税目と注記を確認する。
別々に加算する税目には別のIDを付ける。同じキーなら使える地域の記録が優先される。
日本の `JP` には `component:<id>` と `note:<id>` だけを記録できる。自治体の値は都道府県や市区町村に記録する。

`component:<id>` には `label` と次のいずれか一つを入れる。例の数値は架空。

- 一律の率は `{"label": "州の税", "rate": 0.02, "currency": "USD"}`
- 定額は `{"label": "定額分", "amount": 10, "currency": "USD"}`
- 超過累進は `{"label": "国の税", "brackets": [[1000, 0.1], [null, 0.2]], "currency": "USD"}`。最後の上限を `null` にする。

`currency` は全税目で同じ通貨を指定するか、全税目で省略する。通貨換算はしない。

## 記録のしかた

```
taxatlas record --region <区域コード> --year <年度> --key <キー> --value '<JSON>' --unit <単位> \
  --status confirmed --url <公式ページのURL> --title "<ページ名>" --quote "<原文の短い抜き書き>"
```

`--unit` は必須。率なら `--unit rate`、円なら `--unit yen`、複合なら `--unit "yen / rate"` と書く。
窓口には `--unit list`、注記には `--unit text` が使える。級地の例は `--value '"3"' --unit 級地`。

| status | 意味 | 概算に使うか |
|---|---|---|
| `confirmed` | 公式ページを開き、原文の数値を確かめた | 使う |
| `user` | 利用者が通知書などを見て伝えた（`--title` に何を見たかを書く） | 使う |
| `secondary` | 公式でない情報 | 使わない |
| `unverified` | 確かめていない | 使わない |

`confirmed`、`secondary`、`unverified` はいずれも `--url` と `--quote` が必要。
引用は原文のまま短くし、数値の公式確認では数字も含める。二次情報と未確認の記録では使える値を上書きしない。
記録は `~/.tax-atlas/records/<区域コード>.json`（`TAX_ATLAS_HOME` で変更）に残り、スキルを更新しても消えない。
記録したら `taxatlas validate` を実行する。
