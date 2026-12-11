// 説明ページ(about.html)用の小さなスクリプト。
// 地図ページ(app.js)と同じ保存キー(pfk-lang / pfk-theme)を使い、どちらのページで選んだ言語・テーマも引き継ぐ。
// 地図やデータは読まないので、app.js は読み込まずにこのファイルだけで動く。
(function () {
  'use strict';

  // ボタンの文字(テーマ切り替え)。本文の日英は HTML 側に両方書いてあり、ここでは扱わない。
  const T = {
    ja: { toDark: '🌙 暗い表示', toLight: '☀️ 明るい表示' },
    en: { toDark: '🌙 Dark', toLight: '☀️ Light' },
  };
  let lang = 'ja';

  // 保存領域(localStorage)はプライベートモードなどで使えず例外になることがあるため、失敗しても止まらないようにする。
  function load(key) { try { return localStorage.getItem(key); } catch (_) { return null; } }
  function save(key, v) { try { localStorage.setItem(key, v); } catch (_) { /* 保存できなくても表示は続ける */ } }

  // 言語を決める。優先順位は地図ページと同じ: URL の ?lang= > 前回選んだ言語 > ブラウザの言語設定。
  function initLang() {
    const q = new URLSearchParams(location.search).get('lang');
    const saved = load('pfk-lang');
    const nav = (navigator.language || '').toLowerCase().startsWith('ja') ? 'ja' : 'en';
    lang = ['ja', 'en'].includes(q) ? q : ['ja', 'en'].includes(saved) ? saved : nav;
    document.querySelectorAll('.lang button').forEach((b) => {
      b.addEventListener('click', () => { lang = b.dataset.lang; save('pfk-lang', lang); applyLang(); });
    });
    applyLang();
  }

  // 選んだ言語を html 要素に書く。CSS(.about-page[data-ui-lang])が、もう一方の言語の区画を隠す。
  // html の lang 属性も合わせて変え、読み上げソフトが正しい言語で読むようにする。
  function applyLang() {
    document.documentElement.lang = lang;
    document.body.dataset.uiLang = lang;
    document.querySelectorAll('.lang button').forEach((b) => b.setAttribute('aria-pressed', String(b.dataset.lang === lang)));
    updateThemeBtn();
  }

  // テーマ: 地図ページと同じく、最初は必ず明るい表示。暗い表示を選んだ人の設定だけを引き継ぐ。
  function initTheme() {
    document.documentElement.dataset.theme = load('pfk-theme') === 'dark' ? 'dark' : 'light';
    document.getElementById('theme-btn').addEventListener('click', () => {
      const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = next;
      save('pfk-theme', next);
      updateThemeBtn();
    });
  }
  // ボタンには「押すと切り替わる先」を書く
  function updateThemeBtn() {
    const b = document.getElementById('theme-btn');
    b.textContent = document.documentElement.dataset.theme === 'dark' ? T[lang].toLight : T[lang].toDark;
  }

  initTheme();
  initLang();
})();
