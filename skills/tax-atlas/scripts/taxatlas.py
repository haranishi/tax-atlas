#!/usr/bin/env python3
"""tax-atlas のコマンドライン入口。"""
import sys

sys.dont_write_bytecode = True

import argparse
import json
from decimal import DecimalException, localcontext
from pathlib import Path

from taxlib.common import AtlasError, MAX_JSON, NOTICE, parse_json, read_json, year
from taxlib.regions import resolve


class Parser(argparse.ArgumentParser):
    def __init__(self, **kwargs):
        super().__init__(allow_abbrev=False, add_help=False, **kwargs)
        self.add_argument("-h", "--help", action="help", help="使い方を表示")
        self.add_argument("--json", action="store_true", default=argparse.SUPPRESS, help="JSON 形式で表示")
        self._positionals.title = "命令と引数"
        self._optionals.title = "オプション"

    def format_help(self):
        return super().format_help().replace("usage: ", "使い方　", 1)

    def error(self, message):
        raise AtlasError("命令または引数を確認してください。--help で使い方を表示できます。")


def parser():
    cli = Parser(prog="taxatlas.py", description="地域の税と経費の確認・概算")
    commands = cli.add_subparsers(dest="command", required=True)
    p = commands.add_parser("resolve", help="地名・住所から区域を特定")
    p.add_argument("region", metavar="地域")
    p = commands.add_parser("profile", help="地域の税と申告手続きの一覧")
    p.add_argument("--region", required=True)
    p.add_argument("--type", choices=["individual", "corporate"], help="日本の地域では必須")
    p.add_argument("--year", default="2026")
    p = commands.add_parser("estimate", help="入力 JSON から税額を概算")
    p.add_argument("--input", required=True, help="JSON ファイル。標準入力は -")
    p.add_argument("--allow-year-fallback", action="store_true", help="法人の年度外データの使用を許可")
    p = commands.add_parser("expenses", help="明細を整理して別の CSV に保存")
    p.add_argument("--input", required=True)
    p.add_argument("--output", required=True)
    for flag in ("date-col", "desc-col", "amount-col", "encoding"):
        p.add_argument("--" + flag)
    p.add_argument("--force", action="store_true", help="既存の出力ファイルの置換を許可")
    p = commands.add_parser("record", help="根拠のある値を記録")
    for flag in ("region", "year", "key", "value", "unit", "status", "url", "title", "quote"):
        p.add_argument("--" + flag, required=flag not in ("url", "title", "quote"))
    commands.add_parser("validate", help="データ・出典・網羅性を検査")
    return cli


def dispatch(args):
    if args.command == "resolve":
        return resolve(args.region)
    if args.command in ("profile", "record"):
        if len(args.year) != 4 or not args.year.isdecimal():
            raise AtlasError("年度は西暦4桁で指定してください。")
        args.year = year(int(args.year))
    if args.command == "record":
        from taxlib.records import record
        return record(args)
    if args.command == "validate":
        from taxlib.validate import validate
        return validate()
    if args.command == "expenses":
        from taxlib.expenses import expenses
        return expenses(args)
    if args.command == "profile":
        from taxlib.profile import profile
        return profile(args.region, args.type, args.year)
    from taxlib.estimate import estimate
    data = parse_json(sys.stdin.read(MAX_JSON + 1)) if args.input == "-" else read_json(Path(args.input))
    return estimate(data, args.allow_year_fallback)


def render(command, result):
    if "error" in result:
        lines = [result["error"]]
        lines.extend(f"- {hit['name']}（{hit['code']}）" for hit in result.get("candidates", []))
        lines.extend(result.get("warnings", []))
        return "\n".join(lines)
    if command == "resolve":
        if result["country"] != "JP":
            from taxlib.display import entrances
            return "\n".join([result["name"] + "　" + result["message"], *entrances(result["sources"])])
        ward = f"　行政区 {result['ward']['code']}" if "ward" in result else ""
        return f"日本（JP）　{result['name']}（{result['jurisdiction']}）　都道府県 {result['prefecture']['code']}{ward}"
    if command in ("estimate", "profile"):
        from taxlib.display import report
        return report(command, result)
    return result["message"]


def run(argv):
    try:
        args = parser().parse_args(argv)
        with localcontext() as ctx:
            ctx.prec = 60
            result = dispatch(args)
        code = 4 if result.get("missing") else 0
    except AtlasError as exc:
        result, code = {"error": str(exc), **exc.info}, exc.code
    except (OSError, UnicodeError):
        result, code = {"error": "ファイルの場所・読み書き権限・文字コードを確認してください。"}, 2
    except (ValueError, KeyError, TypeError, IndexError, DecimalException, OverflowError):
        result, code = {"error": "データの項目・形式・数値の範囲を確認してください。"}, 1
    return result, code


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    command = next((s for s in argv if s != "--json"), None)
    structured = "--json" in argv
    try:
        result, code = run(argv)
        if command in ("profile", "estimate"):
            result = {"notice": NOTICE, **result}
        if structured:
            print(json.dumps(result, ensure_ascii=False, default=str, allow_nan=False))
        else:
            stream = sys.stderr if "error" in result else sys.stdout
            body = render(command, result)
            print((NOTICE + "\n" if "notice" in result else "") + body, file=stream)
        return code
    except Exception:
        # 変換処理自体の失敗でも、例外の内容や入力を出力しない。
        if structured:
            print('{"error":"処理中に予期しないエラーが発生しました。"}')
        else:
            print("処理中に予期しないエラーが発生しました。", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
