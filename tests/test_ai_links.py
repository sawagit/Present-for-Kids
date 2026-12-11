import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from collector import ai_links  # noqa: E402
import build_site  # noqa: E402


def ev(id_, source, category, level="medium", url="https://example.org/a"):
    """テスト用の出来事を 1 件作る(必要な項目だけ)。"""
    return {"id": id_, "source": source, "category": category, "type": "x", "direction": "worsening",
            "occurred_at": "2026-12-08T00:00:00Z", "confidence": "high" if source != "gdelt" else "low",
            "severity": {"level": level, "value": 1, "unit": "u"}, "title": {"en": f"title {id_}", "ja": None},
            "urls": [url], "location": {"country_iso3": "IND"}}


EVENTS = {e["id"]: e for e in [
    ev("usgs:q1", "usgs", "disaster_climate", "high"),
    ev("gdelt:h1", "gdelt", "public_health"),
    ev("gdelt:c1", "gdelt", "conflict_security"),
    ev("ifrc:p1", "ifrc", "public_health"),
]}
CAND = {"id": "IND:2026-W50", "country_iso3": "IND", "week": "2026-W50", "region": "Asia",
        "subregion": "Southern Asia", "non_news_categories": 1,
        "events": {"disaster_climate": ["usgs:q1"], "public_health": ["gdelt:h1", "ifrc:p1"],
                   "conflict_security": ["gdelt:c1"]}}


def link(a, b, evidence, conf="high"):
    """AI の答えの中のリンク 1 件(structured outputs の形)。"""
    return {"from": a, "to": b, "confidence": conf, "mechanism_ja": "しくみ", "mechanism_en": "how",
            "other_factors_ja": "ほか", "other_factors_en": "other", "evidence": evidence}


class AiLinksTest(unittest.TestCase):
    """collector/ai_links.py のテスト。API は呼ばず、答えを手で作って検査・承認の流れを確かめる。"""

    def test_select_skips_news_only_and_already_asked(self):
        """GDELT だけの候補と、同じ中身で聞き済みの候補は選ばれず、規模の大きい一次情報を含む候補が先に来ることを確かめる。"""
        news_only = dict(CAND, id="A:1", non_news_categories=0)
        small = dict(CAND, id="B:1", events={"disaster_climate": ["usgs:small"], "public_health": ["gdelt:h1"]})
        events = dict(EVENTS, **{"usgs:small": ev("usgs:small", "usgs", "disaster_climate", "low")})
        asked = dict(CAND, id="C:1")
        state = {"asked": {"C:1": ai_links.candidate_hash(asked)}}
        got = ai_links.select_candidates([news_only, small, asked, CAND], state, 10, events)
        self.assertEqual([c["id"] for c in got], ["IND:2026-W50", "B:1"])

    def test_request_limits_categories_and_evidence_to_input(self):
        """出力の形(JSON スキーマ)で、分野と根拠 ID がこの候補にある値だけに限られることを確かめる。"""
        params = ai_links.build_request(CAND, EVENTS)
        item = params["output_config"]["format"]["schema"]["properties"]["links"]["items"]["properties"]
        self.assertEqual(set(item["from"]["enum"]), set(CAND["events"]))
        self.assertEqual(set(item["evidence"]["items"]["enum"]), set(EVENTS))
        self.assertEqual(params["model"], "claude-haiku-5-5")

    def test_validate_rules(self):
        """根拠が両側にない・一次情報がない・同じ分野どうし・重複、のリンクが捨てられることを確かめる。"""
        answer = {"links": [
            link("disaster_climate", "public_health", ["usgs:q1", "ifrc:p1"]),          # 残る
            link("disaster_climate", "public_health", ["usgs:q1", "gdelt:h1"]),         # 重複 → 捨てる
            link("conflict_security", "public_health", ["gdelt:c1", "gdelt:h1"]),       # 一次情報なし → 捨てる
            link("disaster_climate", "conflict_security", ["usgs:q1"]),                  # 結果側の根拠なし → 捨てる
            link("public_health", "public_health", ["ifrc:p1"]),                         # 同じ分野 → 捨てる
            link("disaster_climate", "conflict_security", ["usgs:q1", "gdelt:c1", "nope"], "low"),  # 残る(nope は無視)
        ]}
        got = ai_links.validate_links(answer, CAND, EVENTS)
        self.assertEqual([g["id"] for g in got],
                         ["IND:2026-W50:disaster_climate>public_health", "IND:2026-W50:disaster_climate>conflict_security"])
        self.assertEqual(got[0]["country"], {"ja": "インド", "en": "India"})
        self.assertEqual([e["id"] for e in got[1]["evidence"]], ["usgs:q1", "gdelt:c1"])
        self.assertNotIn("summary", got[0]["evidence"][0])  # 本文・要約は保存しない

    def test_issue_roundtrip_and_review(self):
        """Issue の本文を作り、チェックを付けて反映すると、承認したものだけが links.json に出ることを確かめる。"""
        links = ai_links.validate_links({"links": [
            link("disaster_climate", "public_health", ["usgs:q1", "ifrc:p1"]),
            link("disaster_climate", "conflict_security", ["usgs:q1", "gdelt:c1"], "medium"),
        ]}, CAND, EVENTS)
        for l in links:
            l.update(status="pending", model=ai_links.MODEL, proposed_at="2026-12-11T00:00:00Z")
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            ai_links._write(data / "ai" / "proposals.json", {"links": links})
            (body,) = ai_links.issue_bodies(links)
            self.assertEqual(ai_links.parse_issue(body), {l["id"]: False for l in links})
            ticked = body.replace("- [ ] **インド 2026-W50**: 災害・気候 → 公衆衛生", "- [x] **インド 2026-W50**: 災害・気候 → 公衆衛生")
            counts = ai_links.apply_review(data, ticked, closed=False)
            self.assertEqual((counts["approved"], counts["pending"], counts["published"]), (1, 1, 1))
            pub = json.loads((data / "ai" / "links.json").read_text(encoding="utf-8"))
            self.assertEqual([l["id"] for l in pub["links"]], [links[0]["id"]])
            self.assertNotIn("status", pub["links"][0])
            # Issue を閉じると、チェックのないものは却下になる。チェックを外すと承認も取り消される。
            counts = ai_links.apply_review(data, body, closed=True)
            self.assertEqual((counts["approved"], counts["rejected"], counts["published"]), (0, 2, 0))

    def test_issue_split_when_long(self):
        """本文が長すぎるときは複数の Issue に分け、すべてのリンク案が 1 回ずつ載ることを確かめる。"""
        base = ai_links.validate_links({"links": [link("disaster_climate", "public_health", ["usgs:q1", "ifrc:p1"])]}, CAND, EVENTS)[0]
        many = [dict(base, id=f"X:{i}", mechanism={"ja": "あ" * 900, "en": "a"}) for i in range(150)]
        bodies = ai_links.issue_bodies(many)
        self.assertGreater(len(bodies), 1)
        self.assertTrue(all(len(b) < 65536 for b in bodies))
        ids = [k for b in bodies for k in ai_links.parse_issue(b)]
        self.assertEqual(ids, [m["id"] for m in many])

    def test_site_build_hides_unapproved(self):
        """サイトの組み立てで、承認前の案(proposals.json)と state.json が公開されないことを確かめる。"""
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "site").mkdir()
            (tmp / "site" / "index.html").write_text("x", encoding="utf-8")
            for name in ("links.json", "proposals.json", "state.json"):
                p = tmp / "data" / "ai" / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("{}", encoding="utf-8")
            build_site.build(tmp / "site", tmp / "data", tmp / "out")
            self.assertEqual(sorted(p.name for p in (tmp / "out" / "data" / "ai").iterdir()), ["links.json"])


if __name__ == "__main__":
    unittest.main()
