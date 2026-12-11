"""AI stage: propose cause-effect links between crises, for a person to approve.

Input : data/analysis/link_candidates.json (same country + same week, two or
        more categories; built by collector/analysis.py) and the stored events.
Output: data/ai/proposals.json  every link the AI proposed, with its status
                                (pending / approved / rejected)
        data/ai/links.json      only the approved links; this is what the site shows
        data/ai/state.json      the batch in flight, candidates already asked, monthly usage

Flow (all in GitHub Actions, see .github/workflows/ai-links.yml and ai-approve.yml):
  1. `submit`  picks candidates not asked yet and sends them as one Message Batch
               (Claude Haiku 5.5, half price, finishes within 24 h).
  2. `fetch`   when the batch has ended, checks every answer and stores the links
               as "pending" proposals, then writes a GitHub issue body with one
               checkbox per link.
  3. `approve` reads the issue after the owner ticks boxes: ticked = approved
               (published in links.json), unticked = not published.

AI 段階: 危機どうしの因果リンクの「案」を作り、人(やすさん)の承認を経て公開する。

入力: data/analysis/link_candidates.json(同じ国・同じ週に 2 分野以上が重なった候補。
      collector/analysis.py が作る)と、保存済みの出来事。
出力: data/ai/proposals.json … AI が出したリンク案すべてと、その状態(未確認/承認/却下)
      data/ai/links.json     … 承認済みのリンクだけ。サイトはこれだけを表示する
      data/ai/state.json     … 処理中のバッチ、問い合わせ済みの候補、月ごとの利用回数

流れ(すべて GitHub Actions 上で動く):
  1. submit : まだ聞いていない候補を選び、Message Batch として送る
              (Claude Haiku 5.5。バッチは通常の半額で、24 時間以内に終わる)。
  2. fetch  : バッチが終わっていれば答えを 1 件ずつ検査し、リンク案を「未確認」として保存。
              GitHub の Issue に、リンク案ごとのチェックボックスを並べた本文を書き出す。
  3. approve: やすさんがチェックを付けた Issue を読み、チェック済み = 承認(links.json で公開)、
              チェックなし = 公開しない、として反映する。

方針(2026-11-01 の決定、2026-12-11 の依頼):
- 確信度は 3 段階(high / medium / low)。根拠となる出来事を必ず付ける。低い確信度は画面で既定非表示。
- 1 つの原因に寄せず、複数の要因を並べて扱う(リンクごとに「ほかに影響していそうなこと」も書かせる)。
- 記事の本文は保存しない。根拠は出来事の見出し・出典・リンクだけ。
- 恐怖を煽らず、仕組みの理解を優先した、子どもにも分かる言葉で説明させる。

Claude の SDK(anthropic パッケージ)は submit / fetch のときだけ読み込む。
それ以外(候補選び・答えの検査・Issue の読み書き)は標準ライブラリだけで動き、
オフラインのテスト(tests/test_ai_links.py)で確かめられる。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

from . import geo
from .schema import CATEGORIES

MODEL = "claude-haiku-5-5"
# 使うモデル。やすさんの予算(月 500 円以下)に収めるため、最も安い Haiku 5.5 を使う。
# 入力 $0.10 / 出力 $0.50(100 万トークンあたり)、バッチならさらに半額。
# 1 候補あたり入力約 3,000・出力約 2,000 トークンとして、1 件 ≈ $0.0007(約 0.1 円)。
PER_RUN = 30
# 1 回のバッチで AI に聞く候補の数。毎日 30 件でも月 900 件 ≈ $0.6(約 90 円)で予算内。
# 多すぎると、やすさんが 1 回に確認するリンク案が増えて承認が負担になるので、この程度にした。
MONTHLY_CAP = 1200
# 1 か月に AI に聞く候補数の上限(安全装置)。設定ミスで大量に送っても月 1 ドル程度で止まる。
MAX_TOKENS = 6000
# 1 件の答えの長さの上限。考える部分(thinking)も含むため余裕を持たせた。
# 答えが途中で切れた(stop_reason が max_tokens)ものは捨てる。
EFFORT = "low"
# 考える深さ。Haiku 5.5 の既定は medium。候補 1 件の判断は短い作業なので low で十分と判断し、
# 出力トークン(= 費用)を抑える。答えの質が足りなければ medium に上げる。
EVENTS_PER_CATEGORY = 6
# 1 分野あたり AI に見せる出来事の数。候補ファイルには深刻な順に最大 10 件あるが、
# 上位 6 件で判断には十分で、入力トークンを約 4 割減らせる。

CONFIDENCE = ("high", "medium", "low")
# 確信度の 3 段階。high = 一次情報の裏付けがあり、よく知られた仕組みで説明できる。
# medium = もっともらしいが裏付けが報道の機械抽出だけ、など。low = 可能性がある程度。

AI_DIR = Path("ai")  # data/ の下のフォルダ名


# ---------- 候補と出来事の読み込み ----------

def load_events_by_id(data_dir: Path, ids: set[str]) -> dict[str, dict]:
    """必要な ID の出来事だけを全ソースのファイルから探して返す({id: 出来事})。"""
    found: dict[str, dict] = {}
    for path in sorted((data_dir / "events").glob("*/*.json")):
        for ev in json.loads(path.read_text(encoding="utf-8")):
            if ev["id"] in ids:
                found[ev["id"]] = ev
    return found


def candidate_hash(cand: dict) -> str:
    """候補の中身(分野ごとの出来事 ID)から短い指紋を作る。

    同じ国・同じ週でも、後から出来事が増えれば指紋が変わる。週の途中で 1 回聞いた候補を、
    出来事が出そろった後にもう一度聞けるようにするため(同じ中身なら二度と聞かない = 費用の節約)。
    """
    raw = json.dumps(cand["events"], sort_keys=True)
    return hashlib.sha256(raw.encode()).hexdigest()[:12]


PRIMARY_SOURCES = {"usgs", "gdacs", "ifrc", "who"}
# 公的機関・一次情報のソース(報道の機械抽出である GDELT 以外)。


def _notable(ev: dict) -> bool:
    """一次情報の出来事のうち、ほかの分野に波及しうる規模のものか。

    IFRC(赤十字が対応する緊急事態)と WHO(感染症の報告)は、報告されること自体が規模の目安になる。
    地震・災害アラートは深刻度 medium 以上だけを数える(M4〜5 級の小さな地震や GDACS の緑の警報は、
    社会への影響がほとんどないことが多いため)。
    """
    if ev["source"] in ("ifrc", "who"):
        return True
    return ev["source"] in PRIMARY_SOURCES and (ev.get("severity") or {}).get("level") in ("medium", "high", "critical")


def select_candidates(candidates: list[dict], state: dict, limit: int, events: dict[str, dict]) -> list[dict]:
    """AI に聞く候補を選ぶ。

    - 同じ中身ですでに聞いた候補は除く(state["asked"] に指紋を記録している)。
    - 報道の機械抽出(GDELT)だけの重なりは誤検出が多いので、一次情報の出来事を含む候補
      (non_news_categories >= 1)だけを対象にする。根拠にも一次情報を 1 件以上求める(validate_links)。
    - 一次情報の出来事が「波及しうる規模」(_notable)の候補を先に聞き、残りの枠で小さなものを聞く。
      同じ優先度の中は link_candidates.json の順(裏付けの多い順 → 分野の多い順 → 新しい週)。
    """
    asked = state.get("asked", {})
    pool = []
    for cand in candidates:
        if cand.get("non_news_categories", 0) < 1:
            continue
        if asked.get(cand["id"]) == candidate_hash(cand):
            continue
        ids = [i for v in cand["events"].values() for i in v]
        notable = any(_notable(events[i]) for i in ids if i in events)
        pool.append((0 if notable else 1, cand))
    pool.sort(key=lambda x: x[0])  # 安定な並べ替えなので、同じ優先度の中の元の順は保たれる
    return [c for _, c in pool[:limit]]


# ---------- AI への質問を作る ----------

SYSTEM_PROMPT = """You help a non-profit website for families and children understand how world crises connect to each other. The site's purpose is understanding that helps make the future better for children, so explain structure calmly and never to frighten.

You receive one country and one ISO week, and lists of events from that week grouped by category. Sources differ in reliability:
- usgs, gdacs, ifrc, who: official or primary sources (reliable that the event happened)
- gdelt: machine-coded from news articles (may be wrong or mislabelled; the title is a coded label, not a headline)

Your task: propose cause-effect links between categories where one category's events plausibly contributed to another's during this week or the weeks right after. Rules:
1. Being in the same place and week is NOT a cause. Propose a link only when you can name a concrete, well-known mechanism (for example: an earthquake damages homes, so people move to shelters, so health risks rise). If none is convincing, return an empty list; that is a good answer.
2. Crises rarely have a single cause. When an effect has several plausible contributing factors in the input, propose each as its own link, and in other_factors name factors outside this data that also matter (history, poverty, weather, policy...). Never present one factor as the whole explanation.
3. Every link must cite evidence: event ids copied from the input, at least one from the cause category, at least one from the effect category, and at least one from an official/primary source. Links supported only by gdelt events are discarded.
4. confidence: "high" only if the evidence includes an official/primary source and the mechanism is widely documented; "medium" if plausible but the support is mostly news-coded or indirect; "low" if it is only a possibility worth checking.
5. Write mechanism and other_factors in plain words a 12-year-old can follow, one or two short sentences each, in both Japanese (natural, polite plain style) and English. Describe the mechanism, not blame. Do not invent casualty numbers, names, or facts that are not in the input.
6. Improvements count too: if an event shows aid, a ceasefire or a recovery that eases another problem, that is a link as well."""


def _event_line(ev: dict) -> str:
    """AI に見せる出来事 1 件を 1 行にまとめる(本文は持っていないので、見出しと属性だけ)。"""
    sev = ev.get("severity") or {}
    sev_txt = f"{sev.get('level')} ({sev.get('value')} {sev.get('unit')})" if sev.get("level") else "n/a"
    return (f"- id={ev['id']} | source={ev['source']} | date={ev['occurred_at'][:10]} | "
            f"type={ev['type']} | direction={ev['direction']} | severity={sev_txt} | "
            f"title={(ev.get('title') or {}).get('en') or ''}")


def build_request(cand: dict, events: dict[str, dict]) -> dict | None:
    """候補 1 件ぶんの Messages API の引数(params)を作る。使える出来事がなければ None。

    出力の形は structured outputs(output_config.format)で固定する。
    分野と根拠 ID は「この候補に実際にある値」だけを enum で許すので、
    AI が存在しない出来事を根拠に挙げることは仕組みとして起きない。
    """
    lines, ids, cats = [], [], []
    for cat in CATEGORIES:
        evs = [events[i] for i in cand["events"].get(cat, [])[:EVENTS_PER_CATEGORY] if i in events]
        if not evs:
            continue
        cats.append(cat)
        lines.append(f"\n## {cat}")
        lines += [_event_line(e) for e in evs]
        ids += [e["id"] for e in evs]
    # 分野が 2 つ未満になったら(古い出来事が消えたなど)つながりを考えようがないので聞かない
    if len(cats) < 2:
        return None
    c = geo.country(cand["country_iso3"]) or {}
    user = (f"Country: {c.get('name_en', cand['country_iso3'])} ({cand['country_iso3']}), "
            f"region: {cand.get('subregion') or cand.get('region')}\n"
            f"Week: {cand['week']}\n" + "\n".join(lines))
    text = {"type": "string"}
    schema = {
        "type": "object",
        "properties": {
            "links": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "from": {"type": "string", "enum": cats},
                        "to": {"type": "string", "enum": cats},
                        "confidence": {"type": "string", "enum": list(CONFIDENCE)},
                        "mechanism_ja": text, "mechanism_en": text,
                        "other_factors_ja": text, "other_factors_en": text,
                        "evidence": {"type": "array", "items": {"type": "string", "enum": ids}},
                    },
                    "required": ["from", "to", "confidence", "mechanism_ja", "mechanism_en",
                                 "other_factors_ja", "other_factors_en", "evidence"],
                    "additionalProperties": False,
                },
            },
        },
        "required": ["links"],
        "additionalProperties": False,
    }
    return {
        "model": MODEL,
        "max_tokens": MAX_TOKENS,
        # 考える深さを low にして費用を抑える(上の EFFORT の説明を参照)
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": user}],
    }


# ---------- AI の答えを検査する ----------

def _evidence_entry(ev: dict) -> dict:
    """根拠として保存する出来事の情報。本文は持たず、見出し・出典・リンク・日付だけ。"""
    urls = ev.get("urls") or []
    return {"id": ev["id"], "source": ev["source"], "category": ev["category"],
            "occurred_at": ev["occurred_at"], "title": ev.get("title") or {},
            "url": urls[0] if urls else None, "confidence": ev.get("confidence")}


def validate_links(answer: dict, cand: dict, events: dict[str, dict]) -> list[dict]:
    """AI の答え(JSON)を検査し、条件を満たすリンクだけを返す。

    捨てる条件(どれか 1 つでも当てはまれば捨てる):
    - 原因と結果が同じ分野、またはこの候補にない分野
    - 根拠に、原因側の分野の出来事と結果側の分野の出来事が 1 件ずつ以上ない
    - 説明文が空
    - 同じ「原因 → 結果」の組がすでにある(最初のものだけ残す)
    - 根拠に一次情報(GDELT 以外)の出来事が 1 件もない。報道の機械抽出だけを根拠にしたつながりは、
      見出しの分類違いなどの誤りを含みやすいため、今の段階では公開候補にしない
    AI への指示と同じ規則を、ここでも機械的に守らせる(AI が指示を守らなかった場合の保険)。
    """
    out, seen = [], set()
    for link in answer.get("links", []):
        a, b = link.get("from"), link.get("to")
        if a == b or a not in cand["events"] or b not in cand["events"]:
            continue
        ev_ids = [i for i in dict.fromkeys(link.get("evidence", [])) if i in events]
        cats_with_evidence = {events[i]["category"] for i in ev_ids}
        if a not in cats_with_evidence or b not in cats_with_evidence:
            continue
        mech = {"ja": (link.get("mechanism_ja") or "").strip(), "en": (link.get("mechanism_en") or "").strip()}
        if not mech["ja"] or not mech["en"]:
            continue
        if not any(events[i]["source"] in PRIMARY_SOURCES for i in ev_ids):
            continue
        if (a, b) in seen:
            continue
        seen.add((a, b))
        conf = link.get("confidence") if link.get("confidence") in CONFIDENCE else "low"
        c = geo.country(cand["country_iso3"]) or {}
        out.append({
            "id": f"{cand['id']}:{a}>{b}",
            "candidate_id": cand["id"],
            "country_iso3": cand["country_iso3"],
            "country": {"ja": c.get("name_ja"), "en": c.get("name_en")},
            "region": cand.get("region"),
            "week": cand["week"],
            "from": a,
            "to": b,
            "confidence": conf,
            "mechanism": mech,
            "other_factors": {"ja": (link.get("other_factors_ja") or "").strip(),
                              "en": (link.get("other_factors_en") or "").strip()},
            "evidence": [_evidence_entry(events[i]) for i in ev_ids],
        })
    return out


# ---------- 保存ファイルの読み書き ----------

def _read(path: Path, default):
    """JSON を読む。まだファイルがなければ default を返す。"""
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def _write(path: Path, doc) -> None:
    """JSON を書く。リンクは 1 行 1 件にして、Git の差分を読みやすくする。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(doc, dict) and isinstance(doc.get("links"), list):
        head = {k: v for k, v in doc.items() if k != "links"}
        lines = [json.dumps(x, ensure_ascii=False, sort_keys=True) for x in doc["links"]]
        body = "[\n" + ",\n".join(lines) + "\n]" if lines else "[]"
        text = json.dumps(head, ensure_ascii=False, sort_keys=True, indent=1)
        text = (text[:-2] + "," if head else "{") + f'\n "links": {body}\n}}\n'
    else:
        text = json.dumps(doc, ensure_ascii=False, sort_keys=True, indent=1) + "\n"
    path.write_text(text, encoding="utf-8")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def publish(data_dir: Path) -> int:
    """proposals.json のうち承認済みのものだけを links.json に書き出し、件数を返す。

    サイトは links.json だけを読む。承認前のリンク案はサイトに出ない(公開前に人が確認する決まり)。
    """
    props = _read(data_dir / AI_DIR / "proposals.json", {"links": []})["links"]
    keep = ("id", "candidate_id", "country_iso3", "country", "region", "week", "from", "to",
            "confidence", "mechanism", "other_factors", "evidence", "model", "proposed_at", "approved_at")
    links = [{k: p.get(k) for k in keep} for p in props if p.get("status") == "approved"]
    links.sort(key=lambda x: (x["week"], x["id"]), reverse=True)
    _write(data_dir / AI_DIR / "links.json", {"generated_at": _now(), "links": links})
    return len(links)


# ---------- GitHub Issue(承認の画面)----------

CAT_JA = {
    "disaster_climate": "災害・気候", "conflict_security": "紛争・安全保障",
    "economy_inequality": "経済・格差", "politics_governance": "政治・ガバナンス",
    "public_health": "公衆衛生", "culture_society": "文化・社会",
    "ai_technology": "AI・技術", "human_rights": "人権",
}
CONF_JA = {"high": "高", "medium": "中", "low": "低"}
MARK = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s.*?<!--\s*link:(\S+?)\s*-->", re.M)
# Issue 本文のチェックボックス行を見つける正規表現。行末の目印 <!-- link:ID --> で、
# どのリンク案のチェックかを特定する(目印は GitHub の画面には表示されない)。


ISSUE_LIMIT = 60000
# Issue 本文の長さの上限(文字数)。GitHub の上限は 65,536 文字なので、余裕を見て 6 万で区切り、
# 超える分は次の Issue に分ける。
EVIDENCE_IN_ISSUE = 4
# Issue に並べる根拠の数(リンク案 1 件あたり)。全部は links.json に残るが、確認画面は短く保つ。


def _issue_head(part: int, parts: int) -> list[str]:
    """承認用 Issue の冒頭の説明文。"""
    head = [
        "AI(Claude Haiku 5.5)が、同じ国・同じ週に重なった出来事から「つながり(因果リンク)」の案を作りました。",
        "",
        "**公開してよいものにチェックを付けてください。** チェックを付けるとサイトに反映されます"
        "(外すと非公開に戻ります)。確認が終わったら Issue を閉じてください。チェックのないものは却下として記録されます。",
        "",
        "判断の目安: 仕組みの説明に無理がないか / 根拠の出来事が本当にその分野の話か / 恐怖を煽る書き方になっていないか。",
        "",
    ]
    if parts > 1:
        head.insert(0, f"({part}/{parts})\n")
    return head


def _issue_item(l: dict) -> list[str]:
    """リンク案 1 件ぶんの行(チェックボックス + 仕組み・ほかの要因・根拠)。"""
    country = l["country"].get("ja") or l["country_iso3"]
    out = [f"- [ ] **{country} {l['week']}**: {CAT_JA[l['from']]} → {CAT_JA[l['to']]}"
           f"(確信度 {CONF_JA[l['confidence']]}) <!-- link:{l['id']} -->",
           f"  - 仕組み: {l['mechanism']['ja']}"]
    if l["other_factors"]["ja"]:
        out.append(f"  - ほかの要因: {l['other_factors']['ja']}")
    for e in l["evidence"][:EVIDENCE_IN_ISSUE]:
        title = (e["title"] or {}).get("en") or e["id"]
        link = f"[{e['source']}]({e['url']})" if e.get("url") else e["source"]
        out.append(f"  - 根拠: {e['occurred_at'][:10]} {title} ({link})")
    return out


def issue_bodies(links: list[dict]) -> list[str]:
    """承認用 Issue の本文(Markdown)を作る。リンク案 1 件 = チェックボックス 1 つ。

    長くなりすぎる場合は複数の本文に分けて返す(1 本文 = 1 Issue)。
    """
    items = ["\n".join(_issue_item(l)) for l in links]
    groups, cur, size = [], [], 0
    for it in items:
        if cur and size + len(it) > ISSUE_LIMIT - 2000:  # 2000 = 冒頭の説明文のぶん
            groups.append(cur)
            cur, size = [], 0
        cur.append(it)
        size += len(it) + 1
    if cur:
        groups.append(cur)
    return ["\n".join(_issue_head(i + 1, len(groups)) + g + ["", "<!-- ai-links-review -->"]) + "\n"
            for i, g in enumerate(groups)]


def parse_issue(body: str) -> dict[str, bool]:
    """Issue の本文から {リンク ID: チェック済みか} を読み取る。"""
    return {m.group(2): m.group(1).lower() == "x" for m in MARK.finditer(body)}


def apply_review(data_dir: Path, body: str, closed: bool) -> dict:
    """Issue のチェック状態を proposals.json に反映し、links.json を作り直す。

    - チェック済み → approved(公開)
    - チェックなし → Issue が開いている間は pending のまま、閉じたら rejected
    チェックを外せば approved から戻るので、承認はいつでも取り消せる。
    この Issue に載っていないリンク案には触らない(別の Issue で確認中のものを壊さないため)。
    """
    ticks = parse_issue(body)
    path = data_dir / AI_DIR / "proposals.json"
    doc = _read(path, {"links": []})
    counts = {"approved": 0, "pending": 0, "rejected": 0}
    for p in doc["links"]:
        if p["id"] not in ticks:
            continue
        if ticks[p["id"]]:
            if p.get("status") != "approved":
                p["approved_at"] = _now()
            p["status"] = "approved"
        else:
            p["status"] = "rejected" if closed else "pending"
            p.pop("approved_at", None)
        counts[p["status"]] += 1
    _write(path, doc)
    counts["published"] = publish(data_dir)
    return counts


# ---------- コマンド(GitHub Actions から呼ぶ)----------

def cmd_submit(data_dir: Path, limit: int, dry_run: bool, min_hours: float) -> None:
    """未処理の候補を選んでバッチを送る。

    送らない場合: 前のバッチがまだ終わっていない / 前回の送信から min_hours 時間たっていない
    (ワークフローは答えの取り込みのために 1 日に数回動くが、送信は 1 日 1 回に抑えて
    費用とやすさんの確認の量を一定にするため)/ 月の上限に達した。
    """
    state_path = data_dir / AI_DIR / "state.json"
    state = _read(state_path, {})
    if state.get("pending_batch"):
        print(f"batch {state['pending_batch']['id']} still pending; not submitting")
        return
    last = state.get("last_submitted_at")
    if last and not dry_run:
        hours = (datetime.now(timezone.utc) - datetime.fromisoformat(last.replace("Z", "+00:00"))).total_seconds() / 3600
        if hours < min_hours:
            print(f"last batch sent {hours:.1f} h ago (< {min_hours}); not submitting")
            return
    month = _now()[:7]
    used = state.get("monthly", {}).get(month, 0)
    # 月の上限に達していたら送らない(費用の安全装置)
    limit = min(limit, MONTHLY_CAP - used)
    if limit <= 0:
        print(f"monthly cap reached ({used}/{MONTHLY_CAP}); not submitting")
        return
    cands = _read(data_dir / "analysis" / "link_candidates.json", {"candidates": []})["candidates"]
    events = load_events_by_id(data_dir, {i for c in cands for ids in c["events"].values() for i in ids})
    chosen = select_candidates(cands, state, limit, events)
    requests = {}
    for c in chosen:
        params = build_request(c, events)
        if params:
            # custom_id は英数字・_・- だけが使えるので、候補 ID の ":" を "_" に置き換える
            requests[re.sub(r"[^A-Za-z0-9_-]", "_", c["id"])] = (c, params)
    if not requests:
        print("no new candidates")
        return
    if dry_run:
        for cid, (_, params) in requests.items():
            print(f"--- {cid}\n{params['messages'][0]['content']}\n")
        print(f"dry run: {len(requests)} requests, nothing sent")
        return

    import anthropic  # GitHub Actions でだけ入れるパッケージなので、ここで読み込む
    from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
    from anthropic.types.messages.batch_create_params import Request

    client = anthropic.Anthropic()  # ANTHROPIC_API_KEY(GitHub Secret)を環境変数から読む
    batch = client.messages.batches.create(requests=[
        Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**params))
        for cid, (_, params) in requests.items()])
    state["pending_batch"] = {
        "id": batch.id, "submitted_at": _now(),
        # 答えを受け取ったとき、どの候補(と中身の指紋)への答えかを引けるように残す
        "requests": {cid: {"candidate_id": c["id"], "hash": candidate_hash(c)}
                     for cid, (c, _) in requests.items()},
    }
    state["last_submitted_at"] = _now()
    state.setdefault("monthly", {})[month] = used + len(requests)
    _write(state_path, state)
    print(f"submitted batch {batch.id} with {len(requests)} requests")


def cmd_fetch(data_dir: Path, issue_out: Path | None) -> None:
    """処理中のバッチが終わっていれば答えを取り込み、承認用 Issue の本文を書き出す。"""
    state_path = data_dir / AI_DIR / "state.json"
    state = _read(state_path, {})
    pending = state.get("pending_batch")
    if not pending:
        print("no batch pending")
        return

    import anthropic  # GitHub Actions でだけ入れるパッケージなので、ここで読み込む

    client = anthropic.Anthropic()
    batch = client.messages.batches.retrieve(pending["id"])
    if batch.processing_status != "ended":
        print(f"batch {pending['id']} is {batch.processing_status}; try later")
        return

    cands = {c["id"]: c for c in
             _read(data_dir / "analysis" / "link_candidates.json", {"candidates": []})["candidates"]}
    all_ids = {i for c in cands.values() for ids in c["events"].values() for i in ids}
    events = load_events_by_id(data_dir, all_ids)
    props_path = data_dir / AI_DIR / "proposals.json"
    props = _read(props_path, {"links": []})
    known = {p["id"] for p in props["links"]}
    new_links, errors = [], 0
    for res in client.messages.batches.results(pending["id"]):
        info = pending["requests"].get(res.custom_id)
        cand = cands.get(info["candidate_id"]) if info else None
        # 失敗・期限切れ・途中で切れた答えは捨てる。指紋を記録しないので、次回また聞き直す。
        if cand is None or res.result.type != "succeeded":
            errors += 1
            continue
        msg = res.result.message
        if msg.stop_reason != "end_turn":
            errors += 1
            continue
        text = next((b.text for b in msg.content if b.type == "text"), "")
        try:
            answer = json.loads(text)
        except json.JSONDecodeError:
            errors += 1
            continue
        state.setdefault("asked", {})[cand["id"]] = info["hash"]
        for link in validate_links(answer, cand, events):
            # 同じリンク案がすでにある(承認済みなど)なら、やすさんの判断を上書きしない
            if link["id"] in known:
                continue
            link.update(status="pending", model=MODEL, proposed_at=_now())
            new_links.append(link)
    props["links"] = new_links + props["links"]
    _write(props_path, props)
    state.pop("pending_batch")
    _write(state_path, state)
    print(f"batch {pending['id']}: {len(new_links)} new proposals, {errors} failed answers")
    if issue_out and new_links:
        # Issue の本文を issue-1.md, issue-2.md ... としてフォルダに書き出す(ワークフローが 1 つずつ Issue にする)
        issue_out.mkdir(parents=True, exist_ok=True)
        for i, body in enumerate(issue_bodies(new_links), 1):
            (issue_out / f"issue-{i}.md").write_text(body, encoding="utf-8")
        print(f"issue bodies written to {issue_out}")


def main(argv=None) -> None:
    """コマンドラインの入口。submit / fetch / approve / publish の 4 つ。"""
    ap = argparse.ArgumentParser(description="AI cause-effect link proposals (see module docstring)")
    ap.add_argument("--data", type=Path, default=Path("data"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit", help="send unasked candidates as one Message Batch")
    s.add_argument("--limit", type=int, default=PER_RUN)
    s.add_argument("--dry-run", action="store_true", help="print the prompts, send nothing (no API key needed)")
    s.add_argument("--min-hours", type=float, default=20, help="skip if the last batch was sent less than this ago")
    f = sub.add_parser("fetch", help="store the results of an ended batch as pending proposals")
    f.add_argument("--issue-out", type=Path, help="folder for review issue bodies (issue-N.md) when there are new proposals")
    a = sub.add_parser("approve", help="apply the ticked boxes of a review issue")
    a.add_argument("--body", type=Path, required=True, help="file holding the issue body")
    a.add_argument("--closed", action="store_true", help="the issue is closed: unticked = rejected")
    sub.add_parser("publish", help="rebuild links.json from approved proposals")
    args = ap.parse_args(argv)

    if args.cmd == "submit":
        cmd_submit(args.data, args.limit, args.dry_run, args.min_hours)
    elif args.cmd == "fetch":
        cmd_fetch(args.data, args.issue_out)
    elif args.cmd == "approve":
        print(apply_review(args.data, args.body.read_text(encoding="utf-8"), args.closed))
    else:
        print(f"{publish(args.data)} approved links published")


if __name__ == "__main__":
    sys.exit(main())
