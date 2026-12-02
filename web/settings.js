/* PhoneController - pagina de configuracion (solo desde el PC) */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const icon = window.PCIcons.icon;
  const I18N = window.PCI18N || { lang: "es", tr: (t) => t };
  const LANG = I18N.lang;
  const tr = I18N.tr;
  const TYPE_LABELS = { builtin: "Accion", url: "Web o enlace", app: "Programa", keys: "Teclas", text: "Texto", macro: "Macro", webhook: "Webhook" };
  const TYPE_HELP = {
    builtin: "Acciones del sistema listas para usar.",
    url: "https://..., ms-settings:, spotify:, mailto:... (no se permiten file: ni javascript:)",
    app: "Ruta a un .exe, un acceso directo .lnk, una carpeta o un nombre como notepad.exe",
    keys: "Ejemplos: ctrl+shift+esc, win+e, alt+tab, f5, ctrl+plus",
    text: "Se escribe en la ventana activa del PC (hasta 2000 caracteres).",
    macro: "Un paso por linea: keys ctrl+c · text hola · wait 500 · app notepad.exe | args · url https://... · builtin show_desktop",
    webhook: "POST a una URL (Home Assistant, IFTTT, n8n, Discord…). Cuerpo opcional: si es JSON se envia como application/json."
  };

  let token = "";
  let catalog = null;
  let saved = null;     // configuracion guardada
  let draft = null;     // configuracion en edicion

  const clone = (o) => JSON.parse(JSON.stringify(o));
  const esc = (t) => String(t == null ? "" : t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  let toastTimer = null;
  function toast(msg, err) {
    const el = $("toast");
    el.textContent = tr(msg);
    el.classList.toggle("err", !!err);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), err ? 5000 : 2200);
  }

  async function api(path, body) {
    const init = { method: body === undefined ? "GET" : "POST", headers: { "X-PC-Token": token }, cache: "no-store" };
    if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    const res = await fetch(path, init);
    let data = {};
    try { data = await res.json(); } catch (e) { /* sin cuerpo */ }
    if (res.status === 403 && /administrador/.test(data.error || "")) { lock(); }
    if (!res.ok) throw new Error(data.error || "error " + res.status);
    return data;
  }

  function lock() {
    sessionStorage.removeItem("pc.admin");
    $("main").hidden = true;
    $("saveBar").hidden = true;
    $("locked").hidden = false;
  }

  // ------------------------------------------------------------ acceso
  async function login() {
    const m = /code=([A-Za-z0-9_-]+)/.exec(location.hash);
    history.replaceState(null, "", location.pathname);
    if (m) {
      try {
        const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code: m[1] }) });
        const d = await r.json();
        if (r.ok && d.token) { sessionStorage.setItem("pc.admin", d.token); }
      } catch (e) { /* se intenta con la sesion guardada */ }
    }
    token = sessionStorage.getItem("pc.admin") || "";
    if (!token) { lock(); return false; }
    return true;
  }

  // ------------------------------------------------------------ enlace de campos simples
  function getPath(obj, path) { return path.split(".").reduce((o, k) => (o == null ? undefined : o[k]), obj); }
  function setPath(obj, path, val) {
    const keys = path.split(".");
    const last = keys.pop();
    const target = keys.reduce((o, k) => o[k], obj);
    target[last] = val;
  }

  function bindFields() {
    document.querySelectorAll("[data-path]").forEach((el) => {
      const handler = () => {
        let val;
        if (el.type === "checkbox") val = el.checked;
        else if (el.dataset.type === "int") val = parseInt(el.value, 10) || 0;
        else val = el.value;
        setPath(draft, el.dataset.path, val);
        if (el.dataset.path === "panel.dim_level") $("dimVal").textContent = val;
        changed();
      };
      el.addEventListener(el.type === "checkbox" || el.tagName === "SELECT" ? "change" : "input", handler);
    });
  }

  function fillFields() {
    document.querySelectorAll("[data-path]").forEach((el) => {
      const val = getPath(draft, el.dataset.path);
      if (el.type === "checkbox") el.checked = !!val;
      else el.value = val == null ? "" : val;
    });
    $("dimVal").textContent = draft.panel.dim_level;
    renderPlace();
    renderShortcuts();
    renderLayout();
    renderStations();
    renderNotify();
  }

  function changed() {
    const dirty = JSON.stringify(draft) !== JSON.stringify(saved);
    $("saveBar").hidden = !dirty;
    $("saveBar").classList.remove("err");
    $("saveMsg").textContent = "Hay cambios sin guardar";
  }

  // ------------------------------------------------------------ accesos directos
  function builtinOptions(sel) {
    return catalog.builtins.map((b) => '<option value="' + b.id + '"' + (b.id === sel ? " selected" : "") + ">" + esc(b.label) + "</option>").join("");
  }

  function valueEditor(sc, i) {
    if (sc.type === "builtin") return '<select data-i="' + i + '" data-k="value">' + builtinOptions(sc.value) + "</select>";
    if (sc.type === "text") return '<textarea data-i="' + i + '" data-k="value" maxlength="2000" placeholder="Texto a escribir">' + esc(sc.value) + "</textarea>";
    if (sc.type === "macro") return '<textarea class="macro" data-i="' + i + '" data-k="value" rows="5" placeholder="keys win+d&#10;wait 300&#10;app notepad.exe">' + esc(sc.value) + "</textarea>";
    if (sc.type === "webhook") {
      return '<input type="text" data-i="' + i + '" data-k="value" value="' + esc(sc.value) + '" placeholder="https://mi-servidor/api/webhook/…" spellcheck="false">' +
        '<textarea data-i="' + i + '" data-k="args" maxlength="2000" spellcheck="false" placeholder=\'Cuerpo (opcional), p. ej. {"accion": "luces"}\'>' + esc(sc.args || "") + "</textarea>";
    }
    const ph = { url: "https://…", app: "C:\\Ruta\\programa.exe o notepad.exe", keys: "ctrl+shift+esc" }[sc.type];
    let html = '<input type="text" data-i="' + i + '" data-k="value" value="' + esc(sc.value) + '" placeholder="' + esc(ph) + '">';
    if (sc.type === "app") html += '<input type="text" data-i="' + i + '" data-k="args" value="' + esc(sc.args || "") + '" placeholder="Argumentos (opcional)">';
    return html;
  }

  function renderShortcuts() {
    const list = draft.shortcuts;
    $("shortcutList").innerHTML = list.length ? list.map((sc, i) =>
      '<div class="sc-row" data-row="' + i + '">' +
        '<div class="icon-pick"><button class="icon-btn" data-icon-btn="' + i + '" title="Icono">' + icon(sc.icon) + "</button></div>" +
        '<input type="text" data-i="' + i + '" data-k="label" value="' + esc(sc.label) + '" maxlength="40" placeholder="Nombre">' +
        '<select class="type-sel" data-i="' + i + '" data-k="type">' +
          catalog.types.map((t) => '<option value="' + t + '"' + (t === sc.type ? " selected" : "") + ">" + TYPE_LABELS[t] + "</option>").join("") +
        "</select>" +
        '<div class="value-box">' + valueEditor(sc, i) + '<span class="sc-help">' + esc(TYPE_HELP[sc.type]) + "</span></div>" +
        '<div class="btns">' +
          '<button class="btn icon" data-act="test" data-i="' + i + '" title="Probar en el PC">' + icon("play") + "</button>" +
          '<button class="btn icon" data-act="up" data-i="' + i + '" title="Subir"' + (i === 0 ? " disabled" : "") + ">" + icon("up") + "</button>" +
          '<button class="btn icon" data-act="down" data-i="' + i + '" title="Bajar"' + (i === list.length - 1 ? " disabled" : "") + ">" + icon("down") + "</button>" +
          '<button class="btn icon danger" data-act="del" data-i="' + i + '" title="Eliminar">' + icon("x") + "</button>" +
        "</div>" +
      "</div>").join("") : '<div class="empty">Sin accesos directos</div>';
  }

  $("shortcutList").addEventListener("input", (e) => {
    const el = e.target;
    if (el.dataset.i === undefined || el.dataset.k === "type") return;
    draft.shortcuts[+el.dataset.i][el.dataset.k] = el.value;
    changed();
  });
  $("shortcutList").addEventListener("change", (e) => {
    const el = e.target;
    if (el.dataset.i === undefined) return;
    const sc = draft.shortcuts[+el.dataset.i];
    if (el.dataset.k === "type") {
      sc.type = el.value;
      sc.value = el.value === "builtin" ? catalog.builtins[0].id : el.value === "macro" ? "keys win+d\nwait 300\ntext hola" : "";
      delete sc.args;
      renderShortcuts();
    } else {
      sc[el.dataset.k] = el.value;
    }
    changed();
  });
  $("shortcutList").addEventListener("click", async (e) => {
    const pick = e.target.closest("[data-icon-btn]");
    if (pick) { e.stopPropagation(); openIconMenu(pick, +pick.dataset.iconBtn); return; }
    const b = e.target.closest("[data-act]");
    if (!b) return;
    const i = +b.dataset.i;
    const list = draft.shortcuts;
    if (b.dataset.act === "del") list.splice(i, 1);
    else if (b.dataset.act === "up" && i > 0) list.splice(i - 1, 0, list.splice(i, 1)[0]);
    else if (b.dataset.act === "down" && i < list.length - 1) list.splice(i + 1, 0, list.splice(i, 1)[0]);
    else if (b.dataset.act === "test") {
      try {
        const r = await api("/api/test-action", { shortcut: list[i] });
        toast(tr("Ejecutado: ") + tr(r.message));
      } catch (err) { toast(err.message, true); }
      return;
    }
    renderShortcuts();
    changed();
  });

  function openIconMenu(btn, i) {
    iconMenu(btn, catalog.icons, draft.shortcuts[i].icon, (name) => {
      draft.shortcuts[i].icon = name;
      renderShortcuts();
    });
  }
  function iconMenu(btn, names, current, onPick) {
    closeIconMenu();
    const menu = document.createElement("div");
    menu.className = "icon-menu";
    menu.innerHTML = names.map((n) => '<button data-name="' + n + '" title="' + n + '"' + (n === current ? ' class="sel"' : "") + ">" + icon(n) + "</button>").join("");
    menu.addEventListener("click", (e) => {
      const b = e.target.closest("[data-name]");
      if (!b) return;
      e.stopPropagation();
      closeIconMenu();
      onPick(b.dataset.name);
      changed();
    });
    btn.parentNode.appendChild(menu);
  }
  function closeIconMenu() { document.querySelectorAll(".icon-menu").forEach((m) => m.remove()); }
  document.addEventListener("click", (e) => { if (!e.target.closest(".icon-menu")) closeIconMenu(); });

  $("addShortcut").addEventListener("click", () => {
    draft.shortcuts.push({ label: "Nuevo acceso", icon: "star", type: "url", value: "https://" });
    renderShortcuts();
    changed();
    const rows = $("shortcutList").querySelectorAll(".sc-row");
    const last = rows[rows.length - 1];
    if (last) { last.scrollIntoView({ behavior: "smooth", block: "center" }); last.querySelector('[data-k="label"]').select(); }
  });

  // ------------------------------------------------------------ paginas y widgets
  let selPage = 0;
  let selWidget = -1;
  let dragFrom = -1;

  function dash() { return draft.dashboard; }
  function curPage() {
    const d = dash();
    selPage = Math.max(0, Math.min(d.pages.length - 1, selPage));
    return d.pages[selPage];
  }
  function sizeOf(size) {
    const m = /^(\d)x(\d)$/.exec(size || "");
    return m ? [m[1], m[2]] : ["1", "1"];
  }
  function widgetDef(type) {
    return catalog.widgets[type] || { name: type, icon: "star", sizes: ["1x1"], params: {} };
  }

  function previewHtml(widgets, opts) {
    return widgets.map((w, i) => {
      const def = widgetDef(w.type);
      const wh = sizeOf(w.size);
      const label = w.type === "label" && w.params && w.params.text ? w.params.text : def.name;
      return '<div class="pv-tile' + (opts.sel === i ? " sel" : "") + '" data-w="' + wh[0] + '" data-h="' + wh[1] + '"' +
        (opts.interactive ? ' data-pv="' + i + '" draggable="true" title="' + esc(tr(def.name) + " · " + w.size) + '"' : "") + ">" +
        icon(def.icon) + (opts.mini ? "" : "<span>" + esc(label) + "</span><small>" + esc(w.size) + "</small>") + "</div>";
    }).join("");
  }

  function renderLayout() {
    if (!draft.dashboard) return;
    renderTemplates();
    renderPageTabs();
    renderPageEdit();
    renderPreview();
    renderWidgetList();
    renderPalette();
    renderBuiltins();
    renderNavOrder();
  }

  function renderNavOrder() {
    const d = dash();
    const names = d.pages.map((p) => p.name || "?").concat(d.builtin.map((b) => catalog.builtin_info[b].name));
    $("navOrder").textContent = tr("En el movil: ") + names.map(tr).join(" · ");
  }

  function renderTemplates() {
    const d = dash();
    $("tplList").innerHTML = Object.keys(catalog.templates).map((k) => {
      const t = catalog.templates[k];
      const tooMany = d.pages.length + t.pages.length > catalog.max_pages;
      return '<div class="tpl' + (d.template === k ? " active" : "") + '">' +
        '<div class="pv mini">' + previewHtml(t.pages[0].widgets, { mini: true }) + "</div>" +
        "<b>" + esc(tr(t.name)) + "</b><small>" + esc(tr(t.description)) + (t.pages.length > 1 ? " · " + t.pages.length + tr(" paginas") : "") + "</small>" +
        '<div class="tpl-btns"><button class="btn" data-tpl="' + k + '" data-mode="use" title="Reemplaza tus paginas de widgets">Usar</button>' +
        '<button class="btn" data-tpl="' + k + '" data-mode="add" title="' + (tooMany ? tr("Maximo ") + catalog.max_pages + tr(" paginas") : "Anade sus paginas a las tuyas") + '"' +
        (tooMany ? " disabled" : "") + ">Anadir</button></div></div>";
    }).join("");
  }
  $("tplList").addEventListener("click", (e) => {
    const b = e.target.closest("[data-tpl]");
    if (!b) return;
    const key = b.dataset.tpl;
    const t = catalog.templates[key];
    const d = dash();
    if (b.dataset.mode === "use") {
      if (!confirm(tr("Tus paginas de widgets se reemplazaran por la plantilla «") + tr(t.name) + tr("». ¿Continuar?"))) return;
      d.pages = clone(t.pages);
      d.template = key;
      selPage = 0;
    } else {
      selPage = d.pages.length;
      d.pages = d.pages.concat(clone(t.pages));
    }
    selWidget = -1;
    renderLayout();
    changed();
  });

  function renderPageTabs() {
    const d = dash();
    $("pageTabs").innerHTML = d.pages.map((p, i) =>
      '<button class="ptab' + (i === selPage ? " sel" : "") + '" data-ptab="' + i + '">' + icon(p.icon) +
      "<span>" + esc(p.name || "Sin nombre") + "</span><small>" + p.widgets.length + "</small></button>").join("") +
      '<button class="ptab add" data-ptab="add"' + (d.pages.length >= catalog.max_pages ? ' disabled title="' + tr("Maximo ") + catalog.max_pages + tr(" paginas") + '"' : "") +
      ">" + icon("plus") + "<span>Pagina</span></button>";
  }
  $("pageTabs").addEventListener("click", (e) => {
    const b = e.target.closest("[data-ptab]");
    if (!b || b.disabled) return;
    const d = dash();
    if (b.dataset.ptab === "add") {
      d.pages.push({ name: tr("Pagina ") + (d.pages.length + 1), icon: "star", widgets: [] });
      selPage = d.pages.length - 1;
      changed();
    } else {
      selPage = +b.dataset.ptab;
    }
    selWidget = -1;
    renderLayout();
    if (b.dataset.ptab === "add") $("pageName").select();
  });

  function renderPageEdit() {
    const d = dash();
    const p = curPage();
    $("pageEdit").innerHTML =
      '<div class="icon-pick"><button class="icon-btn" id="pageIcon" title="Icono de la pagina">' + icon(p.icon) + "</button></div>" +
      '<input type="text" id="pageName" maxlength="20" value="' + esc(p.name) + '" placeholder="Nombre de la pagina">' +
      '<button class="btn icon" data-pact="left" title="Mover antes"' + (selPage === 0 ? " disabled" : "") + ">" + icon("left") + "</button>" +
      '<button class="btn icon" data-pact="right" title="Mover despues"' + (selPage === d.pages.length - 1 ? " disabled" : "") + ">" + icon("right") + "</button>" +
      '<button class="btn icon danger" data-pact="del" title="Eliminar la pagina"' + (d.pages.length === 1 ? " disabled" : "") + ">" + icon("trash") + "</button>";
  }
  $("pageEdit").addEventListener("input", (e) => {
    if (e.target.id !== "pageName") return;
    curPage().name = e.target.value;
    renderPageTabs();
    renderNavOrder();
    changed();
  });
  $("pageEdit").addEventListener("click", (e) => {
    const pick = e.target.closest("#pageIcon");
    if (pick) {
      e.stopPropagation();
      iconMenu(pick, catalog.page_icons, curPage().icon, (name) => { curPage().icon = name; renderLayout(); });
      return;
    }
    const b = e.target.closest("[data-pact]");
    if (!b) return;
    const pages = dash().pages;
    const i = selPage;
    if (b.dataset.pact === "del") {
      if (pages[i].widgets.length && !confirm(tr("¿Eliminar la pagina «") + pages[i].name + tr("» y sus ") + pages[i].widgets.length + tr(" widgets?"))) return;
      pages.splice(i, 1);
      selPage = Math.max(0, i - 1);
    } else if (b.dataset.pact === "left" && i > 0) {
      pages.splice(i - 1, 0, pages.splice(i, 1)[0]);
      selPage = i - 1;
    } else if (b.dataset.pact === "right" && i < pages.length - 1) {
      pages.splice(i + 1, 0, pages.splice(i, 1)[0]);
      selPage = i + 1;
    }
    selWidget = -1;
    renderLayout();
    changed();
  });

  function renderPreview() {
    const p = curPage();
    $("dashPreview").innerHTML = '<div class="pv-screen" aria-hidden="true"><span>pantalla</span></div>' +
      (p.widgets.length ? previewHtml(p.widgets, { interactive: true, sel: selWidget })
        : '<div class="pv-empty">Pagina vacia: anade widgets con el boton de abajo o usa una plantilla</div>');
  }
  function selectWidget(i, scroll) {
    selWidget = i;
    $("dashPreview").querySelectorAll(".pv-tile").forEach((t) => t.classList.toggle("sel", +t.dataset.pv === i));
    $("wList").querySelectorAll(".wrow").forEach((r) => r.classList.toggle("sel", +r.dataset.wrow === i));
    const row = $("wList").querySelector('[data-wrow="' + i + '"]');
    if (scroll && row) row.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
  function moveWidget(from, to) {
    const list = curPage().widgets;
    if (from === to || from < 0 || to < 0 || from >= list.length || to >= list.length) return;
    list.splice(to, 0, list.splice(from, 1)[0]);
    selWidget = to;
    renderPreview();
    renderWidgetList();
    changed();
  }
  $("dashPreview").addEventListener("click", (e) => {
    const t = e.target.closest("[data-pv]");
    if (t) selectWidget(+t.dataset.pv, true);
  });
  $("dashPreview").addEventListener("dragstart", (e) => {
    const t = e.target.closest("[data-pv]");
    if (!t) return;
    dragFrom = +t.dataset.pv;
    e.dataTransfer.effectAllowed = "move";
    e.dataTransfer.setData("text/plain", String(dragFrom));
    t.classList.add("dragging");
  });
  $("dashPreview").addEventListener("dragover", (e) => {
    const t = e.target.closest("[data-pv]");
    if (!t || dragFrom < 0) return;
    e.preventDefault();
    $("dashPreview").querySelectorAll(".drop").forEach((x) => x.classList.remove("drop"));
    if (+t.dataset.pv !== dragFrom) t.classList.add("drop");
  });
  $("dashPreview").addEventListener("drop", (e) => {
    const t = e.target.closest("[data-pv]");
    if (!t || dragFrom < 0) return;
    e.preventDefault();
    moveWidget(dragFrom, +t.dataset.pv);
    dragFrom = -1;
  });
  $("dashPreview").addEventListener("dragend", () => {
    dragFrom = -1;
    $("dashPreview").querySelectorAll(".drop, .dragging").forEach((x) => x.classList.remove("drop", "dragging"));
  });

  function paramEditor(w, i) {
    const params = widgetDef(w.type).params || {};
    const vals = w.params || {};
    return Object.keys(params).map((k) => {
      const kind = params[k];
      const v = vals[k] || "";
      if (kind === "shortcut") {
        const opts = draft.shortcuts.filter((s) => s.id).map((s) =>
          '<option value="' + esc(s.id) + '"' + (s.id === v ? " selected" : "") + ">" + esc(s.label) + "</option>").join("");
        return '<select data-wi="' + i + '" data-p="' + k + '" title="Acceso directo (guarda antes los accesos nuevos)"><option value="">Elige un acceso…</option>' + opts + "</select>";
      }
      const ph = kind === "zones" ? "Europe/Madrid, America/New_York, Asia/Tokyo" : "Texto a mostrar";
      return '<input type="text" data-wi="' + i + '" data-p="' + k + '" maxlength="' + (kind === "zones" ? 240 : 80) +
        '" value="' + esc(v) + '" placeholder="' + ph + '">';
    }).join("");
  }

  function renderWidgetList() {
    const list = curPage().widgets;
    $("wList").innerHTML = list.map((w, i) => {
      const def = widgetDef(w.type);
      return '<div class="wrow' + (i === selWidget ? " sel" : "") + '" data-wrow="' + i + '">' +
        '<span class="wr-ic">' + icon(def.icon) + "</span><b>" + esc(def.name) + "</b>" +
        '<select data-wi="' + i + '" data-k="size" title="Tamano: columnas x filas">' +
          def.sizes.map((s) => "<option" + (s === w.size ? " selected" : "") + ">" + s + "</option>").join("") + "</select>" +
        '<div class="wr-params">' + paramEditor(w, i) + "</div>" +
        '<div class="btns">' +
          '<button class="btn icon" data-wact="up" data-wi="' + i + '" title="Antes"' + (i === 0 ? " disabled" : "") + ">" + icon("up") + "</button>" +
          '<button class="btn icon" data-wact="down" data-wi="' + i + '" title="Despues"' + (i === list.length - 1 ? " disabled" : "") + ">" + icon("down") + "</button>" +
          '<button class="btn icon danger" data-wact="del" data-wi="' + i + '" title="Quitar">' + icon("x") + "</button>" +
        "</div></div>";
    }).join("");
    $("widgetCount").textContent = list.length + " " + tr("de") + " " + catalog.max_widgets + " " + tr("widgets en esta pagina");
  }
  function setWidgetValue(el) {
    const w = curPage().widgets[+el.dataset.wi];
    if (!w) return;
    if (el.dataset.k === "size") w.size = el.value;
    else if (el.dataset.p) { w.params = w.params || {}; w.params[el.dataset.p] = el.value; }
    renderPreview();
    changed();
  }
  $("wList").addEventListener("input", (e) => { if (e.target.matches("input[data-wi]")) setWidgetValue(e.target); });
  $("wList").addEventListener("change", (e) => { if (e.target.matches("select[data-wi]")) setWidgetValue(e.target); });
  $("wList").addEventListener("click", (e) => {
    const b = e.target.closest("[data-wact]");
    if (!b) {
      const row = e.target.closest("[data-wrow]");
      if (row && !e.target.closest("input, select")) selectWidget(+row.dataset.wrow, false);
      return;
    }
    const i = +b.dataset.wi;
    if (b.dataset.wact === "del") {
      curPage().widgets.splice(i, 1);
      selWidget = -1;
      renderLayout();
      changed();
    } else {
      moveWidget(i, b.dataset.wact === "up" ? i - 1 : i + 1);
    }
  });

  function renderPalette() {
    const full = curPage().widgets.length >= catalog.max_widgets;
    $("palette").innerHTML = Object.keys(catalog.widgets).map((k) => {
      const w = catalog.widgets[k];
      return '<button class="pal" data-add="' + k + '"' + (full ? " disabled" : "") + ">" + icon(w.icon) +
        "<span>" + esc(w.name) + "</span><small>" + w.sizes.join(" · ") + "</small></button>";
    }).join("");
  }
  $("palette").addEventListener("click", (e) => {
    const b = e.target.closest("[data-add]");
    if (!b || b.disabled) return;
    const def = widgetDef(b.dataset.add);
    const w = { type: b.dataset.add, size: def.sizes[0] };
    const params = {};
    Object.keys(def.params || {}).forEach((k) => {
      const kind = def.params[k];
      const first = draft.shortcuts.find((s) => s.id);
      params[k] = kind === "text" ? "Mi panel" : kind === "shortcut" && first ? first.id : "";
    });
    if (Object.keys(params).length) w.params = params;
    curPage().widgets.push(w);
    selWidget = curPage().widgets.length - 1;
    renderLayout();
    changed();
    const row = $("wList").querySelector('[data-wrow="' + selWidget + '"]');
    if (row) row.scrollIntoView({ behavior: "smooth", block: "center" });
  });

  function renderBuiltins() {
    const d = dash();
    const info = catalog.builtin_info;
    const order = d.builtin.concat(catalog.builtin_pages.filter((b) => d.builtin.indexOf(b) < 0));
    $("builtinList").innerHTML = order.map((b) => {
      const j = d.builtin.indexOf(b);
      const on = j >= 0;
      return '<div class="brow' + (on ? "" : " off") + '">' +
        '<label class="toggle"><input type="checkbox" data-bpage="' + b + '"' + (on ? " checked" : "") + ">" +
        '<span class="br-ic">' + icon(info[b].icon) + "</span><span><b>" + esc(info[b].name) + "</b><small>" + esc(info[b].description) + "</small></span></label>" +
        '<div class="btns">' +
          '<button class="btn icon" data-bact="up" data-b="' + b + '" title="Antes"' + (!on || j === 0 ? " disabled" : "") + ">" + icon("up") + "</button>" +
          '<button class="btn icon" data-bact="down" data-b="' + b + '" title="Despues"' + (!on || j === d.builtin.length - 1 ? " disabled" : "") + ">" + icon("down") + "</button>" +
        "</div></div>";
    }).join("");
  }
  $("builtinList").addEventListener("change", (e) => {
    const el = e.target.closest("[data-bpage]");
    if (!el) return;
    const list = dash().builtin;
    const i = list.indexOf(el.dataset.bpage);
    if (el.checked && i < 0) list.push(el.dataset.bpage);
    if (!el.checked && i >= 0) list.splice(i, 1);
    renderBuiltins();
    renderNavOrder();
    changed();
  });
  $("builtinList").addEventListener("click", (e) => {
    const b = e.target.closest("[data-bact]");
    if (!b) return;
    const list = dash().builtin;
    const i = list.indexOf(b.dataset.b);
    const j = b.dataset.bact === "up" ? i - 1 : i + 1;
    if (i < 0 || j < 0 || j >= list.length) return;
    list.splice(j, 0, list.splice(i, 1)[0]);
    renderBuiltins();
    renderNavOrder();
    changed();
  });

  // ------------------------------------------------------------ clima
  function renderPlace() {
    const w = draft.weather;
    $("placeBox").innerHTML = w.latitude == null ? "Sin ciudad"
      : "<b>" + esc(w.name || "Ubicacion") + "</b><small>" + w.latitude.toFixed(2) + ", " + w.longitude.toFixed(2) +
        '</small><button class="btn icon danger" id="clearPlace" title="Quitar">' + icon("x") + "</button>";
    const clear = $("clearPlace");
    if (clear) clear.addEventListener("click", () => {
      Object.assign(draft.weather, { name: "", latitude: null, longitude: null, enabled: false });
      fillFields();
      changed();
    });
  }

  let searchTimer = null;
  $("citySearch").addEventListener("input", (e) => {
    clearTimeout(searchTimer);
    const q = e.target.value.trim();
    if (q.length < 2) { $("cityResults").innerHTML = ""; return; }
    searchTimer = setTimeout(async () => {
      try {
        const r = await api("/api/geocode?q=" + encodeURIComponent(q));
        $("cityResults").innerHTML = (r.results || []).map((c, i) =>
          '<button data-c="' + i + '">' + esc(c.name) + " <small>" + esc([c.admin1, c.country].filter(Boolean).join(", ")) + "</small></button>").join("") ||
          '<button disabled>Sin resultados</button>';
        $("cityResults").onclick = (ev) => {
          const b = ev.target.closest("[data-c]");
          if (!b) return;
          const c = r.results[+b.dataset.c];
          Object.assign(draft.weather, {
            name: [c.name, c.country].filter(Boolean).join(", "), latitude: c.latitude, longitude: c.longitude, enabled: true
          });
          $("cityResults").innerHTML = "";
          $("citySearch").value = "";
          fillFields();
          changed();
        };
      } catch (err) { toast(err.message, true); }
    }, 350);
  });

  // ------------------------------------------------------------ agenda
  function fmtEvent(e) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(e.start);
    const d = m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(e.start);
    const day = d.toLocaleDateString(LANG, { weekday: "short", day: "numeric", month: "short" });
    return day + " · " + (e.all_day ? tr("todo el dia") : d.toLocaleTimeString(LANG, { hour: "2-digit", minute: "2-digit" }));
  }

  $("calTest").addEventListener("click", async () => {
    const box = $("calResult");
    box.innerHTML = '<div class="empty">Descargando el calendario…</div>';
    try {
      const r = await api("/api/calendar/test", { url: draft.calendar.url, days: draft.calendar.days });
      const evs = r.events || [];
      box.innerHTML = '<div class="ok-line">' + icon("check") + " " + tr("Enlace correcto:") + " " + evs.length + " " + tr("evento(s) en los proximos") + " " + draft.calendar.days + " " + tr("dias") + "</div>" +
        evs.slice(0, 6).map((e) => '<div class="cal-ev"><small>' + esc(fmtEvent(e)) + '</small><b translate="no">' + esc(e.title) + "</b></div>").join("");
    } catch (e) {
      box.innerHTML = '<div class="notice">' + esc(e.message) + "</div>";
    }
  });

  // ------------------------------------------------------------ radio
  const MAX_STATIONS = 24;

  function renderStations() {
    const list = draft.radio.stations;
    $("stationList").innerHTML = list.length ? list.map((st, i) =>
      '<div class="station"><span class="br-ic">' + icon("radio") + "</span><div><b>" + esc(st.name) + "</b><small>" + esc(st.url) + '</small></div><div class="btns">' +
        '<button class="btn icon" data-st="up" data-i="' + i + '" title="Subir"' + (i === 0 ? " disabled" : "") + ">" + icon("up") + "</button>" +
        '<button class="btn icon" data-st="down" data-i="' + i + '" title="Bajar"' + (i === list.length - 1 ? " disabled" : "") + ">" + icon("down") + "</button>" +
        '<button class="btn icon danger" data-st="del" data-i="' + i + '" title="Quitar">' + icon("x") + "</button></div></div>").join("")
      : '<div class="empty">Sin emisoras. Busca una o pega su direccion.</div>';
  }

  function addStation(name, url) {
    name = (name || "").trim().slice(0, 60);
    url = (url || "").trim();
    const list = draft.radio.stations;
    if (!/^https?:\/\/\S+$/i.test(url)) { toast("La direccion debe empezar por http:// o https://", true); return false; }
    if (!name) { toast("Ponle un nombre a la emisora", true); return false; }
    if (list.some((s) => s.url === url)) { toast("Esa emisora ya esta en la lista", true); return false; }
    if (list.length >= MAX_STATIONS) { toast(tr("Como mucho ") + MAX_STATIONS + tr(" emisoras"), true); return false; }
    list.push({ name: name, url: url });
    renderStations();
    changed();
    toast(tr("Emisora añadida: ") + name);
    return true;
  }

  $("stationList").addEventListener("click", (e) => {
    const b = e.target.closest("[data-st]");
    if (!b) return;
    const i = +b.dataset.i, list = draft.radio.stations;
    if (b.dataset.st === "del") list.splice(i, 1);
    else if (b.dataset.st === "up" && i > 0) list.splice(i - 1, 0, list.splice(i, 1)[0]);
    else if (b.dataset.st === "down" && i < list.length - 1) list.splice(i + 1, 0, list.splice(i, 1)[0]);
    renderStations();
    changed();
  });

  $("stationAdd").addEventListener("click", () => {
    if (addStation($("stationName").value, $("stationUrl").value)) { $("stationName").value = ""; $("stationUrl").value = ""; }
  });

  let radioTimer = null, radioSeq = 0;
  $("radioSearch").addEventListener("input", (e) => {
    clearTimeout(radioTimer);
    const q = e.target.value.trim();
    if (q.length < 2) { $("radioResults").innerHTML = ""; return; }
    radioTimer = setTimeout(async () => {
      const seq = ++radioSeq;
      $("radioResults").innerHTML = "<button disabled>Buscando…</button>";
      try {
        const r = await api("/api/radio/search?q=" + encodeURIComponent(q));
        if (seq !== radioSeq) return;
        const res = r.results || [];
        $("radioResults").innerHTML = res.map((s, i) =>
          '<button data-r="' + i + '">' + esc(s.name) + " <small>" + esc([s.country, s.codec, s.bitrate ? s.bitrate + " kbps" : "", s.hls ? "HLS" : ""].filter(Boolean).join(" · ")) + "</small></button>").join("") ||
          "<button disabled>Sin resultados</button>";
        $("radioResults").onclick = (ev) => {
          const b = ev.target.closest("[data-r]");
          if (!b) return;
          const s = res[+b.dataset.r];
          if (addStation(s.name, s.url)) { $("radioResults").innerHTML = ""; $("radioSearch").value = ""; }
        };
      } catch (err) {
        if (seq === radioSeq) $("radioResults").innerHTML = "";
        toast(err.message, true);
      }
    }, 400);
  });
  document.addEventListener("click", (e) => { if (!e.target.closest("#secRadio .search")) $("radioResults").innerHTML = ""; });

  // ------------------------------------------------------------ avisos desde scripts
  let notifyToken = "", agentPort = 8790;

  function notifySnippet() {
    return "Invoke-RestMethod -Method Post -Uri http://127.0.0.1:" + agentPort + "/api/notify `\n" +
      "  -Headers @{ \"X-PC-Token\" = \"" + notifyToken + "\" } -ContentType \"application/json\" `\n" +
      "  -Body '{\"title\": \"Copia terminada\", \"message\": \"Todo correcto\", \"level\": \"success\"}'";
  }

  document.querySelector('[data-path="webhooks.enabled"]').addEventListener("change", (e) => { $("notifyBox").hidden = !e.target.checked; });

  function renderNotify() {
    $("notifyBox").hidden = !draft.webhooks.enabled;
    $("notifySnippet").textContent = notifySnippet();
  }

  $("notifyCopy").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(notifySnippet()); toast("Ejemplo copiado"); } catch (e) { toast("No se pudo copiar", true); }
  });

  $("notifyTry").addEventListener("click", async () => {
    if (!saved.webhooks.enabled) { toast("Guarda los cambios antes de probar", true); return; }
    try {
      const res = await fetch("/api/notify", {
        method: "POST", cache: "no-store",
        headers: { "X-PC-Token": notifyToken, "Content-Type": "application/json" },
        body: JSON.stringify({ title: "Aviso de prueba", message: "Enviado desde la configuracion del PC", level: "info" })
      });
      const d = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(d.error || "error " + res.status);
      toast("Aviso enviado al panel");
    } catch (e) { toast(e.message, true); }
  });

  $("notifyRotate").addEventListener("click", async () => {
    if (!confirm(tr("Los scripts que usen el token actual dejaran de funcionar. ¿Generar otro?"))) return;
    try {
      const r = await api("/api/notify/rotate", {});
      notifyToken = r.token;
      renderNotify();
      toast("Token nuevo generado");
    } catch (e) { toast(e.message, true); }
  });

  // ------------------------------------------------------------ estado
  function renderStatus(st) {
    const adb = st.adb || {};
    const devices = adb.devices || [];
    const ready = devices.filter((d) => d.ready);
    const chips = ['<span class="chip ok">Agente en marcha</span>'];
    chips.push('<span class="chip ' + (adb.adb ? "ok" : adb.enabled === false ? "" : "bad") + '">' + (adb.adb ? "adb listo" : adb.enabled === false ? "adb desactivado" : "adb no encontrado") + "</span>");
    chips.push('<span class="chip ' + (ready.length ? "ok" : "warn") + '">' + (ready.length ? ready.length + tr(" movil conectado") : tr("sin movil")) + "</span>");
    chips.push('<span class="chip ' + (st.panel_seen != null && st.panel_seen < 10 ? "ok" : "") + '">' +
      (st.panel_seen == null ? "panel sin abrir" : st.panel_seen < 10 ? "panel abierto" : tr("panel visto hace ") + fmtAge(st.panel_seen)) + "</span>");
    $("status").innerHTML = chips.join("");

    let html = "";
    if (adb.error) html += '<div class="notice">' + esc(adb.error) + "</div>";
    html += devices.map((d) => {
      const hint = d.ignored ? "ignorado por el numero de serie configurado"
        : d.state === "unauthorized" ? "acepta el aviso «¿Permitir depuracion USB?» en el movil"
        : d.state === "offline" ? "desconecta y vuelve a conectar el cable"
        : d.ready ? "tunel USB listo" : "preparando…";
      const bad = d.state !== "device" || d.ignored;
      return '<div class="device' + (bad ? " bad" : "") + '">' + icon("phone") + "<div><b>" + esc(d.model || d.serial) +
        "</b><small>" + esc(d.serial) + " · " + esc(tr(hint)) + "</small></div></div>";
    }).join("");
    if (!devices.length && adb.adb) {
      html += '<div class="notice">No hay ningun movil. Conecta el cable USB y activa <b>Depuracion USB</b> en Opciones de desarrollador del movil.</div>';
    }
    $("devices").innerHTML = html;
    $("openPhone").disabled = !ready.length;
    $("pathsInfo").textContent = tr("Configuracion: ") + st.config_path;
  }

  function renderHooks(st) {
    if (!st) return;
    const lines = [];
    if (st.error) lines.push('<span class="warn">' + esc(st.error) + "</span>");
    else if (st.installed) lines.push('<span class="ok">● Conectado a Claude Code</span>');
    else lines.push("<span>○ No conectado</span>");
    if (st.others) lines.push("<span>" + tr("Tienes ") + st.others + tr(" hook(s) de permisos de otras herramientas; seguiran funcionando.") + "</span>");
    if (st.disabled) lines.push('<span class="warn">disableAllHooks esta activado en Claude Code: los hooks no se ejecutaran.</span>');
    lines.push("<span>" + tr("Archivo: ") + esc(st.path) + "</span>");
    $("hookStatus").innerHTML = lines.join("");
    $("hookInstall").textContent = st.installed ? "Volver a conectar" : "Conectar con Claude Code";
    $("hookUninstall").disabled = !st.installed;
  }

  async function hookAction(action) {
    if (action === "install" && !confirm(tr("Se anadiran tres hooks de PhoneController a la configuracion de Claude Code " +
        "(se guarda una copia del archivo antes). Las sesiones abiertas pueden necesitar reiniciarse. ¿Continuar?"))) return;
    try {
      const r = await api("/api/claude-hooks", { action: action });
      renderHooks(r.hooks);
      toast(action === "install" ? "Conectado a Claude Code" : "Desconectado de Claude Code");
    } catch (e) { toast(e.message, true); }
  }
  $("hookInstall").addEventListener("click", () => hookAction("install"));
  $("hookUninstall").addEventListener("click", () => hookAction("uninstall"));

  function fmtAge(s) { return s < 60 ? s + " s" : s < 3600 ? Math.round(s / 60) + " min" : Math.round(s / 3600) + " h"; }

  async function refreshStatus() {
    try {
      const r = await api("/api/settings");
      renderStatus(r.status);
      renderHooks(r.claude_hooks);
    } catch (e) { /* se reintenta */ }
  }

  $("ringPhone").addEventListener("click", async () => {
    try { await api("/api/ring", {}); toast("Haciendo sonar el movil (si el panel esta abierto)"); } catch (e) { toast(e.message, true); }
  });

  $("openPhone").addEventListener("click", async () => {
    try { const r = await api("/api/phone/open", {}); toast(r.message); } catch (e) { toast(e.message, true); }
  });

  // ------------------------------------------------------------ guardar
  $("save").addEventListener("click", async () => {
    try {
      const r = await api("/api/settings", { settings: draft });
      saved = r.settings;
      draft = clone(saved);
      fillFields();
      changed();
      toast("Cambios guardados");
    } catch (e) {
      $("saveBar").classList.add("err");
      $("saveMsg").textContent = e.message;
    }
  });
  $("discard").addEventListener("click", () => { draft = clone(saved); fillFields(); changed(); });
  window.addEventListener("beforeunload", (e) => {
    if (draft && JSON.stringify(draft) !== JSON.stringify(saved)) { e.preventDefault(); e.returnValue = ""; }
  });

  // ------------------------------------------------------------ arranque
  (async () => {
    if (!(await login())) return;
    try {
      const r = await api("/api/settings");
      catalog = r.catalog;
      notifyToken = r.notify_token || "";
      agentPort = (r.status && r.status.port) || agentPort;
      saved = r.settings;
      draft = clone(saved);
      bindFields();
      fillFields();
      renderStatus(r.status);
      renderHooks(r.claude_hooks);
      $("main").hidden = false;
      setInterval(refreshStatus, 3000);
    } catch (e) {
      if ($("locked").hidden) toast(e.message, true);
    }
  })();
})();
