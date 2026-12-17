"""団体コード表の自治体名から、地域型JPドメインの種別と名前を求める。"""
from itertools import product

from .common import AtlasError, require, string


SYLLABLES = dict(zip(
    "アイウエオカキクケコサシスセソタチツテトナニヌネノハヒフヘホマミムメモヤユヨラリルレロワン"
    "ガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポ",
    ("a i u e o ka ki ku ke ko sa shi su se so ta chi tsu te to na ni nu ne no ha hi fu he ho "
     "ma mi mu me mo ya yu yo ra ri ru re ro wa n ga gi gu ge go za ji zu ze zo da ji zu de do "
     "ba bi bu be bo pa pi pu pe po").split()))
SMALL = {"ャ": "a", "ュ": "u", "ョ": "o"}
# 団体コード表には拗音を大きい字で書いた読みがある（竜王町＝リユウオウ）。
LARGE = {"ヤ": "ャ", "ユ": "ュ", "ヨ": "ョ"}
I_ROW = "キシチニヒミリギジヂビピ"
SUFFIXES = {"市": ("city", ("シ",)), "区": ("city", ("ク",)),
            "町": ("town", ("チョウ", "マチ")), "村": ("vill", ("ムラ", "ソン"))}
# 読みのローマ字と違うつづりを公式ドメインに使う自治体（公式サイトの応答を確かめたもの）。
SPELLINGS = {"南アルプス市": ("minami-alps",)}


def hepburn(kana):
    parts = []
    double = False
    for letter in kana:
        if letter == "ッ":
            double = True
            continue
        if letter in SMALL:
            require(parts and parts[-1].endswith("i"), "自治体の拗音の読みを確認してください。")
            stem = parts.pop()[:-1]
            parts.append(stem + ("" if stem.endswith(("sh", "ch", "j")) else "y") + SMALL[letter])
            continue
        require(letter in SYLLABLES, "自治体の読みをカタカナで指定してください。")
        part = SYLLABLES[letter]
        if double:
            part = ("t" if part.startswith("ch") else part[0]) + part
            double = False
        parts.append(part)
    require(parts and not double, "自治体の読みを確認してください。")
    choices = []
    for i, part in enumerate(parts):
        if i and parts[i - 1][-1] + part in ("ou", "uu", "oo"):
            # おう・おお は oh と書く公式ドメインもある（例: town.tohma.hokkaido.jp）。
            choices.append((part, "", "h") if parts[i - 1][-1] == "o" else (part, ""))
        elif part == "n" and i + 1 < len(parts) and parts[i + 1][0] in "bmp":
            choices.append(("n", "m"))
        else:
            choices.append((part,))
    return ("".join(words) for words in product(*choices))


def readings(kana):
    """大きいヤユヨが拗音かもしれない位置は、小さい字にした読みも返す。"""
    spots = [i for i in range(1, len(kana)) if kana[i] in LARGE and kana[i - 1] in I_ROW]
    for chosen in product((False, True), repeat=len(spots)):
        letters = list(kana)
        for i, small in zip(spots, chosen):
            if small:
                letters[i] = LARGE[letters[i]]
        yield "".join(letters)


def municipality_labels(city):
    ending = city["name"][-1]
    require(ending in SUFFIXES and (ending == "区") == city.get("special_ward", False),
            "市区町村の種別を確認してください。")
    kind, suffixes = SUFFIXES[ending]
    kana = string(city["kana"], "自治体の読み", 64)
    for suffix in suffixes:
        if kana.endswith(suffix):
            labels = (label for reading in readings(kana[:-len(suffix)]) for label in hepburn(reading))
            return kind, (*SPELLINGS.get(city["name"], ()), *labels)
    raise AtlasError("市区町村の種別と読みが一致しません。")
