"""IFRC GO: emergencies the Red Cross / Red Crescent network responds to.

API: https://goadmin.ifrc.org/api/v2/event/ (public, no key needed).
Docs: https://go-wiki.ifrc.org/en/go-api

国際赤十字・赤新月社連盟(IFRC)の GO プラットフォームに登録された「緊急事態」。
ReliefWeb をあきらめた(2026-12)代わりに、人道・紛争・保健の出来事を補う。
- 登録不要・キー不要で、GitHub Actions からそのまま取得できる。
- 国は ISO3 で、深刻度は IFRC 自身の 3 段階(黄/橙/赤)で付いてくる。
- 災害だけでなく、感染症の流行・人の移動(難民)・社会不安・複合危機・食料不安も
  同じ形で扱われるので、1 つのソースで複数の分野を埋められる。
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone

from .. import http
from ..schema import make_event

NAME = "ifrc"
KIND = "events"
CADENCE = "daily"
API_URL = ("https://goadmin.ifrc.org/api/v2/event/"
           "?limit={limit}&ordering=-disaster_start_date&disaster_start_date__gte={since}")
PUBLIC_URL = "https://go.ifrc.org/emergencies/{id}"

# 何日さかのぼるか。IFRC の緊急事態は発生から数日〜数週間後に登録されることも
# あるので、日次実行でも 60 日分を毎回取り直す(保存は id で上書きされるので重複しない)。
LOOKBACK_DAYS = 60
# 1 回の取得件数。60 日分は通常 100 件前後なので、余裕をみて 200 にする。
LIMIT = 200

# IFRC の災害種別(dtype.name)→(分野, type 名)。表にない種別は自然災害とみなす。
# 人の移動は紛争・災害・経済のどれからも起きるので、分野は人権にし、
# displacement タグを付けて横断的に見られるようにする(schema.TAGS の方針)。
DTYPES = {
    "Epidemic": ("public_health", "epidemic"),
    "Biological Emergency": ("public_health", "biological_emergency"),
    "Population Movement": ("human_rights", "population_movement"),
    "Complex Emergency": ("conflict_security", "complex_emergency"),
    "Civil Unrest": ("conflict_security", "civil_unrest"),
    "Food Insecurity": ("economy_inequality", "food_insecurity"),
}

# IFRC の深刻度 0/1/2(黄/橙/赤)→ 共通の 4 段階。
# 黄でも「赤十字が対応を始めた」水準なので low ではなく medium にする。
SEVERITY = {0: "medium", 1: "high", 2: "critical"}


def _type_name(name: str) -> str:
    """"Pluvial/Flash Flood" → "pluvial_flash_flood" のように type 名へ整える。"""
    return "_".join("".join(c if c.isalnum() else " " for c in name.lower()).split()) or "other"


def parse(doc: dict) -> list[dict]:
    """IFRC の応答を Event のリストに変換する(通信なし、テスト可能)。"""
    out = []
    for r in doc.get("results") or []:
        eid = r.get("id")
        if eid is None:
            continue  # ID がないと出典リンクを作れないので使わない
        dname = ((r.get("dtype") or {}).get("name") or "Other").strip()
        category, type_ = DTYPES.get(dname, ("disaster_climate", _type_name(dname)))
        countries = r.get("countries") or []
        iso3s = sorted({c.get("iso3") for c in countries if c.get("iso3")})
        # 複数国にまたがる場合は、先頭の国を代表にし、全ての国を attrs に残す(GDACS と同じ)。
        iso3 = (countries[0].get("iso3") if countries else None) or None
        tags = ["displacement"] if dname == "Population Movement" else []
        try:
            out.append(make_event(
                source=NAME,
                source_id=str(eid),
                category=category,
                type_=type_,
                occurred_at=r.get("disaster_start_date"),
                updated_at=r.get("updated_at"),
                title_en=r.get("name") or f"{dname} {eid}",
                urls=[PUBLIC_URL.format(id=eid)],
                confidence="high",  # 赤十字が現地で確認・対応している一次情報
                place=countries[0].get("name") if countries else None,
                country_iso3=iso3,
                severity_level=SEVERITY.get(r.get("ifrc_severity_level")),
                severity_value=r.get("num_affected"),
                severity_unit="people_affected" if r.get("num_affected") else None,
                # 「赤十字が支援に入った」こと自体は悪化ではなく対応の記録なので neutral。
                direction="neutral",
                tags=tags,
                attrs={
                    "dtype": dname,
                    "affected_iso3": iso3s,
                    "glide": r.get("glide") or None,
                    "appeals": len(r.get("appeals") or []),
                },
            ))
        except (ValueError, KeyError, TypeError) as e:
            print(f"[{NAME}] skip {eid}: {e}", file=sys.stderr)
    return out


def fetch(ctx) -> list[dict]:
    """直近 LOOKBACK_DAYS 日に始まった緊急事態を取得して変換する。"""
    since = (datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    doc = http.get_json(API_URL.format(limit=LIMIT, since=since),
                        headers={"Accept": "application/json"})
    return parse(doc)
