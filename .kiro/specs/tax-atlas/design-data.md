# 設計: データの形と命令

`design.md` の補足。計算の手順は `design-calc.md`。

## ファイル（`skills/tax-atlas/data/`。作成済み。実装はここを正本として読む）
- `jp/codes.json`（都道府県・市区町村（23区は special_ward、指定都市は designated）・行政区）
- `jp/national/income-2026.json`・`corporate-2026.json`・`insurance-2026.json`
- `jp/local/standard-fy2026.json`・`prefectures-fy2026.json`・`individual-surtax-fy2026.json`・
  `municipal-corporate-fy2026.json`（`rows[code] = [均等割9区分, 法人税割, 不均一]`、`special_wards`）
- `jp/local/detail/<code>.json`（国保・都市計画税・非課税の額・窓口）
- `jp/procedures.json`・`jp/expense-rules.json`・`intl/sources.json`（各国の公式の入口。値は持たない）

## 全国の一覧表（`tools/build_national_data.py` で作る。収集した原本は `.work/`、リポジトリに入れない）
- `jp/local/city-planning-fy2024.json`: `rows[code]=率`、`changes[code]=[率,出典id,年度,抜き書き]`（表より後の改定と誤記の上書き）。
  総務省の令和7年度の表は行がずれているため使わない。町村の課税標準額が1兆円を超えたら作成を止める。
- `jp/local/fixed-asset-fy2026.json`: `rows[code]=[率,出典id,一覧の年度,抜き書き]`。無い市区町村は標準税率で「要確認」。
- `jp/local/nhi-fy2026.json`: `rows[code]=[出典id,年度,医療,支援金,介護,子ども,抜き書き]`。区分は
  `[所得割,資産割,均等割,平等割,限度額]`。子どもは均等割の次に18歳以上の加算が入る。
- `jp/grades.json`、`jp/offices/tax-offices.json`・`pref-offices.json`・`municipal.json`（担当課の電話と公式サイト）。
- 都道府県と市区町村のページの抜き書きは、数字と税の見出し語と団体名だけにする（例規集の条文はそのまま）。
  robots.txt が自動の取得を断るページは出典にしない（作成ツールの `ROBOTS_BLOCKED`）。
- 一覧の `caveats[code]` は確認項目に出す。`unverified` の行は「未確認」とし、概算に使わない。
  原本を取れず検索サービスの抜粋だけを保存した行が `unverified`。
- 限度額や料率を別の資料・別の市の資料から取った行は、注記でその資料を示す。
- 行の出典のサイトが別の都道府県のものなら、作成と `validate` で止める（同じ名前の町の取り違え）。
- 重なる値は `jp/local/detail/<code>.json`、利用者の記録の順に優先する。

## 共通の形
`{schema:"tax-atlas/1", jurisdiction, applies{kind,...}, sources{id:{url,title,checked_at}}, status?, source?,
values{key:{value,unit,status?,source?,quote}}}`。値に無い status/source はファイル直下を使う。
小数は `json.load(parse_float=Decimal)`。区域コードは `JP`／`JP-05`／`JP-052108`、海外は ISO 3166-2。

## 利用者の記録
`$TAX_ATLAS_HOME`（既定 `~/.tax-atlas`）の `records/<区域コード>.json`。同じ形で `values` のキーは
`property_tax_rate`・`city_planning_tax`・`region_grade`・`exemption_per_capita`・`national_health_insurance`・
`offices`・`individual_surtax`・`corporate_municipal`・`component:<id>`・`note:<id>`。
新規の保存先と records は0700で作る。国（JP）に記録できるのは `component:<id>` と `note:<id>`。
同じ年度なら国から地域の順に重ねる。値が違えば警告し、使える記録を優先する。
二次情報・未確認の記録は使える値を上書きしない。ほかに値がないときは一覧にだけ示す。
住民税の上乗せに使える値がないときは標準税率を使い、確認項目に挙げる。
値の形は同梱の同じキーと同じ。`individual_surtax` は `{per_capita,income_rate}`、`corporate_municipal` は
`{per_capita[9個],corporate_rate,uneven}`、`component:<id>` は `{label,currency?}` と `brackets`・`rate`・`amount`
のどれか1つ。住民税の差額は減税も認め、均等割・所得割とも標準に足した結果が負にならないかを調べる。
指定都市を含む道府県の差額は、通常と指定都市の両方の配分で確かめる。
`offices` は `[{for[],name,address?,phone?,source?}]`。各行の source は同じ文書の sources を引き、
項目と同じ確度で検査する。窓口ごとに出典番号を示し、指定のない行には項目の出典を使う。
経費の独自ルールは `expense-rules.json`（同じ `rules` の形。同梱より先に照合）。

## 年度
- 個人の `year` は所得の年 Y。住民税は Y+1 年度に課税される。翌年度の値を収録していない項目は Y 年度の値で計算し、警告する。
- 上乗せの一覧では `next{year,value,quote,source?}` と `ends`（最終年度）を任意とする。
  next.year が Y+1 以下なら値・引用・表示年度を切り替える。出典は指定がある場合だけ替える。
  切り替えずに ends を過ぎる場合は現行額とし、名称・終了年度・確認する年度を一覧と概算の両方に出す。
- 法人は国の率が開始日、地方の率が終了日。範囲外は終了4。`--allow-year-fallback` で警告して使う。

## 命令（`python3 scripts/taxatlas.py …`。既定は日本語の文章、`--json` で構造化）
- `resolve <住所や地名>` … 区域の階層。複数候補は一覧で終了3、無ければ終了3。
  「ヶ/ケ」「郡名」「東京23区」「指定都市の区」を扱う。市名を優先し、余市郡・高市郡・山県郡も認識する。
- `profile --region X --type individual|corporate [--year 2026]` … 税目・率や額・出典と確度・申告先・期限・
  書類・「確認が必要な項目」。
- 海外は大文字の ISO 3166-1・3166-2 コードで resolve と profile を使える。該当する国・地域の公式サイトを案内する。
  profile は種別を省略できる。国と地域の税目・注記に出典を付け、記録がなければ record を案内して終了0。
- `estimate --input <file|-> [--allow-year-fallback]` … `design-calc.md`。
- `expenses --input a.csv --output b.csv [--date-col --desc-col --amount-col --encoding --force]`
  UTF-8/CP932。列名は自動判定。入金だけの行は除外として件数を出す。出力は BOM 付き UTF-8、
  `=+-@` で始まる文字列は先頭に `'`。出金の負数は返金・取消として負のまま出し、合計から差し引く。
  バイト数の上限を守り、同一フォルダの一時ファイル（0600・排他作成）で書き込み後に件数と合計を照合する。
  不一致なら終了1。失敗時は一時ファイルを消す。入力と同一のファイル、出力自体のリンク、許可のない上書きを拒み、
  照合後に os.replace で置き換える。親フォルダのリンクは許容する。
  10万円以上は固定資産の確認、少額特例の上限は取得日で変える。
- `record --region C --year N --key K --value <JSON> --unit U --status S [--url --title --quote]`
- `validate` … 形・出典・公式ドメイン・47都道府県・全市区町村の行・率が法定の範囲内。

終了コード: 0 成功／1 検査で不合格／2 使い方の誤り／3 地域が決められない／4 値が足りない・対応外。
日本語表示や JSON への変換も含め、予期しない例外には内部情報を伏せた短い日本語を返す（終了1）。

## 記録で拒否するもの
`confirmed` で公式でないドメイン・引用なし・数値なのに引用に数字が無い、`http(s)` 以外、ユーザー情報付きURL、
ASCII でないホスト名、未知のキーや形の違う値。`user` は URL なしでよいが title が必要。

公式ドメインの検査は `confirmed` の値が使う出典にかける（`intl/sources.json` は入口の一覧で対象外）。
ホスト名は小文字で比較する。国内は `go.jp`・`lg.jp` の下、`pref.<都道府県>.jp`、`city.<指定都市>.jp`、
`metro.tokyo.jp`、`kyoukaikenpo.or.jp` を認める。都道府県型JPドメインは一般の人も取得できるため、
`city|town|vill.<自治体>.<都道府県>.jp` は団体コード表の所在地と種別（特別区は city）も照合する。
読みは kana から市区町村の接尾辞を取り、ヘボン式にする。拗音・促音（っちは tch）を扱い、
おう・うう・おおの長音の有無、b・m・p の前の n と m の両方を認める。
海外は列挙した政府専用のドメインと `*.gov`（gov 単独を除く）に限る。従来の `gouv.fr`・
`go.kr`・`govt.nz`・`gc.ca`・`canada.ca`・`europa.eu`・`admin.ch`・`bund.de`・`destatis.de`・`bzst.de`・
`bundesfinanzministerium.de`・`gesetze-im-internet.de`・`state.<州>.us` の下。
