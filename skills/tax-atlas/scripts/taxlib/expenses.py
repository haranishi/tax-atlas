"""明細の読込みと照合。一時ファイルを検査してから指定先に移す。"""
import csv
import io
import os
import re
import tempfile
import unicodedata
from datetime import date
from pathlib import Path

from .common import (AtlasError, MAX_AMOUNT, array, bundled, fields, home, iso_date,
                     number, read_json, require, string)

MAX_CSV = 16 * 1024 * 1024
HEADER = ["日付", "内容", "金額", "勘定科目候補", "事業割合", "税区分", "確認点"]
DATES = ("日付", "取引日", "利用日", "ご利用日", "年月日", "取引年月日", "利用年月日", "決済日", "date")
DESCS = ("内容", "摘要", "取引内容", "明細", "ご利用先など", "ご利用先", "利用先", "利用店名", "支払先", "店名", "品名",
         "加盟店名", "ご利用店名", "利用店名・商品名", "description")
AMOUNTS = ("出金額", "出金金額", "お支払金額", "出金", "支出", "支出金額", "支払額", "支払金額", "ご利用金額", "利用金額",
           "利用額", "金額", "amount")
DEPOSITS = ("入金額", "入金金額", "お預り金額", "入金", "収入", "収入金額")


def normalize(value):
    return unicodedata.normalize("NFKC", value).strip().casefold()


def read_csv(path, encoding):
    require(path.is_file(), "明細の CSV ファイルを指定してください。")
    with path.open("rb") as f:
        raw = f.read(MAX_CSV + 1)
    require(len(raw) <= MAX_CSV, "明細が大きすぎます。16 MiB 以下に分けてください。")
    names = ("utf-8-sig", "cp932")
    if encoding is not None:
        label = encoding.lower().replace("_", "-")
        if label in ("utf-8", "utf8", "utf-8-sig", "utf8-sig"):
            names = ("utf-8-sig",)
        elif label in ("cp932", "shift-jis", "sjis"):
            names = ("cp932",)
        else:
            raise AtlasError("--encoding は UTF-8 または CP932 を指定してください。")
    for name in names:
        try:
            text = raw.decode(name)
            require("\0" not in text, "明細に使用できない文字があります。")
            return csv.reader(io.StringIO(text, newline=""), strict=True)
        except UnicodeDecodeError:
            continue
    raise AtlasError("明細の文字コードを確認してください。UTF-8 または CP932 に対応しています。")


def columns(header, args):
    names = [normalize(v).removesuffix("(円)") for v in header]
    hint = "日付・内容・金額の列を確認し、--date-col、--desc-col、--amount-col に列名を指定してください。"

    def find(override, choices):
        for candidate in ([normalize(override).removesuffix("(円)")] if override is not None else choices):
            if candidate in names:
                require(names.count(candidate) == 1, "同じ列名が複数あります。" + hint)
                return names.index(candidate)
        return None

    indexes = [find(args.date_col, DATES), find(args.desc_col, DESCS), find(args.amount_col, AMOUNTS)]
    require(None not in indexes and len(set(indexes)) == 3, hint)
    deposit = find(None, DEPOSITS)
    require(deposit not in indexes, "入金列を出金に指定できません。" + hint)
    return (*indexes, deposit)


def yen(text, line, *, debit=False):
    token = normalize(text).removesuffix("円").strip()
    negative = False
    if debit:
        if token.startswith("(") and token.endswith(")"):
            negative = True
            token = token[1:-1].strip()
        else:
            sign = re.match(r"¥?[-−▲△]", token)
            if sign:
                negative = True
                token = token[sign.end():].strip()
                require(not (sign.group().startswith("¥") and token.startswith("¥")),
                        f"{line}行目の金額の通貨記号が重複しています。")
    token = token.removeprefix("¥").strip()
    require(len(token) <= 24 and re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)", token),
            f"{line}行目の金額は円単位の整数で指定してください。負の値は出金の返金・取消にだけ使えます。")
    amount = int(token.replace(",", ""))
    require(amount <= MAX_AMOUNT, f"{line}行目の金額が大きすぎます。")
    return -amount if negative else amount


def purchase_date(text, line):
    match = re.fullmatch(r"([0-9]{4})[-/]([0-9]{1,2})[-/]([0-9]{1,2})", normalize(text))
    if match:
        try:
            return date(*map(int, match.groups()))
        except ValueError:
            pass
    raise AtlasError(f"{line}行目の日付を確認してください。例 2026-04-01")


def check_rules(rules):
    for rule in array(rules, "経費ルール"):
        fields(rule, "経費ルール", ["keywords", "category", "tax", "ratio"], ["note"])
        for word in array(rule["keywords"], "照合語", 1):
            string(word, "照合語", 256)
        for name in ("category", "tax", "note"):
            if name in rule:
                string(rule[name], name)
        if rule["ratio"] is not None:
            number(rule["ratio"], "事業割合")
    return rules


def user_rules():
    path = home() / "expense-rules.json"
    if not path.exists():
        return []
    try:
        require(path.is_file() and not path.is_symlink(), "通常のファイルを指定してください。")
        doc = read_json(path)
        require(isinstance(doc, dict), "rules を含むオブジェクトが必要です。")
        return check_rules(doc.get("rules"))
    except AtlasError as exc:
        raise AtlasError(f"独自の経費ルールを確認してください。{exc}", 1) from None
    except (OSError, UnicodeError):
        raise AtlasError("独自の経費ルールが読めません。", 1) from None


def asset_notes(amount, when, limits):
    if amount < limits["immediate_under"]:
        return []
    notes = ["固定資産への計上と減価償却を確認"]
    if amount < limits["pooled_under"]:
        notes.append("一括償却資産の候補")
    if when > iso_date(limits["sme_special_until"], "特例終了日"):
        notes.append("収録した少額特例の期間外。取得日の制度を確認")
    else:
        before = when < iso_date(limits["sme_special_from"], "特例開始日")
        cap = limits["sme_special_under_before" if before else "sme_special_under"]
        if amount < cap:
            notes.append(f"少額特例の候補（{limits['sme_special_requires']}、取得額{cap:,}円未満、年{limits['sme_special_annual']:,}円まで）")
        else:
            notes.append(f"少額特例の範囲外（取得額{cap:,}円未満が対象）")
    return notes


def safe_cell(text):
    if isinstance(text, str) and normalize(text).lstrip("\ufeff \t\r\n").startswith(("=", "+", "-", "@")):
        return "'" + text
    return text


def classify(description, rules):
    target = normalize(description)
    for rule in rules:
        if any(normalize(keyword) in target for keyword in rule["keywords"]):
            return rule
    return {"category": "要確認", "ratio": None, "tax": "要確認", "note": "購入内容と事業目的を確認"}


def organize(reader, args):
    header = next(reader, [])
    day, desc, debit, credit = columns(header, args)
    doc = bundled("jp/expense-rules.json")
    rules = user_rules() + check_rules(doc["rules"])
    buffer = io.BytesIO()
    encoded = io.TextIOWrapper(buffer, encoding="utf-8-sig", newline="", write_through=True)
    writer = csv.writer(encoded)
    writer.writerow(HEADER)
    limit_message = "出力が大きすぎます。明細を分けてください。"
    require(buffer.tell() <= MAX_CSV, limit_message)
    count = total = excluded = assets = refunds = 0
    for row in reader:
        if not row:
            continue
        line = reader.line_num
        require(len(row) == len(header), f"{line}行目の列数が見出しと合いません。")
        incoming = yen(row[credit], line) if credit is not None and row[credit].strip() else 0
        debit_amount = yen(row[debit], line, debit=True) if row[debit].strip() else None
        if incoming and not debit_amount:
            excluded += 1
            continue
        require(not incoming, f"{line}行目に入金と出金が混在しています。")
        require(debit_amount is not None, f"{line}行目の出金額が空です。")
        when = purchase_date(row[day], line)
        description = row[desc]
        require(description.strip() and len(description) <= 8192, f"{line}行目の内容は1〜8192文字で指定してください。")
        count += 1
        total += debit_amount
        rule = classify(description, rules)
        notes = asset_notes(debit_amount, when, doc["asset_thresholds"])
        assets += bool(notes)
        if debit_amount < 0:
            refunds += 1
            notes.append("返金・取消。元の経費から差し引く")
        if rule.get("note"):
            notes.insert(0, rule["note"])
        ratio = rule["ratio"] if rule["ratio"] is not None else "要確認"
        writer.writerow(map(safe_cell, [when.isoformat(), description, debit_amount, rule["category"],
                                        ratio, rule["tax"], "。".join(notes)]))
        require(buffer.tell() <= MAX_CSV, limit_message)
    require(count or excluded, "明細にデータ行がありません。")
    return buffer.getvalue(), count, total, excluded, assets, refunds


def recount(payload):
    result = csv.reader(io.StringIO(payload.decode("utf-8-sig"), newline=""), strict=True)
    require(next(result, None) == HEADER, "出力の列が一致しません。", 1)
    count = total = 0
    for row in result:
        require(len(row) == len(HEADER) and re.fullmatch(r"-?[0-9]+", row[2]), "出力の金額列が不正です。", 1)
        count += 1
        total += int(row[2])
    return count, total


def check_output(src, dest, force):
    def canonical(path):
        return unicodedata.normalize("NFC", str(path.resolve())).casefold()

    require(not dest.is_symlink() and canonical(src) != canonical(dest),
            "入力と別の出力先を指定してください。出力先にリンクは使えません。")
    if dest.exists():
        require(dest.is_file() and not src.samefile(dest) and dest.stat().st_nlink == 1,
                "入力と別の通常ファイルを出力先に指定してください。")
        require(force, "出力先が既にあります。置き換えるには --force を指定してください。")


def save_output(src, dest, payload, force, expected):
    # 同じファイルシステムで排他作成（0600）し、検査後に置き換える。
    tmp = tempfile.NamedTemporaryFile(dir=dest.parent, delete=False)
    try:
        with tmp:
            tmp.write(payload)
            tmp.seek(0)
            written = tmp.read()
            require(written == payload, "出力した明細を照合できませんでした。", 1)
            require(recount(written) == expected, "出力の件数または合計が元の明細と一致しません。", 1)
        check_output(src, dest, force)
        os.replace(tmp.name, dest)
    except BaseException:
        Path(tmp.name).unlink(missing_ok=True)
        raise


def expenses(args):
    src, dest = Path(args.input), Path(args.output)
    check_output(src, dest, args.force)
    try:
        payload, count, total, excluded, assets, refunds = organize(read_csv(src, args.encoding), args)
        save_output(src, dest, payload, args.force, (count, total))
    except csv.Error:
        raise AtlasError("明細の列・引用符・セルの長さを確認してください。") from None
    message = (f"{count:,}件、計{total:,}円を照合し、別の CSV に保存しました。"
               f"返金・取消は{refunds:,}件です。"
               f"入金のみの{excluded:,}件は除外しました。固定資産の確認が必要な明細は{assets:,}件です。")
    return dict(message=message, count=count, total=total, excluded=excluded, assets=assets, refunds=refunds, output=str(dest))
