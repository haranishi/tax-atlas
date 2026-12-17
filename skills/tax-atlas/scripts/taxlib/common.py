"""共通の入力境界。エラーには利用者に返せる文言だけを入れる。"""
import json
import os
import re
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

DATA = Path(__file__).resolve().parents[2] / "data"
MAX_AMOUNT = 10**15 - 1
MAX_JSON = 4 * 1024 * 1024
NOTICE = ("これは概算です。申告や税理士の業務（税務代理・税務書類の作成・税務相談）の"
          "代わりにはなりません。ご自身の申告のためにお使いください。")
USABLE = ("confirmed", "user")
STATUSES = {"confirmed": "公式で確認", "secondary": "二次情報", "unverified": "未確認", "user": "利用者提供"}


class AtlasError(Exception):
    def __init__(self, message, code=2, **info):
        super().__init__(message)
        self.code = code
        self.info = info


def require(condition, message, code=2):
    if not condition:
        raise AtlasError(message, code)


def fields(obj, name, required, optional=()):
    require(isinstance(obj, dict), f"{name} は項目名と値を持つオブジェクトにしてください。")
    missing = set(required) - obj.keys()
    if missing:
        raise AtlasError(f"{name} に {', '.join(sorted(missing))} が必要です。")
    require(not obj.keys() - set(required) - set(optional), f"{name} に未定義の項目があります。")


def string(value, name, limit=2048):
    require(isinstance(value, str) and value.strip() and len(value) <= limit
            and not re.search(r"[\x00-\x1f\x7f-\x9f\ud800-\udfff]", value),
            f"{name} には{limit}文字以内の文字列を指定してください。空白だけの値や制御文字は使えません。")
    return value


def array(value, name, minimum=0, maximum=1000):
    require(isinstance(value, list) and minimum <= len(value) <= maximum,
            f"{name} は{minimum}〜{maximum}件の配列にしてください。")
    return value


def integer(value, name, low=0, high=MAX_AMOUNT):
    require(type(value) is int and low <= value <= high, f"{name} は{low}〜{high}の整数で指定してください。")
    return value


def boolean(value, name):
    require(type(value) is bool, f"{name} は true または false で指定してください。")
    return value


def number(value, name, low=0, high=1):
    require(type(value) in (int, Decimal) and low <= value <= high, f"{name} は{low}〜{high}の数値で指定してください。")
    return Decimal(value)


def year(value):
    return integer(value, "年度", 1000, 9999)


def iso_date(value, name):
    if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            pass
    raise AtlasError(f"{name} は実在する日付を YYYY-MM-DD で指定してください。")


def _object(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs), "JSON に同じ名前の項目が重複しています。")
    return result


def _int(token):
    require(len(token) <= 18, "JSON の整数が大きすぎます。")
    return int(token)


def _invalid_number(token):
    raise AtlasError("JSON に無限大や非数は指定できません。")


def _check(value, depth=0):
    require(depth <= 32, "JSON の入れ子が深すぎます。")
    if isinstance(value, Decimal):
        require(value.is_finite() and abs(value.as_tuple().exponent) <= 15
                and len(value.as_tuple().digits) <= 30, "JSON の小数の桁数が大きすぎます。")
    elif isinstance(value, dict):
        for key, item in value.items():
            string(key, "項目名", 128)
            _check(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _check(item, depth + 1)
    elif isinstance(value, str):
        require(not re.search(r"[\ud800-\udfff]", value), "JSON の文字コードを確認してください。")


def parse_json(raw):
    require(len(raw) <= MAX_JSON, "JSON が大きすぎます。")
    try:
        value = json.loads(raw, parse_float=Decimal, parse_int=_int,
                           parse_constant=_invalid_number, object_pairs_hook=_object)
        _check(value)
        return value
    except (ValueError, InvalidOperation, RecursionError, OverflowError):
        raise AtlasError("JSON の形式・文字コード・数値の桁数を確認してください。") from None


def read_json(path):
    with path.open("r", encoding="utf-8-sig") as src:
        return parse_json(src.read(MAX_JSON + 1))


def bundled(name):
    try:
        return read_json(DATA / name)
    except (OSError, AtlasError, UnicodeError):
        raise AtlasError(f"同梱データ {name} がないか、読み取れません。", 4) from None


def home():
    return Path(os.environ.get("TAX_ATLAS_HOME") or "~/.tax-atlas").expanduser()
