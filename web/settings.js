/* PhoneController - pagina de configuracion (solo desde el PC) */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const icon = window.PCIcons.icon;
  const TYPE_LABELS = { builtin: "Accion", url: "Web o enlace", app: "Programa", keys: "Teclas", text: "Texto", macro: "Macro" };
  const TYPE_HELP = {
    builtin: "Acciones del sistema listas para usar.",
    url: "https://..., ms-settings:, spotify:, mailto:... (no se permiten file: ni javascript:)",
    app: "Ruta a un .exe, un acceso directo .lnk, una carpeta o un nombre como notepad.exe",
    keys: "Ejemplos: ctrl+shift+esc, win+e, alt+tab, f5, ctrl+plus",
    text: "Se escribe en la ventana activa del PC (hasta 2000 caracteres).",
    macro: "Un paso por linea: keys ctrl+c · text hola · wait 500 · app notepad.exe | args · url https://... · builtin show_desktop"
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
    el.textContent = msg;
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
        toast("Ejecutado: " + r.message);
      } catch (err) { toast(err.message, true); }
      return;
    }
    renderShortcuts();
    changed();
  });

  function openIconMenu(btn, i) {
    closeIconMenu();
    const menu = document.createElement("div");
    menu.className = "icon-menu";
    menu.innerHTML = catalog.icons.map((n) => '<button data-name="' + n + '" title="' + n + '"' + (n === draft.shortcuts[i].icon ? ' class="sel"' : "") + ">" + icon(n) + "</button>").join("");
    menu.addEventListener("click", (e) => {
      const b = e.target.closest("[data-name]");
      if (!b) return;
      draft.shortcuts[i].icon = b.dataset.name;
      closeIconMenu();
      renderShortcuts();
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

  // ------------------------------------------------------------ estado
  function renderStatus(st) {
    const adb = st.adb || {};
    const devices = adb.devices || [];
    const ready = devices.filter((d) => d.ready);
    const chips = ['<span class="chip ok">Agente en marcha</span>'];
    chips.push('<span class="chip ' + (adb.adb ? "ok" : adb.enabled === false ? "" : "bad") + '">' + (adb.adb ? "adb listo" : adb.enabled === false ? "adb desactivado" : "adb no encontrado") + "</span>");
    chips.push('<span class="chip ' + (ready.length ? "ok" : "warn") + '">' + (ready.length ? ready.length + " movil conectado" : "sin movil") + "</span>");
    chips.push('<span class="chip ' + (st.panel_seen != null && st.panel_seen < 10 ? "ok" : "") + '">' +
      (st.panel_seen == null ? "panel sin abrir" : st.panel_seen < 10 ? "panel abierto" : "panel visto hace " + fmtAge(st.panel_seen)) + "</span>");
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
        "</b><small>" + esc(d.serial) + " · " + esc(hint) + "</small></div></div>";
    }).join("");
    if (!devices.length && adb.adb) {
      html += '<div class="notice">No hay ningun movil. Conecta el cable USB y activa <b>Depuracion USB</b> en Opciones de desarrollador del movil.</div>';
    }
    $("devices").innerHTML = html;
    $("openPhone").disabled = !ready.length;
    $("pathsInfo").textContent = "Configuracion: " + st.config_path;
  }

  function renderHooks(st) {
    if (!st) return;
    const lines = [];
    if (st.error) lines.push('<span class="warn">' + esc(st.error) + "</span>");
    else if (st.installed) lines.push('<span class="ok">● Conectado a Claude Code</span>');
    else lines.push("<span>○ No conectado</span>");
    if (st.others) lines.push('<span>Tienes ' + st.others + " hook(s) de permisos de otras herramientas; seguiran funcionando.</span>");
    if (st.disabled) lines.push('<span class="warn">disableAllHooks esta activado en Claude Code: los hooks no se ejecutaran.</span>');
    lines.push("<span>Archivo: " + esc(st.path) + "</span>");
    $("hookStatus").innerHTML = lines.join("");
    $("hookInstall").textContent = st.installed ? "Volver a conectar" : "Conectar con Claude Code";
    $("hookUninstall").disabled = !st.installed;
  }

  async function hookAction(action) {
    if (action === "install" && !confirm("Se anadiran tres hooks de PhoneController a la configuracion de Claude Code " +
        "(se guarda una copia del archivo antes). Las sesiones abiertas pueden necesitar reiniciarse. ¿Continuar?")) return;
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
