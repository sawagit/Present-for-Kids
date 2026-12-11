"""WHO Disease Outbreak News (DON): official reports of notable outbreaks.

API: https://www.who.int/api/news/diseaseoutbreaknews (public OData, no key).

世界保健機関(WHO)の「疾病アウトブレイクニュース」。WHO が確認した重要な感染症の
発生を公式に報告するもので、件数は月に数件と少ないが信頼度は最も高い。
ReliefWeb をあきらめた(2026-12)代わりに、公衆衛生の分野を補う。
- 登録不要・キー不要。
- 国コードは付いてこないので、題名の最後の「 - 国名」から geo で国を求める
  (例: "Marburg virus disease - Ethiopia")。分からなければ国なしで保存する。
"""

from __future__ import annotations

import re
import sys
from urllib.parse import quote

from .. import geo, http
from ..schema import make_event

NAME = "who"
KIND = "events"
CADENCE = "daily"
# 新しい順に TOP 件。月に数件しか出ないので、30 件で 半年〜1 年分になり取りこぼさない。
TOP = 30
API_URL = ("https://www.who.int/api/news/diseaseoutbreaknews"
           f"?$orderby={quote('PublicationDate desc')}&$top={TOP}")
ITEM_URL = "https://www.who.int/emergencies/disease-outbreak-news/item/{slug}"

# 題名の区切り。WHO は "-"(半角)と "–"(全角ダッシュ)の両方を使う。
_SEP = re.compile(r"\s+[-–—]\s+")


def country_from_title(title: str) -> tuple[str | None, str | None]:
    """題名の最後の区切りより後ろを国名とみなし、(地名, ISO3) を返す。

    "Avian Influenza A(H5N1) - Cambodia" → ("Cambodia", "KHM")。
    "Multi-country" や "Global" のように国でないものは ISO3 が None になる。
    """
    parts = _SEP.split(title or "")
    if len(parts) < 2:
        return None, None
    place = parts[-1].strip()
    return place, geo.iso3_from_name(place)


def parse(doc: dict) -> list[dict]:
    """WHO の応答を Event のリストに変換する(通信なし、テスト可能)。"""
    out = []
    for it in doc.get("value") or []:
        title = (it.get("OverrideTitle") if it.get("UseOverrideTitle") else None) or it.get("Title")
        slug = it.get("UrlName")
        if not title or not slug:
            continue  # 題名かリンク先がないものは表示も出典リンクもできないので使わない
        place, iso3 = country_from_title(title)
        try:
            out.append(make_event(
                source=NAME,
                source_id=it.get("Id") or slug,
                category="public_health",
                type_="disease_outbreak",
                occurred_at=it.get("PublicationDate"),
                updated_at=it.get("LastModified"),
                title_en=title,
                urls=[ITEM_URL.format(slug=slug)],
                confidence="high",  # WHO 自身が確認した公式報告
                place=place,
                country_iso3=iso3,
                # 深刻度は WHO が数値で出していないので空にする(推測しない)。
                attrs={"don_id": it.get("DonId") or None},
            ))
        except (ValueError, KeyError, TypeError) as e:
            print(f"[{NAME}] skip {slug}: {e}", file=sys.stderr)
    return out


def fetch(ctx) -> list[dict]:
    """新しい順に TOP 件を取得して変換する。"""
    return parse(http.get_json(API_URL, headers={"Accept": "application/json"}))
