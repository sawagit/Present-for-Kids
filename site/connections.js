/* Present for Kids: 危機の相互関係(つながり)のページ
 *
 * data/ai/links.json(AI が案を作り、やすさんが承認した因果リンクだけが入っている)を読み、
 * 8 つの分野を円の上に並べ、「ある分野の出来事が別の分野にどう影響したか」を矢印で示す。
 * 矢印や分野を選ぶと、右の一覧に国・週・仕組みの説明・ほかの要因・根拠(出典リンク)が出る。
 *
 * 設計の方針:
 * - 地図のページ(app.js)と同じく、ビルド工程もライブラリも使わない。グラフは SVG を直接描く
 *   (ノードが 8 つだけなので、グラフ描画ライブラリを同梱するほどの規模ではない)。
 * - 承認前の案(proposals.json)は読まない。公開前に人が確かめる決まりのため。
 * - 確信度「低」は既定で表示しない(2026-11-01 の決定)。チェックで表示できる。
 * - 1 つの原因に寄せない: 一覧の各項目に、同じ国・同じ週に同じ結果につながった「ほかの要因」を並べて出す。
 * - 怖がらせない: 赤一色で警告するような見せ方はせず、分野の色と落ち着いた言葉で仕組みを説明する。
 */
(() => {
  'use strict';

  // 分野の一覧と色の枠(--c1〜--c8)。app.js の CATS と同じ並び・同じ色にする(ページが変わっても分野の色が変わらないように)。
  // 並び順は円の上の配置にも使う。隣どうしの色が見分けやすい順番として検証済みなので入れ替えない。
  const CATS = [
    { id: 'disaster_climate', slot: 'c1', ja: '災害・気候', en: 'Disasters & climate' },
    { id: 'conflict_security', slot: 'c2', ja: '紛争・安全保障', en: 'Conflict & security' },
    { id: 'economy_inequality', slot: 'c3', ja: '経済・格差', en: 'Economy & inequality' },
    { id: 'politics_governance', slot: 'c4', ja: '政治・ガバナンス', en: 'Politics & governance' },
    { id: 'public_health', slot: 'c5', ja: '公衆衛生', en: 'Public health' },
    { id: 'culture_society', slot: 'c6', ja: '文化・社会', en: 'Culture & society' },
    { id: 'ai_technology', slot: 'c7', ja: 'AI・技術', en: 'AI & technology' },
    { id: 'human_rights', slot: 'c8', ja: '人権', en: 'Human rights' },
  ];
  const CAT = Object.fromEntries(CATS.map((c) => [c.id, c]));

  // 確信度の 3 段階。既定でオンにするのは高・中だけ(低は「可能性がある程度」なので、見たい人だけが表示する)。
  const CONFS = [
    { id: 'high', on: true, ja: '高', en: 'High', tip: { ja: '一次情報の裏付けがあり、よく知られた仕組み', en: 'Backed by a primary source and a well-known mechanism' } },
    { id: 'medium', on: true, ja: '中', en: 'Medium', tip: { ja: 'もっともらしいが、裏付けが間接的', en: 'Plausible, but the support is indirect' } },
    { id: 'low', on: false, ja: '低', en: 'Low', tip: { ja: '可能性がある程度。確かめる価値があるもの', en: 'Only a possibility worth checking' } },
  ];
  const CONF = Object.fromEntries(CONFS.map((c) => [c.id, c]));

  // 出典の表示名(根拠の一覧で使う)
  const SOURCES = { usgs: 'USGS', gdacs: 'GDACS', gdelt: 'GDELT', ifrc: 'IFRC GO', who: 'WHO', unhcr: 'UNHCR' };

  // 地域(国連 M49 の大地域)の日本語名。地域の絞り込みに使う。
  const REGIONS = { Africa: 'アフリカ', Americas: '南北アメリカ', Asia: 'アジア', Europe: 'ヨーロッパ', Oceania: 'オセアニア' };

  // 画面の文言(日本語 / 英語)。HTML の data-i18n 属性のキーと対応する。
  const T = {
    ja: {
      tagline: '未来の子供たちのために、世界でいま起きていることを俯瞰する',
      navMap: '地図とタイムライン', navLinks: 'つながり', aboutLink: '❓ このサイトについて',
      title: '危機はどうつながっているの？',
      intro: 'ある場所で起きたことが、別の問題のきっかけになることがあります。たとえば大きな地震で家を失った人が避難所に集まると、病気が広がりやすくなります。この図は、同じ国・同じ週に起きた出来事のあいだに、そうした「つながり」がありそうなものを矢印で示しています。',
      caution: '同じ時期に起きたことが、いつも原因と結果とは限りません。ここにあるのは AI が根拠の出来事を示して提案し、人が確かめたものだけです。一つの出来事には、たいてい複数の原因があります。',
      confidence: '確信度', region: '地域', allRegions: 'すべての地域',
      graphHint: '矢印は「原因になりうる分野 → 影響を受けた分野」です。太いほど、そのつながりが多く見つかっています。分野や矢印を選ぶと、そのつながりの説明だけが一覧に出ます。',
      showAll: 'すべて表示',
      listAll: (n) => `つながり ${n} 件`,
      listNode: (c, n) => `${c} に関わるつながり ${n} 件`,
      listEdge: (a, b, n) => `${a} → ${b} ${n} 件`,
      empty: 'まだ確かめ終わったつながりはありません。AI の案を人が確認したものから、順に載せていきます。',
      emptyFilter: 'この条件に当てはまるつながりはありません。確信度や地域を変えてみてください。',
      loadError: 'データを読み込めませんでした。時間をおいて再読み込みしてください。',
      conf: '確信度', mechanism: 'しくみ', otherFactors: 'ほかに影響していそうなこと',
      parallel: '同じ週に、ほかにもつながった分野', evidence: (n) => `根拠の出来事 ${n} 件`, open: '出典を開く',
      week: (y, w, a, b) => `${y}年 第${w}週（${a}〜${b}）`,
      md: (d) => `${d.getUTCMonth() + 1}/${d.getUTCDate()}`,
      method: 'つくり方: 公開データ(USGS、GDACS、IFRC GO、WHO、GDELT)から、同じ国・同じ週に別の分野の出来事が重なった組を選び、AI(Anthropic の Claude)に「つながりのしくみ」と根拠の出来事、確信度を提案させています。根拠には公的機関などの一次情報を必ず 1 件以上含めます。提案はサイト運営者が一つずつ確かめ、承認したものだけを載せています。記事の本文は保存せず、見出しとリンクだけを載せています。',
      updated: (s) => `最終更新: ${s}`,
      nodeLinks: (n) => `${n} 件`,
      toDark: '🌙 暗い表示', toLight: '☀️ 明るい表示',
    },
    en: {
      tagline: 'Seeing what is happening in the world, for the children of the future',
      navMap: 'Map & timeline', navLinks: 'Connections', aboutLink: '❓ About',
      title: 'How do crises connect?',
      intro: 'Something that happens in one place can set off a different problem. For example, when a big earthquake destroys homes and people crowd into shelters, illness can spread more easily. This chart draws an arrow where events in the same country and week seem to be connected in that way.',
      caution: 'Things that happen at the same time are not always cause and effect. Every connection here was proposed by AI with the events it is based on, and checked by a person. Most events have more than one cause.',
      confidence: 'Confidence', region: 'Region', allRegions: 'All regions',
      graphHint: 'Arrows point from the area that may have caused something to the area it affected. Thicker arrows mean more connections found. Pick an area or an arrow to list only those connections.',
      showAll: 'Show all',
      listAll: (n) => `${n} connections`,
      listNode: (c, n) => `${n} connections involving ${c}`,
      listEdge: (a, b, n) => `${a} → ${b}: ${n}`,
      empty: 'No connections have been checked yet. They appear here once a person has reviewed the AI proposals.',
      emptyFilter: 'No connections match. Try another confidence level or region.',
      loadError: 'Could not load the data. Please reload in a while.',
      conf: 'Confidence', mechanism: 'How', otherFactors: 'Other things that probably matter',
      parallel: 'Other areas connected the same week', evidence: (n) => `${n} supporting events`, open: 'source',
      week: (y, w, a, b) => `Week ${w}, ${y} (${a}–${b})`,
      md: (d) => `${d.toLocaleString('en', { month: 'short', timeZone: 'UTC' })} ${d.getUTCDate()}`,
      method: 'How this is made: from open data (USGS, GDACS, IFRC GO, WHO, GDELT) we pick cases where events of different kinds happened in the same country and week, and ask an AI (Anthropic’s Claude) to propose the mechanism, the supporting events and a confidence level. At least one supporting event must come from an official or primary source. The site editor checks every proposal; only approved ones are shown. We never store article text, only headlines and links.',
      updated: (s) => `Last updated: ${s}`,
      nodeLinks: (n) => `${n}`,
      toDark: '🌙 Dark', toLight: '☀️ Light',
    },
  };

  // ---------- 画面の状態 ----------
  const state = {
    lang: 'ja',
    confs: new Set(CONFS.filter((c) => c.on).map((c) => c.id)),
    region: '', // '' = すべての地域
    sel: null, // 選んでいるもの: null / {node: 分野} / {from: 分野, to: 分野}
  };
  let links = []; // 承認済みのつながり(links.json の中身)
  let generatedAt = null;
  let loadFailed = false;

  const $ = (id) => document.getElementById(id);
  const t = (k) => T[state.lang][k];
  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  // HTML に差し込む文字列のエスケープ。AI の文章や見出しは必ずこれに通す。
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  // 出典リンクは http/https のものだけ使う(javascript: などの危険なリンクを防ぐ)
  const safeUrl = (u) => (/^https?:\/\//i.test(u || '') ? u : null);
  const catName = (id) => (CAT[id] ? CAT[id][state.lang] : id);
  const txt = (o) => (o ? o[state.lang] || o.en || o.ja || '' : '');
  const SVG = 'http://www.w3.org/2000/svg';

  // ---------- 言語とテーマ(地図のページと同じ保存先を使い、ページをまたいで設定を引き継ぐ)----------
  function initLang() {
    const q = new URLSearchParams(location.search).get('lang');
    let saved = null;
    try { saved = localStorage.getItem('pfk-lang'); } catch (_) { /* 保存領域が使えない */ }
    const nav = (navigator.language || '').toLowerCase().startsWith('ja') ? 'ja' : 'en';
    state.lang = ['ja', 'en'].includes(q) ? q : ['ja', 'en'].includes(saved) ? saved : nav;
    document.querySelectorAll('.lang button').forEach((b) => {
      b.addEventListener('click', () => {
        state.lang = b.dataset.lang;
        try { localStorage.setItem('pfk-lang', state.lang); } catch (_) { /* 保存できなくても表示は続ける */ }
        renderAll();
      });
    });
  }
  // 最初は必ず明るいテーマ(子どもが見るサイトとして、暗い画面は不穏な印象が強いため。app.js と同じ方針)。
  function initTheme() {
    let saved = null;
    try { saved = localStorage.getItem('pfk-theme'); } catch (_) { /* 保存領域が使えない */ }
    document.documentElement.dataset.theme = saved === 'dark' ? 'dark' : 'light';
    $('theme-btn').addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      try { localStorage.setItem('pfk-theme', next); } catch (_) { /* 保存できなくても表示は続ける */ }
      renderAll(); // グラフの色は CSS 変数から読むので描き直す
    });
  }
  function applyLang() {
    document.documentElement.lang = state.lang;
    document.querySelectorAll('[data-i18n]').forEach((el) => { el.textContent = t(el.dataset.i18n); });
    document.querySelectorAll('.lang button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === state.lang)));
    $('theme-btn').textContent = document.documentElement.dataset.theme === 'dark' ? t('toLight') : t('toDark');
  }

  // ISO 週("2026-W49")を「2026年 第49週(12/1〜12/7)」のような表示にする。週は月曜始まり(UTC)。
  function weekLabel(week) {
    const m = /^(\d{4})-W(\d{2})$/.exec(week || '');
    if (!m) return week || '';
    const y = +m[1]; const w = +m[2];
    const jan4 = Date.UTC(y, 0, 4); // 1月4日を含む週が第1週(ISO 8601 の決まり)
    const monday = jan4 - ((new Date(jan4).getUTCDay() + 6) % 7) * 86400000 + (w - 1) * 7 * 86400000;
    const md = t('md');
    return t('week')(y, w, md(new Date(monday)), md(new Date(monday + 6 * 86400000)));
  }

  // ---------- 絞り込み ----------
  // 確信度と地域で絞ったつながり(グラフの矢印に使う)
  function filtered() {
    return links.filter((l) => state.confs.has(l.confidence) && (!state.region || l.region === state.region));
  }
  // さらに「選んでいる分野・矢印」で絞ったもの(右の一覧に使う)
  function selected(list) {
    const s = state.sel;
    if (!s) return list;
    if (s.node) return list.filter((l) => l.from === s.node || l.to === s.node);
    return list.filter((l) => l.from === s.from && l.to === s.to);
  }

  // ---------- 操作パネル ----------
  function renderControls() {
    const box = $('conf-filters');
    box.innerHTML = '';
    for (const c of CONFS) {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'chip conf-chip';
      b.dataset.conf = c.id;
      b.title = c.tip[state.lang];
      b.setAttribute('aria-pressed', String(state.confs.has(c.id)));
      b.innerHTML = `<span class="conf-badge conf-${c.id}">${esc(c[state.lang])}</span><span class="n">${links.filter((l) => l.confidence === c.id).length}</span>`;
      b.addEventListener('click', () => {
        if (state.confs.has(c.id)) state.confs.delete(c.id); else state.confs.add(c.id);
        renderAll();
      });
      box.appendChild(b);
    }
    // 地域の選択肢は、実際にデータがある地域だけを出す
    const sel = $('region');
    const regions = [...new Set(links.map((l) => l.region).filter(Boolean))].sort();
    sel.innerHTML = `<option value="">${esc(t('allRegions'))}</option>` +
      regions.map((r) => `<option value="${esc(r)}">${esc(state.lang === 'ja' ? REGIONS[r] || r : r)}</option>`).join('');
    sel.value = state.region;
  }

  // ---------- グラフ(SVG)----------
  // 8 つの分野を円周上に置き、分野どうしの矢印を描く。
  // 矢印の太さ = その向きのつながりの件数(平方根で太らせ、件数の多い 1 本だけが極端に太くならないようにする)。
  // 矢印は少し曲げて描く。A→B と B→A が両方あるときに重ならず、両方向の矢印として読めるようにするため。
  function renderGraph() {
    const box = $('graph');
    box.innerHTML = '';
    const W = 720; const H = 580; const R = 205; const cx = W / 2; const cy = H / 2 + 4;
    const svg = document.createElementNS(SVG, 'svg');
    svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', t('title'));
    // 何もないところを押したら選択を外す
    svg.addEventListener('click', (e) => { if (e.target === svg) { state.sel = null; renderAll(); } });

    // 分野の位置(12 時の位置から時計回り)
    const pos = {};
    CATS.forEach((c, i) => {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / CATS.length;
      pos[c.id] = { x: cx + R * Math.cos(a), y: cy + R * Math.sin(a), a };
    });

    // 向きごとに件数を数える
    const list = filtered();
    const edges = new Map();
    for (const l of list) {
      const k = `${l.from}>${l.to}`;
      edges.set(k, (edges.get(k) || 0) + 1);
    }
    const degree = {};
    for (const l of list) { degree[l.from] = (degree[l.from] || 0) + 1; degree[l.to] = (degree[l.to] || 0) + 1; }
    const s = state.sel;
    const NODE_R = 30;

    // 矢印(先に描いて、分野の丸の下に来るようにする)
    for (const [k, n] of edges) {
      const [a, b] = k.split('>');
      const p = pos[a]; const q = pos[b];
      // 曲線の制御点: 2 点の中点から、線に垂直な方向へずらす(向きによって左右が逆になるので A→B と B→A が分かれる)
      const mx = (p.x + q.x) / 2; const my = (p.y + q.y) / 2;
      const dx = q.x - p.x; const dy = q.y - p.y; const len = Math.hypot(dx, dy);
      const bend = 0.18 * len;
      const c1 = { x: mx - (dy / len) * bend, y: my + (dx / len) * bend };
      // 線の端を丸の外側で止める(矢じりが丸に隠れないように)
      const end = towards(q, c1, NODE_R + 6);
      const start = towards(p, c1, NODE_R + 2);
      const width = 2 + 2.5 * Math.sqrt(n);
      const color = css(`--${CAT[a].slot}`);
      const active = !s || (s.node && (s.node === a || s.node === b)) || (s.from === a && s.to === b);
      const g = document.createElementNS(SVG, 'g');
      g.setAttribute('class', `cx-edge${active ? '' : ' dim'}${s && s.from === a && s.to === b ? ' on' : ''}`);
      g.setAttribute('tabindex', '0');
      g.setAttribute('role', 'button');
      const label = `${catName(a)} → ${catName(b)} (${n})`;
      g.setAttribute('aria-label', label);
      const path = document.createElementNS(SVG, 'path');
      path.setAttribute('d', `M${start.x},${start.y} Q${c1.x},${c1.y} ${end.x},${end.y}`);
      path.setAttribute('stroke', color);
      path.setAttribute('stroke-width', width);
      path.setAttribute('fill', 'none');
      path.setAttribute('stroke-linecap', 'round');
      // 押しやすさのため、見えない太い線を重ねる(細い矢印でも指で選べるように)
      const hit = path.cloneNode();
      hit.setAttribute('stroke', 'transparent');
      hit.setAttribute('stroke-width', Math.max(16, width + 10));
      hit.setAttribute('pointer-events', 'stroke'); // 透明でも線の上なら押せるようにする
      // 矢じり: 終点で、制御点から終点へ向かう向きの三角形
      const ang = Math.atan2(end.y - c1.y, end.x - c1.x);
      const hl = 8 + width; const hw = 5 + width * 0.6;
      const tip = { x: end.x + Math.cos(ang) * 4, y: end.y + Math.sin(ang) * 4 };
      const head = document.createElementNS(SVG, 'path');
      head.setAttribute('d', `M${tip.x},${tip.y} L${tip.x - hl * Math.cos(ang) + hw * Math.sin(ang)},${tip.y - hl * Math.sin(ang) - hw * Math.cos(ang)} L${tip.x - hl * Math.cos(ang) - hw * Math.sin(ang)},${tip.y - hl * Math.sin(ang) + hw * Math.cos(ang)} Z`);
      head.setAttribute('fill', color);
      const title = document.createElementNS(SVG, 'title');
      title.textContent = label;
      g.append(title, path, head, hit);
      const pick = () => { state.sel = s && s.from === a && s.to === b ? null : { from: a, to: b }; renderAll(); };
      g.addEventListener('click', pick);
      g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
      svg.appendChild(g);
    }

    // 分野の丸と名前
    for (const c of CATS) {
      const p = pos[c.id];
      const d = degree[c.id] || 0;
      const active = !s || (s.node ? s.node === c.id : s.from === c.id || s.to === c.id);
      const g = document.createElementNS(SVG, 'g');
      g.setAttribute('class', `cx-node${d ? '' : ' none'}${active ? '' : ' dim'}${s && s.node === c.id ? ' on' : ''}`);
      g.setAttribute('tabindex', '0');
      g.setAttribute('role', 'button');
      g.setAttribute('aria-label', `${c[state.lang]} (${d})`);
      const circle = document.createElementNS(SVG, 'circle');
      circle.setAttribute('cx', p.x); circle.setAttribute('cy', p.y); circle.setAttribute('r', NODE_R);
      circle.setAttribute('fill', css(`--${c.slot}`));
      const num = document.createElementNS(SVG, 'text');
      num.setAttribute('x', p.x); num.setAttribute('y', p.y + 5);
      num.setAttribute('class', 'cx-num');
      num.textContent = d ? String(d) : '';
      // 名前は円の外側に置く(上半分の分野は丸の上、下半分は丸の下)
      const lab = document.createElementNS(SVG, 'text');
      const below = Math.sin(p.a) > 0.2;
      lab.setAttribute('x', p.x + Math.cos(p.a) * 8);
      lab.setAttribute('y', below ? p.y + NODE_R + 24 : p.y - NODE_R - 10);
      lab.setAttribute('class', 'cx-label');
      lab.textContent = c[state.lang];
      g.append(circle, num, lab);
      const pick = () => { state.sel = s && s.node === c.id ? null : { node: c.id }; renderAll(); };
      g.addEventListener('click', pick);
      g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); pick(); } });
      svg.appendChild(g);
    }
    box.appendChild(svg);
  }
  // 点 p から点 q の方向へ dist だけ進んだ点(線の端を丸の縁で止めるのに使う)
  function towards(p, q, dist) {
    const dx = q.x - p.x; const dy = q.y - p.y; const len = Math.hypot(dx, dy) || 1;
    return { x: p.x + (dx / len) * dist, y: p.y + (dy / len) * dist };
  }

  // ---------- 一覧 ----------
  function renderList() {
    const all = filtered();
    const list = selected(all);
    const s = state.sel;
    $('list-title').textContent = !s ? t('listAll')(list.length)
      : s.node ? t('listNode')(catName(s.node), list.length)
        : t('listEdge')(catName(s.from), catName(s.to), list.length);
    $('clear').hidden = !s;
    const ol = $('link-list');
    if (loadFailed) { ol.innerHTML = `<li class="cx-empty">${esc(t('loadError'))}</li>`; return; }
    if (!links.length) { ol.innerHTML = `<li class="cx-empty">${esc(t('empty'))}</li>`; return; }
    if (!list.length) { ol.innerHTML = `<li class="cx-empty">${esc(t('emptyFilter'))}</li>`; return; }
    ol.innerHTML = list.map((l) => {
      // 同じ国・同じ週に、同じ結果の分野へつながったほかの要因(1 つの原因に寄せずに並べて見せる)
      const others = links.filter((o) => o.candidate_id === l.candidate_id && o.to === l.to && o.from !== l.from
        && state.confs.has(o.confidence)).map((o) => catName(o.from));
      const ev = (l.evidence || []).map((e) => {
        const u = safeUrl(e.url);
        const title = txt(e.title) || e.id;
        return `<li><span class="dot" style="color:var(--${CAT[e.category] ? CAT[e.category].slot : 'text-muted'});background:var(--${CAT[e.category] ? CAT[e.category].slot : 'text-muted'})"></span>`
          + `<span>${esc((e.occurred_at || '').slice(0, 10))} · ${esc(SOURCES[e.source] || e.source)} · ${esc(title)}`
          + `${u ? ` <a href="${esc(u)}" rel="noopener noreferrer" target="_blank">${esc(t('open'))}</a>` : ''}</span></li>`;
      }).join('');
      const country = txt(l.country) || l.country_iso3;
      return `<li class="cx-item">
        <div class="cx-where">${esc(country)} · ${esc(weekLabel(l.week))}</div>
        <div class="cx-pair">
          <span class="cx-cat"><span class="dot" style="color:var(--${CAT[l.from].slot});background:var(--${CAT[l.from].slot})"></span>${esc(catName(l.from))}</span>
          <span class="cx-arrow" aria-hidden="true">→</span>
          <span class="cx-cat"><span class="dot" style="color:var(--${CAT[l.to].slot});background:var(--${CAT[l.to].slot})"></span>${esc(catName(l.to))}</span>
          <span class="conf-badge conf-${esc(l.confidence)}" title="${esc(CONF[l.confidence] ? CONF[l.confidence].tip[state.lang] : '')}">${esc(t('conf'))} ${esc(CONF[l.confidence] ? CONF[l.confidence][state.lang] : l.confidence)}</span>
        </div>
        <p class="cx-mech"><b>${esc(t('mechanism'))}:</b> ${esc(txt(l.mechanism))}</p>
        ${txt(l.other_factors) ? `<p class="cx-other"><b>${esc(t('otherFactors'))}:</b> ${esc(txt(l.other_factors))}</p>` : ''}
        ${others.length ? `<p class="cx-other"><b>${esc(t('parallel'))}:</b> ${others.map(esc).join('、')} → ${esc(catName(l.to))}</p>` : ''}
        <details class="cx-ev"><summary>${esc(t('evidence')((l.evidence || []).length))}</summary><ul>${ev}</ul></details>
      </li>`;
    }).join('');
  }

  function renderAll() {
    applyLang();
    renderControls();
    renderGraph();
    renderList();
    $('updated').textContent = generatedAt ? t('updated')(generatedAt.replace('T', ' ').slice(0, 16) + ' UTC') : '';
  }

  async function load() {
    try {
      // キャッシュに古い版が残らないよう、毎回サーバーに確かめる(no-cache)
      const res = await fetch('data/ai/links.json', { cache: 'no-cache' });
      if (res.status === 404) {
        links = []; // まだ一度も承認していない(ファイルがない)= 空として表示する
      } else if (!res.ok) {
        throw new Error(res.status);
      } else {
        const doc = await res.json();
        // 分野が分からないもの・確信度が想定外のものは表示しない(データの形が変わったときの保険)
        links = (doc.links || []).filter((l) => CAT[l.from] && CAT[l.to] && CONF[l.confidence]);
        generatedAt = doc.generated_at || null;
      }
    } catch (_) {
      loadFailed = true;
    }
    renderAll();
  }

  initLang();
  initTheme();
  $('region').addEventListener('change', (e) => { state.region = e.target.value; renderAll(); });
  $('clear').addEventListener('click', () => { state.sel = null; renderAll(); });
  renderAll();
  load();
})();
