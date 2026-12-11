# Present for Kids

世界で起きている危機(紛争、災害、人権、経済・格差、公衆衛生、文化・分断、AI・技術、政治)が、互いにどうつながっているかを俯瞰するための非営利サイトです。存在価値は「未来の子供たちを幸せにするための理解を得ること」です。

A non-profit site that shows how the world's crises (conflict, disasters, human rights, economy and inequality, public health, culture and division, AI and technology, politics) connect to each other. Its purpose: *understanding that helps make the future better for children.*

## 現在の段階 / Status

Phase 0: データ収集の基盤(完了)。Phase 1: 地図とタイムラインの表示(`site/`)。サーバーとデータベースを持たず、GitHub Actions が公開データを取得して `data/` に静的 JSON として保存します(月額 0 円)。AI による分類・日英要約・因果リンク抽出は次の段階です。

Phase 0: the collection pipeline. No server, no database: GitHub Actions fetches open data and commits static JSON under `data/`. AI classification, Japanese/English summaries and cause-effect links come next.

## データソース / Sources

| source | 内容 / what | 頻度 / cadence | 種類 / kind | ライセンス / license |
|---|---|---|---|---|
| [USGS](https://earthquake.usgs.gov/earthquakes/feed/) | M4.5 以上の地震 / earthquakes M4.5+ | hourly | events | public domain |
| [GDACS](https://www.gdacs.org/) | 災害アラート(台風・洪水・火山・干ばつ・山火事) / disaster alerts | hourly | events | free, attribution |
| [GDELT 2.0](https://www.gdeltproject.org/) | 報道から機械抽出した紛争・抗議・支援・停戦 / news-coded events incl. aid and ceasefires | daily | events | free, attribution |
| [IFRC GO](https://go.ifrc.org/) | 赤十字が対応する緊急事態(感染症・人の移動・社会不安・食料不安・災害) / Red Cross emergencies incl. epidemics, population movement, unrest, food insecurity | daily | events | free, attribution |
| [WHO DON](https://www.who.int/emergencies/disease-outbreak-news) | WHO の疾病アウトブレイクニュース(題名とリンク) / WHO Disease Outbreak News (title + link) | daily | events | free, attribution |
| [UNHCR](https://www.unhcr.org/refugee-statistics/) | 出身国別の難民・避難民数 / displaced people by origin | weekly | indicators | free, attribution |

記事や報告書の本文は保存しません。メタデータとリンクだけを持ちます。座標は約 1 km に丸めます。
We never store article or report bodies, only metadata and links. Coordinates are rounded to about 1 km.

## データ形式 / Data layout

```
data/
  events/<source>/<YYYY-MM>.json      # Event の配列(1 行 1 件)
  indicators/<source>/<period>.json   # Indicator の配列
  status.json                         # ソースごとの最終実行結果
  analysis/country_weeks.json         # 国 × 週 × 分野の集計(地図の色分け・タイムライン用)
  analysis/link_candidates.json       # 同じ国・同じ週に複数分野の危機が重なった「つながり候補」
  ai/proposals.json                   # AI が出した因果リンクの案と、その状態(未確認/承認/却下)。サイトには載せない
  ai/links.json                       # 人が承認した因果リンクだけ。サイトの「つながり」ページが読む
  ai/state.json                       # 処理中のバッチ、問い合わせ済みの候補、月ごとの利用回数
```

`analysis/` は収集のたびに作り直します。つながり候補は「同じ場所・同じ時期に起きた」というだけで、因果を意味しません。AI 段階が根拠つきの因果リンク案を出し、人が承認してから公開します。USGS と GDACS が同じ地震を報じた場合は 1 件として数えます(`same_event`)。
`analysis/` is rebuilt on every run. A link candidate only means "same country, same week, different categories", not a cause; the AI stage proposes cause-effect links with evidence and a person approves them before publication.

Event の主なフィールド / main Event fields (see `collector/schema.py`):

- `category`: 8 分野のどれか / one of 8 categories
- `direction`: `worsening` / `improving` / `turning_point` / `neutral`(改善も同じ重さで集める / improvements are collected too)
- `title`, `summary`: `{"en": ..., "ja": ...}`(日本語は AI 段階で埋める / Japanese is filled by the AI stage)
- `confidence`: `high`(一次機関)/ `medium`(編集済み二次)/ `low`(報道からの機械抽出)
- `location`: `lat`, `lon`(約 1 km に丸め)、`place`、`country_iso3`、`region` / `subregion`(国連 M49 の地域名、例 `Africa` / `Eastern Africa`)。全ソースで ISO3 にそろえるので、ソースをまたいで国・地域で結びつけられます / every source is resolved to ISO3 + UN M49 region so events can be joined across sources
- `severity`, `urls`(出典は必須 / a source link is required), `attrs`
- `schema`: 形式のバージョン。2 で `region` / `subregion` を追加し、GDELT の `id` を「日付・種類・場所」から作る安定した値に変更(日次の再取得で重複しない)。古いファイルは次の収集時に自動で更新されます / version 2 adds region fields and stable GDELT ids; stored files are upgraded automatically on the next run

国と地域の対応表は `collector/countries.json`(ISO 3166、GDELT が使う FIPS 10-4、国連 M49 地域、CLDR の日英国名)。`tools/build_countries.py` で再生成します。

## サイト / Site (Phase 1)

`site/` は収集データを世界地図と日ごとのタイムラインで見せる静的サイトです(フレームワークなし、[MapLibre GL JS](https://maplibre.org/) を同梱)。分野・向き(悪化/改善/転換点)・期間で絞り込めます。報道からの機械抽出(GDELT)は輪郭だけの点で示し、非表示にもできます。UNHCR の避難者数(出身国別)で国を塗り分ける表示もあります。日本語と英語に対応しています。

`site/` is a static viewer: a world map and a daily timeline of the collected events, filterable by category, direction and period, in Japanese and English. No framework; MapLibre GL JS and a Natural Earth country outline (public domain) are vendored, so no third-party CDN or tile server is contacted.

```sh
python scripts/build_site.py               # site/ + data/ + data/manifest.json -> _site/
python -m http.server -d _site 8000        # http://localhost:8000
```

`.github/workflows/pages.yml` が収集のたびに GitHub Pages へ公開します。初回だけ Settings > Pages の Source を「GitHub Actions」にしてください。
`.github/workflows/pages.yml` publishes to GitHub Pages after every collection run. One-time setup: Settings > Pages > Source: "GitHub Actions".

## つながり(因果リンク)/ Connections (AI stage)

`site/connections.html` は 8 つの分野を円に並べ、「ある分野の出来事が別の分野にどう影響したか」を矢印で示します。各リンクには仕組みの説明(日英)、ほかに影響していそうな要因、根拠の出来事(出典リンク)、確信度(高/中/低、低は既定で非表示)が付きます。

1. `.github/workflows/ai-links.yml` が毎日、つながり候補のうち一次情報(USGS・GDACS・IFRC・WHO)を含むものを最大 30 件、Claude Haiku 5.5 に Message Batch(半額)で送ります(`collector/ai_links.py`)。答えは JSON スキーマで形を固定し、根拠は入力にある出来事 ID だけ、一次情報の根拠が 1 件以上、原因側・結果側の両方に根拠があるものだけを残します。
2. 新しいリンク案は、ラベル `ai-links` の Issue にチェックボックスとして並びます。持ち主がチェックを付けると `ai-approve.yml` が `data/ai/links.json` に反映し、サイトに出ます(外すと非公開に戻り、Issue を閉じるとチェックのないものは却下として記録)。
3. 費用の目安は月 100 円未満。月 1,200 件で自動的に止まります。`ANTHROPIC_API_KEY` を Actions の Secret に登録するまでは何もしません。

`site/connections.html` draws the eight categories on a circle with arrows for approved cause-effect links (mechanism in Japanese and English, other contributing factors, supporting events with source links, confidence; low confidence hidden by default). Links are proposed daily by Claude Haiku 5.5 through the Message Batches API and published only after the owner ticks them in a GitHub issue.

```sh
python -m collector.ai_links submit --dry-run --limit 3   # AI に送る質問を表示するだけ(API キー不要)
```

## 動かし方 / Running locally

Python 3.11+ だけで動きます(外部ライブラリなし)。/ Standard library only.

```sh
python -m unittest discover -s tests            # オフラインのテスト / offline tests
python -m collector.run --all --dry-run         # 全ソースを取得して検証、書き込みなし
python -m collector.run --cadence hourly        # usgs + gdacs を data/ に保存
```

## 自動実行 / Automation

- `.github/workflows/ci.yml`: プッシュと PR ごとにテストと全ソースの取得検証 / tests + live fetch check on every push and PR
- `.github/workflows/collect.yml`: 毎時・日次・週次で収集し `data/` をコミット。失敗したソースがあると実行が赤くなり、GitHub からメールが届きます / scheduled collection; a failed source turns the run red and GitHub emails the owner

ReliefWeb は API に組織メールでの承認が必要なため 2026-12 に採用をやめ、IFRC GO と WHO DON で置き換えました(どちらも登録不要)。
ReliefWeb was dropped in 2026-12 (its API needs an approved organisational appname); IFRC GO and WHO DON replace it and need no key.
