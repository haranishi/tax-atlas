# Requirements Document

## Introduction
tax-atlas は、拠点の住所によって変わる税金を、AIコーディングエージェントに調べさせるためのスキル。
「秋田県由利本荘市の会社が申告に何を使うか」に、税率・申告先・期限・そろえる書類を出典つきで返し、
経費の整理と税額の概算を手伝う。利用者は自分の申告のために使う人（個人事業主・小さな会社の経営者）。

## Boundary Context
- **In scope**: 地域の特定、地域の税の一覧表（出典つき）、個人事業主と中小法人の概算、経費の整理、
  無いデータを公式サイトから調べて記録する手順、日本以外の地域を同じ形式で追加できること。
- **Out of scope**: 申告書の作成・提出（e-Tax/eLTAX 送信）、税務代理、他人の税務相談、記帳ソフトの置き換え、
  給与計算、日本以外の全世界の税率を事前に収録すること。
  日本の市区町村の値は Requirement 8 で全国を収録する（2026-12-17 に追加）。
- **Adjacent expectations**: 調査（Web検索・ページ閲覧）はエージェント側の機能を使う。スキルのプログラムは通信しない。

## Requirements

### Requirement 1: 地域の特定
**Objective:** As a 利用者, I want 住所や地名から行政区域を特定したい, so that 正しい地域の税率が使われる
#### Acceptance Criteria
1. When 利用者が都道府県と市区町村を含む文字列を与える, the system shall 全国地方公共団体コードと区域の階層（国・都道府県・市区町村）を返す。
2. If 名前が複数の自治体に当たる（例: 府中市・伊達市）, then the system shall 候補をすべて示して確定を求め、勝手に選ばない。
3. If 一致が無い, then the system shall 無いことを返し、推測した地域を使わない。

### Requirement 2: 地域の税の一覧（申告に必要なデータ）
**Objective:** As a 会社や個人事業の経営者, I want その地域で払う税と手続きの一覧, so that 何を調べ何をそろえるかが分かる
#### Acceptance Criteria
1. When 地域・事業形態（個人/法人）・年度を与える, the system shall 適用される税ごとに、税率や税額、申告先、期限、そろえる書類を表にする。
2. The system shall すべての数値に、根拠URL・対象年度・確認日・確度（公式で確認／二次情報／未確認）を付ける。
3. While 地域固有のデータが無い項目がある, the system shall 標準税率を使うことを明記し「確認が必要な項目」に挙げる。
4. If 指定年度とデータの年度が違う, then the system shall 別の年度の値を黙って使わず、警告を出す。

### Requirement 3: 税額の概算
**Objective:** As a 利用者, I want 売上と経費から税と社会保険の概算を知りたい, so that 年内の判断と資金の準備ができる
#### Acceptance Criteria
1. When 個人事業主の所得と控除を与える, the system shall 所得税・住民税・個人事業税・国民健康保険（料率がある地域）・国民年金を内訳つきで返す。
2. When 中小法人の所得・資本金・従業者数を与える, the system shall 法人税・地方法人税・防衛特別法人税・法人住民税・法人事業税・特別法人事業税を内訳つきで返す。
3. The system shall 端数処理を税目ごとの決まりに沿って行い、どの値を使ったかを出力に残す。
4. If 対応していない条件（分割法人・外形標準課税など）が入力に含まれる, then the system shall 計算せず理由を示す。
5. The system shall 出力の冒頭に「概算であり申告の代わりではない」と明記する。

### Requirement 4: 経費の整理
**Objective:** As a 利用者, I want 明細を渡して経費の候補を整理したい, so that 申告の準備が早くなる
#### Acceptance Criteria
1. When 取引明細（日付・内容・金額）を与える, the system shall 勘定科目の候補・事業割合・消費税の扱い・確認点を付けた一覧を作る。
2. If 取得価額が資産計上の基準額以上の項目がある, then the system shall 償却の扱いの確認を促す。
3. The system shall 元の明細を書き換えず、別ファイルに出力する。
4. The system shall 合計と件数を元の明細と照合し、合わなければ出力を失敗にする。

### Requirement 5: 無い地域を調べて使えるようにする
**Objective:** As a 利用者, I want データが無い地域でも使いたい, so that どこに拠点があっても同じ手順で進められる
#### Acceptance Criteria
1. The skill shall 公式サイト（政府・自治体・公的機関のドメイン）だけを根拠にする調査手順を持つ。
2. When 調べた値を記録する, the system shall URL・引用・対象年度・確認日が欠けた値と、公式でないドメインを根拠にした「公式で確認」を拒否する。
3. The system shall 利用者が調べた値を、スキル本体とは別の場所に保存し、更新で消さない。
4. The system shall 日本以外の地域も国コードと行政区域コードで同じ形式に記録できる。
5. When 記録した区分表がある地域の課税所得を与える, the system shall 記録した値だけで税額を計算し、控除は計算していないことを示す。

### Requirement 6: どのエージェントでも使える
**Objective:** As a 利用者, I want Claude Code / Codex / Antigravity / Grok で使いたい, so that 道具を選ばず使える
#### Acceptance Criteria
1. The repository shall 1つのスキル本体（SKILL.md とスクリプトとデータ）を、4つのエージェントに入れる手順を持つ。
2. The scripts shall Python の標準ライブラリだけで動き、通信しない。

### Requirement 7: 法律と安全
**Objective:** As a 公開者, I want 法律と利用者の情報を守りたい, so that 安心して公開できる
#### Acceptance Criteria
1. The system shall 税理士の独占業務（税務代理・税務書類の作成・税務相談）の代わりではないことと、自分や自社の申告のための道具であることを、README・SKILL.md・出力に記す。
2. The system shall 他人の税務を引き受ける依頼には対応しない手順を SKILL.md に持つ。
3. The repository shall 利用者の明細や個人情報を含まず、例は架空のデータだけにする。
4. The repository shall 同梱データの出典と利用条件を一覧にする。
5. The repository shall 都道府県と市区町村のページの説明文を収録せず、根拠は数字と税の見出し語の抜き出しか条例の条文にする。
6. The repository shall robots.txt で自動の取得を断っているページを、同梱データの出典にしない。

### Requirement 8: 全国の市区町村の値
**Objective:** As a 全国どこかに拠点がある利用者, I want 自分の市区町村の値が最初から入っている, so that 毎回調べ直さずに済む
#### Acceptance Criteria
1. The repository shall 全1,741市区町村について、国民健康保険の料率、都市計画税の税率、固定資産税の税率、
   生活保護の級地、税務署の管轄、県税事務所の管轄、市区町村の税の担当課を、公式資料の出典つきで収録する。
   公式の一覧が無くて収録できない項目は、未収録と分かるようにする。
2. While 収録できていない値がある, the system shall 未収録と示し、公式サイトで調べて記録する手順を案内する。
3. When 収録した値の年度が指定年度と違う, the system shall その年度を示して警告する。
4. When 資産割のある市町村で国保を試算し世帯の固定資産税額が与えられる, the system shall 資産割を計算する。
   与えられなければ資産割は未算入と示す。
5. The repository shall 原本から値を作り直す変換プログラムと、項目ごとの収録件数を持つ。
