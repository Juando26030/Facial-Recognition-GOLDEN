/* Búsqueda por fragmentos con orden por relevancia (12-dic-2026). MISMA regla que app/textrank.py:
   cada fragmento escrito («asoc cundi» → «asoc», «cundi») debe estar en el texto (en cualquier parte), y se ordena así:
   0 igual · 1 empieza por lo escrito · 2 todos los fragmentos son palabras completas («Top» → «Top Brand») · 3 palabras que empiezan por los fragmentos en orden
   desde el inicio · 4 alguna palabra empieza por el primer fragmento · 5 el fragmento está en medio de una palabra. Sin tildes ni mayúsculas. */
(function () {
  'use strict';
  const norm = (s) => String(s == null ? '' : s).normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ').trim();
  const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  function tokens(q) {
    const out = [];
    norm(q).split(' ').forEach((t) => { t = t.replace(/^[.,;:()[\]"']+|[.,;:()[\]"']+$/g, ''); if (t && out.indexOf(t) < 0) out.push(t); });
    return out.slice(0, 6);
  }
  function score(text, q) {
    const toks = Array.isArray(q) ? q : tokens(q);
    const t = norm(text);
    if (!toks.length || !t) return null;
    for (const tok of toks) if (t.indexOf(tok) < 0) return null;
    const full = toks.join(' ');
    const spaced = ' ' + t.replace(/[^0-9a-zñ]/g, ' ') + ' ';
    if (t === full) return 0;
    if (t.startsWith(full + ' ')) return 1;
    if (toks.every((tok) => spaced.indexOf(' ' + tok + ' ') >= 0)) return 2;
    if (new RegExp('^' + reEsc(toks[0]) + toks.slice(1).map((tok) => '.* ' + reEsc(tok)).join('')).test(t)) return 3;
    if (spaced.indexOf(' ' + toks[0]) >= 0) return 4;
    return 5;
  }
  /* Filtra y ordena; `textOf(item)` = texto donde buscar. Sin texto escrito devuelve la lista tal cual. Empates: orden original. */
  function rank(items, q, textOf) {
    const toks = tokens(q);
    if (!toks.length) return items.slice();
    const out = [];
    items.forEach((it, i) => { const s = score(textOf(it), toks); if (s !== null) out.push([s, i, it]); });
    out.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
    return out.map((x) => x[2]);
  }
  window.GWRank = { tokens, score, rank, norm };
  if (typeof module !== 'undefined') module.exports = window.GWRank;
})();
