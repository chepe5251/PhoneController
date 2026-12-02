/* PhoneController - idioma del panel y de la configuracion (espanol o ingles).
   El texto original esta en espanol; en ingles se traduce con el diccionario de lang-en.js.
   El PC indica la preferencia en <meta name="pc-lang"> ("auto", "es" o "en"); "auto" sigue al navegador. */
(function () {
  "use strict";
  const meta = document.querySelector('meta[name="pc-lang"]');
  let pref = meta ? meta.content : "auto";
  if (!/^(auto|es|en)$/.test(pref)) pref = "auto";
  const nav = (navigator.languages && navigator.languages[0]) || navigator.language || "es";
  const lang = pref === "auto" ? (/^es\b/i.test(nav) ? "es" : "en") : pref;
  document.documentElement.lang = lang;

  const data = lang === "en" ? window.PC_LANG_EN : null;
  const exact = (data && data.exact) || {};
  const patterns = ((data && data.patterns) || []).map((p) => {
    try { return { re: new RegExp(p.re), en: p.en }; } catch (e) { return null; }
  }).filter(Boolean);
  const cache = new Map();
  const ATTRS = ["placeholder", "title", "aria-label", "alt"];

  function lookup(core, depth) {
    if (Object.prototype.hasOwnProperty.call(exact, core)) return exact[core];
    if (depth > 2) return null;
    for (let i = 0; i < patterns.length; i++) {
      const m = patterns[i].re.exec(core);
      if (m) return patterns[i].en.replace(/\$(\d)/g, (_, n) => { const part = m[+n] || ""; const t = lookup(part, depth + 1); return t == null ? part : t; });
    }
    return null;
  }

  /* Traduce un texto. Conserva los espacios de los extremos; si no hay traduccion, lo devuelve igual. */
  function tr(text) {
    if (!data || text == null || text === "") return text;
    const s = String(text);
    const hit = cache.get(s);
    if (hit !== undefined) return hit;
    const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(s);
    const core = m[2].replace(/\s+/g, " ");
    let out = s;
    if (core && /[A-Za-z]/.test(core)) {
      const t = lookup(core, 0);
      if (t != null) out = m[1] + t + m[3];
    }
    if (cache.size > 3000) cache.clear();
    cache.set(s, out);
    return out;
  }

  function skip(el) {   // textos: no se tocan los datos del usuario ni el codigo
    return !el || !!el.closest('[translate="no"], script, style, textarea, code, pre');
  }

  function skipAttrs(el) {
    return !el || !!el.closest('[translate="no"]');
  }

  function translateNode(node) {
    if (node.nodeType === 3) {
      const parent = node.parentElement;
      if (skip(parent)) return;
      const t = tr(node.nodeValue);
      if (t !== node.nodeValue) node.nodeValue = t;
      return;
    }
    if (node.nodeType !== 1 || skipAttrs(node)) return;
    translateAttrs(node);
    node.querySelectorAll("[placeholder],[title],[aria-label],[alt]").forEach((el) => { if (!skipAttrs(el)) translateAttrs(el); });
    if (skip(node)) return;
    const walker = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
    const texts = [];
    while (walker.nextNode()) texts.push(walker.currentNode);
    texts.forEach(translateNode);
  }

  function translateAttrs(el) {
    ATTRS.forEach((a) => {
      const v = el.getAttribute(a);
      if (v) { const t = tr(v); if (t !== v) el.setAttribute(a, t); }
    });
  }

  /* Traduce lo que ya hay en la pagina y lo que se anada despues (listas, avisos, tarjetas...). */
  function start() {
    if (!data) return;
    document.title = tr(document.title);
    translateNode(document.body);
    new MutationObserver((records) => {
      records.forEach((r) => {
        if (r.type === "attributes") { if (!skipAttrs(r.target)) translateAttrs(r.target); return; }
        r.addedNodes.forEach(translateNode);
      });
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ATTRS });
  }

  window.PCI18N = { lang: lang, pref: pref, tr: tr, translate: translateNode };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
