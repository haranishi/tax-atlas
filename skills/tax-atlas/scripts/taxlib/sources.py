"""出典の検査。URL のホストをラベル単位で比較し、通信は行わない。"""
import re
from functools import lru_cache
from urllib.parse import urlsplit

from .common import DATA, STATUSES, AtlasError, bundled, fields, iso_date, require, string
from .romaji import municipality_labels

# 全国地方公共団体コードの都道府県順（01〜47）。
PREFECTURES = """
hokkaido aomori iwate miyagi akita yamagata fukushima ibaraki tochigi gunma saitama chiba tokyo
kanagawa niigata toyama ishikawa fukui yamanashi nagano gifu shizuoka aichi mie shiga kyoto osaka
hyogo nara wakayama tottori shimane okayama hiroshima yamaguchi tokushima kagawa ehime kochi
fukuoka saga nagasaki kumamoto oita miyazaki kagoshima okinawa
""".split()
CITIES = set("""
sapporo sendai saitama chiba yokohama kawasaki sagamihara niigata shizuoka hamamatsu nagoya
kyoto osaka sakai kobe okayama hiroshima kitakyushu fukuoka kumamoto
""".split())
DOMAINS = """
metro.tokyo.jp kyoukaikenpo.or.jp gouv.fr go.kr govt.nz gc.ca canada.ca europa.eu
admin.ch bund.de destatis.de bzst.de bundesfinanzministerium.de gesetze-im-internet.de
gov.uk gov.au gov.sg gov.hk gov.tw gov.in gov.br gov.za gov.il gov.ph gov.my gov.vn gov.cn
gov.pl gov.it gov.pt gov.gr gov.tr gov.co gov.ie gob.ar gob.mx gob.es gob.pe gob.cl gob.ec
gov.mo go.id go.th go.ke go.tz go.ug go.cr
""".split()


@lru_cache(maxsize=1)
def regional_domains():
    domains = set()
    for city in bundled("jp/codes.json")["municipalities"]:
        kind, labels = municipality_labels(city)
        prefecture = PREFECTURES[int(city["pref"]) - 1]
        domains.update((kind, name, prefecture) for name in labels)
    return domains


@lru_cache(maxsize=1)
def municipal_hosts():
    """都道府県のリンク集に載る市区町村の公式サイト。lg.jp 以外の独自ドメインもある。"""
    if not (DATA / "jp/offices/municipal.json").is_file():
        return frozenset()
    sites = bundled("jp/offices/municipal.json")["websites"].values()
    return frozenset((urlsplit(url).hostname or "").removeprefix("www.") for url, _ in sites)


@lru_cache(maxsize=1)
def site_prefectures():
    """公式サイトの一覧のホストと、その市区町村の都道府県コード。"""
    if not (DATA / "jp/offices/municipal.json").is_file():
        return {}
    found = {}
    for code, (url, _) in bundled("jp/offices/municipal.json")["websites"].items():
        found.setdefault((urlsplit(url).hostname or "").removeprefix("www."), set()).add(code[:2])
    return found


def host_prefectures(host):
    """ホスト名から分かる都道府県コード。分からなければ空の集合。"""
    host = host.lower().removeprefix("www.")
    listed = {code for site, codes in site_prefectures().items()
              if host == site or host.endswith("." + site) for code in codes}
    if listed:
        return listed
    labels = host.split(".")
    name = None
    if labels[-1] == "jp" and "pref" in labels[:-1]:
        name = labels[labels.index("pref") + 1]
    elif host.endswith(("metro.tokyo.jp", "metro.tokyo.lg.jp")):
        name = "tokyo"
    elif host == "hokkaido.lg.jp" or host.endswith(".hokkaido.lg.jp"):
        name = "hokkaido"
    elif labels[-1] == "jp" and len(labels) >= 4 and labels[-4] in ("city", "town", "vill"):
        name = labels[-2]
    return {f"{PREFECTURES.index(name) + 1:02}"} if name in PREFECTURES else set()


def official(host):
    host = host.lower()
    labels = host.split(".")
    if not all(labels):
        return False
    if host.removeprefix("www.") in municipal_hosts():
        return True
    if labels[-1] == "jp":
        if len(labels) >= 3 and labels[-2] in ("go", "lg"):
            return True
        if len(labels) >= 3 and labels[-3] == "pref" and labels[-2] in PREFECTURES:
            return True
        if len(labels) >= 3 and labels[-3] == "city" and labels[-2] in CITIES:
            return True
        if len(labels) >= 4 and labels[-4] in ("city", "town", "vill"):
            return tuple(labels[-4:-1]) in regional_domains()
    elif host.endswith(".gov") or re.search(r"(?:^|\.)state\.[a-z]{2}\.us$", host):
        return True
    return any(host == suffix or host.endswith("." + suffix) for suffix in DOMAINS)


def check_url(url, confirmed):
    string(url, "根拠URL", 4096)
    require(not re.search(r"[\s\\]", url), "URL に空白やバックスラッシュは使えません。")
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        port = parsed.port
    except ValueError:
        raise AtlasError("URL のホスト名とポートを確認してください。") from None
    require(parsed.scheme in ("http", "https") and parsed.netloc.isascii()
            and "@" not in parsed.netloc and not parsed.netloc.endswith(":") and port != 0
            and 0 < len(host) <= 253
            and all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.split(".")),
            "根拠にはユーザー情報を含まない、ASCII ホスト名の http(s) URL を指定してください。")
    require(not confirmed or official(host), "公式で確認した値には公式ドメインの根拠が必要です。")


def check_source(source, status):
    require(isinstance(status, str) and status in STATUSES, "確度（status）が不明です。")
    fields(source, "出典", ("title", "checked_at"), ("url",))
    string(source["title"], "出典名（title）")
    iso_date(source["checked_at"], "確認日")
    if status != "user" or source.get("url") is not None:
        check_url(source.get("url"), status == "confirmed")


def evidence(doc, item):
    status = item.get("status", doc.get("status"))
    key = string(item.get("source", doc.get("source")), "出典の識別子", 128)
    source = doc["sources"].get(key)
    check_source(source, status)
    return {"status": status, "source": source, "applies": doc["applies"],
            "jurisdiction": doc["jurisdiction"], "year": doc["applies"].get("year")}


def fact(doc, item, key=None):
    result = {**item, **evidence(doc, item)}
    string(item["unit"], "単位")
    if result["status"] != "user" or "quote" in item:
        string(item.get("quote"), "引用", 8192)
    if key == "offices":
        sources = {}
        for row in item["value"]:
            if "source" in row:
                ref = string(row["source"], "窓口の出典", 128)
                sources[ref] = evidence(doc, {"source": ref, "status": result["status"]})["source"]
        result["sources"] = sources
    return result


def surtax_fact(doc, item, target):
    """翌年度に切り替えるときは引用と適用期間も同じ年度にそろえる。"""
    current = dict(item)
    change = current.pop("next", None)
    if change and change["year"] <= target:
        current.pop("ends", None)
        current.update(change)
        doc = dict(doc, applies=dict(doc["applies"], year=change["year"]))
    return fact(doc, current)
