/* PhoneController - panel del movil */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const icon = window.PCIcons.icon;
  const TOKEN = (document.querySelector('meta[name="pc-token"]') || {}).content || "";
  const HISTORY = 120;
  const RING = 264;   // 2*pi*42
  const FOCUS_RING = 553; // 2*pi*88
  const PAGE_REMOTE = 2;
  const PAGE_SYSTEM = 3;

  let state = null;
  let clockOffset = 0;   // hora del PC - hora del movil (ms)
  let failures = 0;
  let current = 0;
  let eventsAfter = -1;  // ultimo aviso recibido (-1 = todavia no se sabe)
  let bootId = null;     // cambia cuando el agente se reinicia

  // ---------------------------------------------------------------- utilidades
  const store = {
    get(key, def) {
      try { const v = localStorage.getItem("pc." + key); return v === null ? def : JSON.parse(v); } catch (e) { return def; }
    },
    set(key, val) { try { localStorage.setItem("pc." + key, JSON.stringify(val)); } catch (e) { /* sin almacenamiento */ } }
  };

  function esc(text) {
    return String(text == null ? "" : text).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function hydrateIcons(root) {
    root.querySelectorAll("[data-icon]").forEach((el) => {
      if (el.dataset.iconDone === el.dataset.icon) return;
      const old = el.querySelector(":scope > svg.ic");
      if (old) old.remove();
      el.insertAdjacentHTML("afterbegin", icon(el.dataset.icon));
      el.dataset.iconDone = el.dataset.icon;
    });
  }

  function setIcon(el, name) {
    if (!el || el.dataset.icon === name) return;
    el.dataset.icon = name;
    hydrateIcons(el.parentNode || el);
  }

  function setText(el, text) {
    if (el && el.textContent !== text) el.textContent = text;
  }

  function fmtBytes(b, digits) {
    if (b == null || isNaN(b)) return "--";
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0;
    while (b >= 1024 && i < units.length - 1) { b /= 1024; i++; }
    const d = digits == null ? (i >= 3 ? 1 : 0) : digits;
    return b.toFixed(i === 0 ? 0 : d) + " " + units[i];
  }
  const fmtRate = (b) => (b == null ? "--" : fmtBytes(b, b >= 1048576 ? 1 : 0) + "/s");
  function fmtPair(used, total) {
    // "12.7 / 16 GB": ambas cifras en la unidad del total
    if (used == null || !total) return fmtBytes(used, 1);
    const units = ["B", "KB", "MB", "GB", "TB"];
    let i = 0, t = total;
    while (t >= 1024 && i < units.length - 1) { t /= 1024; i++; }
    const u = used / Math.pow(1024, i);
    return u.toFixed(u < 10 ? 1 : 0) + " / " + Math.round(t) + " " + units[i];
  }
  function fmtDur(s) {
    s = Math.max(0, Math.floor(s || 0));
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0");
  }
  function fmtAge(s) {
    if (s < 45) return "ahora";
    if (s < 3600) return "hace " + Math.max(1, Math.round(s / 60)) + " min";
    if (s < 86400) return "hace " + Math.floor(s / 3600) + " h";
    return "hace " + Math.floor(s / 86400) + " d";
  }
  function fmtUptime(s) {
    const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
    return (d ? d + "d " : "") + h + "h " + m + "m";
  }
  function fmtModel(model) {
    if (!model) return "";
    const m = /^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/.exec(model);
    if (!m) return model.replace(/^claude-/, "");
    return m[1].charAt(0).toUpperCase() + m[1].slice(1) + " " + m[2] + (m[3] ? "." + m[3] : "");
  }
  function vibrate(ms) { try { navigator.vibrate && navigator.vibrate(ms); } catch (e) { /* no disponible */ } }

  let toastTimer = null;
  function toast(text, isError) {
    const el = $("toast");
    el.textContent = text;
    el.classList.toggle("err", !!isError);
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), isError ? 3500 : 1600);
  }
  function flash(el, ok) {
    if (!el) return;
    const cls = ok ? "flash-ok" : "flash-err";
    el.classList.remove("flash-ok", "flash-err");
    void el.offsetWidth;
    el.classList.add(cls);
    setTimeout(() => el.classList.remove(cls), 700);
  }

  // ---------------------------------------------------------------- API
  async function api(path, opts) {
    opts = opts || {};
    const headers = { "X-PC-Token": TOKEN };
    const init = { method: "GET", headers: headers, cache: "no-store" };
    if (opts.body !== undefined) {
      init.method = "POST";
      headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(opts.body);
    }
    if (opts.panel) headers["X-PC-Client"] = "panel";
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), opts.timeout || 6000);
    init.signal = ctrl.signal;
    let res;
    try { res = await fetch(path, init); } finally { clearTimeout(timer); }
    let data = null;
    try { data = await res.json(); } catch (e) { /* sin cuerpo */ }
    if (res.status === 403 && data && /token/.test(data.error || "")) {
      // El agente genero un token nuevo: recargar la pagina una vez para obtenerlo
      if (!sessionStorage.getItem("pc.reloaded")) {
        sessionStorage.setItem("pc.reloaded", "1");
        location.reload();
      }
    }
    if (!res.ok) throw new Error((data && data.error) || "error " + res.status);
    return data;
  }

  // ---------------------------------------------------------------- refresco
  async function poll() {
    let delay = 1000;
    try {
      const s = await api("/api/state?after=" + eventsAfter, { panel: true, timeout: 5000 });
      clockOffset = s.t - Date.now();
      state = s;
      failures = 0;
      sessionStorage.removeItem("pc.reloaded");
      setOffline(false);
      if (s.boot !== bootId) {
        // primera consulta o agente reiniciado: no repetir avisos antiguos
        bootId = s.boot;
        eventsAfter = s.events_last || 0;
      } else if (s.events && s.events.length) {
        eventsAfter = s.events[s.events.length - 1].id;
        s.events.forEach(showEvent);
      }
      render(s);
    } catch (e) {
      failures++;
      if (failures >= 3) setOffline(true);
      delay = Math.min(5000, 1000 + failures * 400);
    }
    setTimeout(poll, delay);
  }

  function setOffline(off) {
    $("offline").hidden = !off;
    $("connDot").classList.toggle("off", off);
  }

  function render(s) {
    renderHome(s);
    renderControl(s);
    renderRemote(s);
    renderSystem(s);
    renderClaude(s);
    renderUsage(s);
    renderApprovals(s);
    // Con los hooks conectados, los avisos de Claude llegan exactos como eventos
    if (!s.claude_hooks) claudeAlerts(s.claude || {}, s.features || {});
    applyPanelSettings(s.panel || {});
  }

  // ---------------------------------------------------------------- reloj
  function tick() {
    const now = new Date();
    const hh = String(now.getHours()).padStart(2, "0");
    const mm = String(now.getMinutes()).padStart(2, "0");
    const secs = state && state.panel && state.panel.clock_seconds;
    const html = hh + '<span class="colon">:</span>' + mm + (secs ? '<span class="sec">' + String(now.getSeconds()).padStart(2, "0") + "</span>" : "");
    const t = $("time");
    if (t.innerHTML !== html) t.innerHTML = html;
    setText($("date"), now.toLocaleDateString("es", { weekday: "long", day: "numeric", month: "long" }));
  }

  // ---------------------------------------------------------------- INICIO
  let gaugeSig = "";
  const gaugeEls = {};

  function sparkPath(values) {
    if (!values || values.length < 2) return ["", ""];
    const w = 120, h = 30;
    const step = w / (HISTORY - 1);
    const x0 = w - (values.length - 1) * step;
    // escala automatica: se ve la variacion aunque el valor sea casi constante
    let lo = Math.min.apply(null, values), hi = Math.max.apply(null, values);
    lo = Math.max(0, lo - 8);
    hi = Math.min(100, hi + 8);
    if (hi - lo < 25) { const mid = (hi + lo) / 2; lo = Math.max(0, mid - 12.5); hi = Math.min(100, lo + 25); }
    let line = "";
    values.forEach((v, i) => {
      const y = h - Math.max(0, Math.min(1, ((v || 0) - lo) / (hi - lo))) * (h - 4) - 2;
      line += (i ? "L" : "M") + (x0 + i * step).toFixed(1) + " " + y.toFixed(1);
    });
    return [line + "L" + w + " " + h + "L" + x0.toFixed(1) + " " + h + "Z", line];
  }

  function buildGauges(list) {
    const box = $("gauges");
    box.innerHTML = list.map((g) =>
      '<div class="card gauge' + (g.spark ? " has-spark" : "") + '" id="g-' + g.key + '" style="--c:var(--' + g.color + ')">' +
        '<div class="ring"><div class="ring-in"><svg viewBox="0 0 100 100"><circle class="bg" cx="50" cy="50" r="42"/>' +
        '<circle class="fg" cx="50" cy="50" r="42"/></svg><div class="ring-val"><b>--</b><small>%</small></div></div></div>' +
        '<div class="g-name">' + g.name + '</div><div class="g-sub">&nbsp;</div>' +
        (g.spark ? '<svg class="spark" viewBox="0 0 120 30" preserveAspectRatio="none"><path class="a"/><path class="l"/></svg>' : "") +
      "</div>").join("");
    box.style.gridTemplateColumns = window.matchMedia("(orientation: portrait)").matches ? "" : "repeat(" + list.length + ", minmax(0, 1fr))";
    list.forEach((g) => {
      const el = $("g-" + g.key);
      gaugeEls[g.key] = {
        fg: el.querySelector(".fg"), val: el.querySelector(".ring-val b"), sub: el.querySelector(".g-sub"),
        area: el.querySelector(".spark .a"), line: el.querySelector(".spark .l")
      };
    });
  }

  function setGauge(key, pct, sub, hist) {
    const g = gaugeEls[key];
    if (!g) return;
    const p = Math.max(0, Math.min(100, pct || 0));
    g.fg.style.strokeDashoffset = (RING * (1 - p / 100)).toFixed(1);
    setText(g.val, pct == null ? "--" : String(Math.round(p)));
    setText(g.sub, sub || " ");
    if (g.line && hist) {
      const [a, l] = sparkPath(hist);
      g.area.setAttribute("d", a);
      g.line.setAttribute("d", l);
    }
  }

  function systemDrive(drives) {
    if (!drives || !drives.length) return null;
    return drives.find((d) => d.name.toUpperCase() === "C:") || drives[0];
  }

  function renderHome(s) {
    const sys = s.system || {};
    setText($("host"), s.host || "PC");
    const up = $("upPill");
    const upHtml = icon("clock") + "encendido <b>" + fmtUptime(sys.uptime || 0) + "</b>";
    if (up.innerHTML !== upHtml) up.innerHTML = upHtml;
    const bat = sys.battery;
    const batEl = $("pcBatPill");
    batEl.hidden = !bat;
    if (bat) {
      const html = icon(bat.ac ? "bolt" : "battery") + "<b>" + bat.pct + "%</b>" + (bat.ac ? (bat.charging ? " cargando" : " enchufado") : "");
      if (batEl.innerHTML !== html) batEl.innerHTML = html;
    }

    const list = [{ key: "cpu", name: "CPU", color: "cpu", spark: true }, { key: "ram", name: "RAM", color: "ram", spark: true }];
    if (sys.gpu) list.push({ key: "gpu", name: "GPU", color: "gpu", spark: true });
    if (systemDrive(sys.drives)) list.push({ key: "disk", name: "Disco", color: "disk", spark: true });
    const sig = list.map((g) => g.key).join(",") + (window.matchMedia("(orientation: portrait)").matches ? "p" : "l");
    if (sig !== gaugeSig) { gaugeSig = sig; buildGauges(list); }
    const h = s.history || {};
    setGauge("cpu", sys.cpu, sys.ghz ? sys.ghz.toFixed(1) + " GHz" : (sys.threads ? sys.threads + " hilos" : ""), h.cpu);
    if (sys.mem) setGauge("ram", sys.mem.pct, fmtPair(sys.mem.used, sys.mem.total), h.mem);
    if (sys.gpu) {
      const vram = sys.gpu.vram_used != null && sys.gpu.vram_total ? "VRAM " + fmtPair(sys.gpu.vram_used, sys.gpu.vram_total) : "";
      setGauge("gpu", sys.gpu.pct, vram, h.gpu);
    }
    const drive = systemDrive(sys.drives);
    if (drive) setGauge("disk", drive.pct, fmtBytes(drive.free, 0) + " libres", h.disk);

    // Claude
    const c = s.claude || {};
    const strip = $("claudeStrip");
    strip.hidden = c.enabled === false;
    const sessions = c.sessions || [];
    const active = c.active || 0;
    const attention = c.attention || 0;
    let line = "sin sesiones recientes";
    if (sessions.length) {
      const parts = [];
      if (active) parts.push(active + (active === 1 ? " trabajando" : " trabajando"));
      const blocked = sessions.filter((x) => x.state === "blocked").length;
      const waiting = sessions.filter((x) => x.state === "waiting").length;
      if (blocked) parts.push(blocked + " necesita" + (blocked === 1 ? "" : "n") + " atencion");
      if (waiting) parts.push(waiting + " te espera" + (waiting === 1 ? "" : "n"));
      line = parts.join(" · ") || sessions.length + " recientes";
    }
    setText($("claudeLine"), line);
    setText($("claudeCount"), String(active));
    strip.classList.toggle("busy", active > 0);
    $("claudeBadge").hidden = !attention;

    // clima
    const w = s.weather;
    $("weatherMini").hidden = !w;
    if (w) {
      const [ic, desc] = wx(w.code, w.is_day);
      const unit = w.units === "fahrenheit" ? "°F" : "°";
      const iconHtml = icon(ic);
      if ($("wxIcon").innerHTML !== iconHtml) $("wxIcon").innerHTML = iconHtml;
      setText($("wxTemp"), w.temp == null ? "--" : Math.round(w.temp) + unit);
      setText($("wxDesc"), desc + (w.place ? " · " + w.place.split(",")[0] : ""));
      const days = (w.days || []).slice(1, 4).map((d) => {
        const date = new Date(d.date + "T12:00:00");
        return '<div class="wx-day">' + esc(date.toLocaleDateString("es", { weekday: "short" }).replace(".", "")) +
          icon(wx(d.code, true)[0]) + "<b>" + Math.round(d.max) + "°</b>" + Math.round(d.min) + "°</div>";
      }).join("");
      if ($("wxDays").innerHTML !== days) $("wxDays").innerHTML = days;
    }

    // musica (mini)
    const m = s.media;
    $("mediaMini").hidden = !m;
    if (m) {
      setText($("miniTitle"), m.title);
      setText($("miniArtist"), [m.artist, m.app].filter(Boolean).join(" · "));
      setArt($("miniArt"), m.art);
      const playIcon = icon(m.status === "playing" ? "pause" : "play");
      if ($("miniPlay").innerHTML !== playIcon) $("miniPlay").innerHTML = playIcon;
    }
  }

  function wx(code, day) {
    if (code === 0) return [day ? "sun" : "moon", "Despejado"];
    if (code === 1) return [day ? "cloud-sun" : "cloud-moon", "Casi despejado"];
    if (code === 2) return [day ? "cloud-sun" : "cloud-moon", "Parcialmente nublado"];
    if (code === 3) return ["cloud", "Nublado"];
    if (code === 45 || code === 48) return ["fog", "Niebla"];
    if (code >= 51 && code <= 57) return ["drizzle", "Llovizna"];
    if (code >= 61 && code <= 67) return ["rain", "Lluvia"];
    if (code >= 80 && code <= 82) return ["rain", "Chubascos"];
    if ((code >= 71 && code <= 77) || code === 85 || code === 86) return ["snow", "Nieve"];
    if (code >= 95) return ["storm", "Tormenta"];
    return ["cloud", ""];
  }

  function setArt(img, key) {
    const wrap = img.closest(".art-wrap");
    if (!key) {
      img.removeAttribute("src");
      img.dataset.key = "";
      if (wrap) wrap.classList.remove("has-art");
      return;
    }
    if (img.dataset.key === key) return;
    img.dataset.key = key;
    img.onload = () => wrap && wrap.classList.add("has-art");
    img.onerror = () => wrap && wrap.classList.remove("has-art");
    img.src = "/api/media/art?k=" + encodeURIComponent(key);
  }

  // ---------------------------------------------------------------- CONTROL
  let shortcutSig = "";
  let volDragging = false;
  let volSentAt = 0;
  let volTimer = null;

  function renderControl(s) {
    const m = s.media;
    const card = $("mediaCard");
    card.classList.toggle("idle", !m);
    if (m) {
      setText($("mApp"), m.app || "Multimedia");
      setText($("mTitle"), m.title);
      setText($("mArtist"), m.artist || m.album || "");
      setIcon($("mPlay"), m.status === "playing" ? "pause" : "play");
    } else {
      setText($("mApp"), "Multimedia");
      setText($("mTitle"), "Nada sonando");
      setText($("mArtist"), "Pon musica o un video en el PC");
      setIcon($("mPlay"), "play");
    }
    setArt($("mArt"), m && m.art);
    mediaTick();

    const a = s.audio || {};
    const vol = $("vol");
    if (a.volume == null) {
      vol.disabled = true;
      setText($("volVal"), "--");
    } else {
      vol.disabled = false;
      if (!volDragging && Date.now() - volSentAt > 1500) {
        vol.value = a.volume;
        updateVolUi(a.volume);
      }
    }
    const mute = $("muteBtn");
    mute.classList.toggle("on", !!a.muted);
    setIcon(mute, a.muted ? "volume-x" : "volume");
    const mic = $("micBtn");
    mic.hidden = a.mic_muted == null;
    mic.classList.toggle("on", !!a.mic_muted);
    setIcon(mic, a.mic_muted ? "mic-off" : "mic");

    const b = s.brightness || {};
    $("brightRow").hidden = !b.available;
    if (b.available && !brightDragging && Date.now() - brightSentAt > 3000 && b.level != null) {
      $("bright").value = b.level;
      updateBrightUi(b.level);
    }

    const list = s.shortcuts || [];
    const sig = JSON.stringify(list);
    if (sig !== shortcutSig) {
      shortcutSig = sig;
      $("shortcuts").innerHTML = list.length
        ? list.map((x) => x.confirm
          ? '<button class="sc confirm" data-hold="' + esc(x.id) + '">' + icon(x.icon) + "<span>" + esc(x.label) +
            '</span><small class="hold-hint">mantener</small></button>'
          : '<button class="sc" data-sc="' + esc(x.id) + '">' + icon(x.icon) + "<span>" + esc(x.label) + "</span></button>").join("")
        : '<div class="empty">No hay accesos directos. Anadelos desde la configuracion del PC.</div>';
    }
  }

  let brightDragging = false;
  let brightSentAt = 0;
  let brightTimer = null;

  function updateBrightUi(v) {
    $("bright").style.setProperty("--p", v + "%");
    setText($("brightVal"), String(Math.round(v)));
  }

  function sendBrightness() {
    brightSentAt = Date.now();
    api("/api/brightness", { body: { level: +$("bright").value }, timeout: 15000 }).catch((err) => toast(err.message, true));
  }

  $("bright").addEventListener("input", () => {
    brightDragging = true;
    updateBrightUi(+$("bright").value);
    clearTimeout(brightTimer);
    brightTimer = setTimeout(sendBrightness, 350);  // cambiar el brillo tarda un poco: no saturar
  });
  $("bright").addEventListener("change", () => { setTimeout(() => { brightDragging = false; }, 1500); });

  function updateVolUi(v) {
    const vol = $("vol");
    vol.style.setProperty("--p", v + "%");
    setText($("volVal"), String(Math.round(v)));
  }

  function mediaTick() {
    const m = state && state.media;
    if (!m || !m.duration) {
      $("mBar").style.width = "0%";
      setText($("mPos"), "");
      setText($("mDur"), "");
      return;
    }
    let pos = m.position || 0;
    if (m.status === "playing" && m.updated) pos += (Date.now() + clockOffset - m.updated) / 1000;
    pos = Math.max(0, Math.min(pos, m.duration));
    $("mBar").style.width = (100 * pos / m.duration).toFixed(2) + "%";
    setText($("mPos"), fmtDur(pos));
    setText($("mDur"), fmtDur(m.duration));
  }

  // ---------------------------------------------------------------- SISTEMA
  let coreCount = -1;

  function renderSystem(s) {
    const sys = s.system || {};
    setText($("cpuName"), sys.cpu_name || "");
    setText($("cpuPct"), sys.cpu == null ? "--" : Math.round(sys.cpu) + "%");
    setText($("cpuGhz"), (sys.ghz ? sys.ghz.toFixed(2) + " GHz · " : "") + (sys.threads || "?") + " hilos");
    const cores = sys.cores || [];
    if (cores.length !== coreCount) {
      coreCount = cores.length;
      $("cores").innerHTML = cores.map(() => '<div class="core"><i></i></div>').join("");
    }
    const bars = $("cores").children;
    cores.forEach((v, i) => { bars[i].firstChild.style.height = v + "%"; });

    const net = sys.net || {};
    setText($("netRx"), fmtRate(net.rx));
    setText($("netTx"), fmtRate(net.tx));
    const h = s.history || {};
    const peak = Math.max(0, ...(h.rx || [0]), ...(h.tx || [0]));
    setText($("netPeak"), "max " + fmtRate(peak));
    if (current === PAGE_SYSTEM) drawNet();

    const procs = s.procs || [];
    const watchedNames = new Set((s.watches || []).map((w) => w.name));
    const ph = procs.map((p) =>
      '<div class="proc' + (watchedNames.has(p.name.toLowerCase()) ? " watched" : "") + '" data-proc="' + esc(p.name) +
      '" title="Toca para que te avise cuando termine"><span>' + esc(p.name) + '</span><span class="' + (p.cpu >= 20 ? "hot" : "") + '">' +
      p.cpu.toFixed(1) + "%</span><span>" + fmtBytes(p.mem, 0) + "</span></div>").join("");
    if ($("procs").innerHTML !== ph) $("procs").innerHTML = ph || '<div class="empty">Sin datos</div>';

    const gpu = sys.gpu;
    setText($("gpuName"), sys.gpu_name || "");
    $("gpuBar").style.width = (gpu ? gpu.pct : 0) + "%";
    setText($("gpuPct"), gpu ? gpu.pct + "%" : "--");
    const vramPct = gpu && gpu.vram_total && gpu.vram_used != null ? 100 * gpu.vram_used / gpu.vram_total : 0;
    $("vramBar").style.width = vramPct.toFixed(1) + "%";
    setText($("vramTxt"), gpu && gpu.vram_used != null ? fmtBytes(gpu.vram_used, 1) + (gpu.vram_total ? " / " + fmtBytes(gpu.vram_total, 0) : "") : "--");
    const mem = sys.mem;
    $("ramBar").style.width = (mem ? mem.pct : 0) + "%";
    setText($("ramTxt"), mem ? fmtBytes(mem.used, 1) + " / " + fmtBytes(mem.total, 0) : "--");

    const io = sys.disk_io;
    setText($("diskIo"), io ? "L " + fmtRate(io.read) + " · E " + fmtRate(io.write) : "");
    $("diskBar").style.width = (io && io.active != null ? io.active : 0) + "%";
    setText($("diskAct"), io && io.active != null ? io.active + "%" : "--");
    const dh = (sys.drives || []).map((d) =>
      '<div class="drive-row"><div class="drive-top"><b>' + esc(d.name + (d.label ? " " + d.label : "")) + "</b><span>" +
      fmtBytes(d.free, 0) + " libres de " + fmtBytes(d.total, 0) + '</span></div><div class="bar" style="--c:' +
      (d.pct >= 90 ? "var(--bad)" : d.pct >= 75 ? "var(--warn)" : "var(--disk)") + '"><i style="width:' + d.pct + '%"></i></div></div>').join("");
    if ($("drives").innerHTML !== dh) $("drives").innerHTML = dh || '<div class="empty">Sin discos</div>';
  }

  function drawNet() {
    const c = $("netChart");
    if (!c || !state) return;
    const dpr = window.devicePixelRatio || 1;
    const w = c.clientWidth, h = c.clientHeight;
    if (!w || !h) return;
    if (c.width !== Math.round(w * dpr) || c.height !== Math.round(h * dpr)) {
      c.width = Math.round(w * dpr);
      c.height = Math.round(h * dpr);
    }
    const ctx = c.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    const hist = state.history || {};
    const rx = hist.rx || [], tx = hist.tx || [];
    const max = Math.max(50 * 1024, ...rx, ...tx) * 1.15;
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    for (let i = 1; i < 4; i++) {
      const y = Math.round(h * i / 4) + 0.5;
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(w, y); ctx.stroke();
    }
    const css = getComputedStyle(document.documentElement);
    drawSeries(ctx, rx, max, w, h, css.getPropertyValue("--cpu").trim() || "#38bdf8");
    drawSeries(ctx, tx, max, w, h, css.getPropertyValue("--gpu").trim() || "#f472b6");
  }

  function drawSeries(ctx, values, max, w, h, color) {
    if (values.length < 2) return;
    const step = w / (HISTORY - 1);
    const x0 = w - (values.length - 1) * step;
    ctx.beginPath();
    values.forEach((v, i) => {
      const x = x0 + i * step, y = h - (v / max) * (h - 4) - 2;
      if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    });
    ctx.strokeStyle = color;
    ctx.lineWidth = 1.8;
    ctx.lineJoin = "round";
    ctx.stroke();
    ctx.lineTo(w, h);
    ctx.lineTo(x0, h);
    ctx.closePath();
    const grad = ctx.createLinearGradient(0, 0, 0, h);
    grad.addColorStop(0, color + "55");
    grad.addColorStop(1, color + "00");
    ctx.fillStyle = grad;
    ctx.fill();
  }

  // ---------------------------------------------------------------- CLAUDE
  const STATES = {
    blocked: ["Necesita atencion", (t) => "Lleva un rato con " + (t || "una herramienta") + ": puede estar esperando tu permiso"],
    tool: ["Usando " , null],
    working: ["Pensando", null],
    waiting: ["Te toca", () => "Termino su turno y espera tu respuesta"],
    idle: ["Inactiva", null]
  };
  let sessionsSig = "";

  function renderClaude(s) {
    const c = s.claude || {};
    const list = c.sessions || [];
    let summary;
    if (c.enabled === false) summary = "Desactivado en la configuracion del PC";
    else if (!list.length) summary = "Sin sesiones en la ultima hora";
    else {
      const parts = [list.length + (list.length === 1 ? " sesion reciente" : " sesiones recientes")];
      if (c.active) parts.push(c.active + " activa" + (c.active === 1 ? "" : "s"));
      if (c.attention) parts.push(c.attention + " te espera" + (c.attention === 1 ? "" : "n"));
      summary = parts.join(" · ");
    }
    setText($("claudeSummary"), summary);
    const hist = s.approvals_history || [];
    const gh = s.github;
    const sig = JSON.stringify([list.map((x) => [x.id, x.state, x.tool, x.title, x.branch, x.model, fmtAge(x.age)]),
      hist.map((h) => [h.t, h.outcome]), gh]);
    if (sig === sessionsSig) return;
    sessionsSig = sig;
    let ghHtml = "";
    if (gh) {
      const row = (pr, extra) => '<a class="gh-row" href="' + esc(pr.url) + '" target="_blank" rel="noopener">' + extra +
        '<span class="g-t">' + esc(pr.title) + "</span><small>" + esc(pr.repo.split("/").pop()) + "#" + pr.number + "</small></a>";
      ghHtml = '<div class="card gh-card"><div class="card-head"><span>' + icon("pr") + "GitHub" +
        (gh.login ? " · @" + esc(gh.login) : "") + "</span><small>" + (gh.error ? esc(gh.error) : "se actualiza cada 3 min") + "</small></div>";
      if (!gh.error) {
        if ((gh.review || []).length) {
          ghHtml += '<div class="gh-sub">Esperan tu revision (' + gh.review_count + ")</div>" +
            gh.review.map((pr) => row(pr, '<span class="ci PENDING"></span>')).join("");
        }
        ghHtml += '<div class="gh-sub">Tus PRs abiertos</div>' + ((gh.mine || []).length
          ? gh.mine.map((pr) => row(pr, '<span class="ci ' + esc(pr.ci || "") + '" title="' + esc(pr.ci || "sin CI") + '"></span>')).join("")
          : '<div class="ap-row"><span>No tienes PRs abiertos</span></div>');
      }
      ghHtml += "</div>";
    }
    const histHtml = hist.length ? '<div class="card ap-hist"><div class="card-head"><span>' + icon("check") +
      "Permisos recientes</span><small>respondidos desde el movil o el PC</small></div>" +
      hist.map((h) => {
        const cls = /permitida/.test(h.outcome) ? "ok" : h.outcome === "denegada" ? "no" : "";
        const when = new Date(h.t).toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" });
        const from = h.device ? " desde el " + h.device : "";
        return '<div class="ap-row"><span>' + esc(h.title) + " · " + esc(h.session) + '</span><span class="' + cls + '">' +
          esc(h.outcome + from) + " · " + when + "</span></div>";
      }).join("") + "</div>" : "";
    $("sessions").innerHTML = list.length ? list.map((x) => {
      const def = STATES[x.state] || STATES.idle;
      const label = x.state === "tool" ? "Usando " + (x.tool || "herramienta") : def[0];
      const hint = def[1] ? def[1](x.tool) : "";
      const meta = [];
      meta.push("<span>" + icon("folder") + esc(x.project) + "</span>");
      if (x.branch && x.branch !== "HEAD") meta.push("<span>" + icon("branch") + esc(x.branch) + "</span>");
      if (x.model) meta.push("<span>" + icon("sparkle") + esc(fmtModel(x.model)) + "</span>");
      return '<div class="card sess ' + esc(x.state) + '">' +
        '<div class="sess-top"><span class="badge">' + esc(label) + '</span><span class="sess-age">' + fmtAge(x.age) + "</span></div>" +
        '<div class="sess-title">' + esc(x.title) + "</div>" +
        '<div class="sess-meta">' + meta.join("") + "</div>" +
        (hint ? '<div class="sess-hint">' + esc(hint) + "</div>" : "") +
        "</div>";
    }).join("") + ghHtml + histHtml : '<div class="empty">' + esc(summary) + "</div>" + ghHtml + histHtml;
  }

  // ---------------------------------------------------------------- sonido
  let audioCtx = null;

  function ensureAudio() {
    if (audioCtx) {
      if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
      return;
    }
    try { audioCtx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) { audioCtx = null; }
  }

  function tone(freqs, gap, length, volume) {
    if (!audioCtx) return;
    try {
      freqs.forEach((f, i) => {
        const t = audioCtx.currentTime + i * gap;
        const o = audioCtx.createOscillator(), g = audioCtx.createGain();
        o.type = "sine";
        o.frequency.value = f;
        g.gain.setValueAtTime(0.0001, t);
        g.gain.exponentialRampToValueAtTime(volume || 0.25, t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, t + length);
        o.connect(g).connect(audioCtx.destination);
        o.start(t);
        o.stop(t + length + 0.02);
      });
    } catch (e) { /* sin audio */ }
  }

  // ---------------------------------------------------------------- avisos (eventos)
  const EVENT_ICON = { claude: "sparkle", process: "check", alert: "bolt", ring: "phone", file: "download", github: "pr" };

  function showEvent(e) {
    const f = (state && state.features) || {};
    if (e.kind === "claude" && f.claude_alerts === false) return;
    if (e.kind === "ring") { startRing(); return; }
    const box = $("banners");
    const el = document.createElement("div");
    el.className = "banner " + (e.kind === "claude" ? "claude" : esc(e.level || "info"));
    el.innerHTML = '<span class="b-icon">' + icon(EVENT_ICON[e.kind] || "bell") + '</span><span class="b-text"><b>' +
      esc(e.title) + "</b><span>" + esc(e.body || "") + "</span></span>";
    const close = () => { el.classList.add("out"); setTimeout(() => el.remove(), 300); };
    el.addEventListener("click", close);
    box.prepend(el);
    while (box.children.length > 4) box.lastChild.remove();
    setTimeout(close, e.level === "danger" ? 12000 : 7000);
    vibrate(e.level === "danger" || e.state === "attention" ? [220, 90, 220, 90, 220] : [120, 70, 120]);
    tone(e.level === "success" ? [660, 880] : [880, 660], 0.16, 0.22, 0.18);
    undimFor(30000);
  }

  // ---------------------------------------------------------------- permisos de Claude
  let apCurrent = null;
  let apReady = 0;
  let apBuzz = null;
  const apAcked = new Set();
  let apBusy = false;

  function apField(f) {
    const label = "<label>" + esc(f.label) + "</label>";
    if (f.kind === "code" || f.kind === "old" || f.kind === "new") {
      const cls = f.kind === "code" ? "" : " " + f.kind;
      return '<div class="ap-field">' + label + '<pre class="ap-code' + cls + '">' + esc(f.text) + "</pre></div>";
    }
    if (f.kind === "path") return '<div class="ap-field">' + label + '<div class="ap-path">' + esc(f.text) + "</div></div>";
    return '<div class="ap-field">' + label + "<p>" + esc(f.text) + "</p></div>";
  }

  function renderApprovals(s) {
    const list = s.approvals || [];
    const status = $("apStatus");
    status.classList.toggle("on", !!(s.claude_hooks && s.approvals_on));
    setText(status, !s.claude_hooks ? "aprobaciones: sin conectar" : s.approvals_on ? "aprobaciones activas" : "aprobaciones desactivadas");
    if (!list.length) { hideApproval(); return; }
    // Confirmar al PC que este panel muestra las peticiones (solo si la pantalla esta visible)
    if (document.visibilityState === "visible") {
      list.forEach((x) => {
        if (apAcked.has(x.id)) return;
        apAcked.add(x.id);
        api("/api/approval/ack", { body: { id: x.id } }).catch(() => apAcked.delete(x.id));
      });
    }
    const cur = (apCurrent && list.find((x) => x.id === apCurrent.id)) || list[0];
    if (!apCurrent || apCurrent.id !== cur.id) showApproval(cur);
    else apCurrent = cur;
    setText($("apCount"), list.length > 1 ? list.length + " pendientes" : "");
    apTick();
  }

  function showApproval(req) {
    apCurrent = req;
    apBusy = false;
    $("approval").hidden = false;
    setText($("apTitle"), req.title);
    setText($("apSession"), "Claude Code · " + req.session + (req.project && req.project !== req.session ? " · " + req.project : ""));
    const where = req.cwd ? apField({ label: "Carpeta de la sesion", text: req.cwd, kind: "path" }) : "";
    const mode = req.mode ? apField({ label: "Modo de permisos", text: req.mode, kind: "text" }) : "";
    $("apBody").innerHTML = (req.fields.map(apField).join("") || '<div class="ap-field"><p>Sin detalles</p></div>') + where + mode;
    $("apBody").scrollTop = 0;
    const note = $("apNote");
    note.hidden = !req.truncated;
    note.textContent = req.truncated ? "Es demasiado largo para revisarlo entero aqui. Puedes denegarlo o responder en el PC." : "";
    const always = $("apAlways");
    always.hidden = !req.rules.length;
    setText($("apRule"), req.rules.join(", "));
    $("apReasonBox").hidden = true;
    $("apReason").value = "";
    // Un instante sin botones activos: evita aprobar por un toque que iba a otra cosa
    apReady = Date.now() + 800;
    setApButtons(false);
    setTimeout(() => setApButtons(true), 820);
    vibrate([250, 100, 250]);
    tone([740, 988, 1175], 0.13, 0.2, 0.25);
    undimFor(60000);
    clearInterval(apBuzz);
    apBuzz = setInterval(() => { vibrate([180, 90, 180]); tone([988], 0, 0.18, 0.15); }, 15000);
  }

  function setApButtons(on) {
    const truncated = apCurrent && apCurrent.truncated;
    $("apAllow").disabled = !on || truncated;
    $("apAlways").disabled = !on || truncated;
    $("apDeny").disabled = !on;
    $("apReasonSend").disabled = !on;
    $("apPc").disabled = !on;
    $("apWhy").disabled = !on;
  }

  function hideApproval() {
    if ($("approval").hidden) return;
    $("approval").hidden = true;
    apCurrent = null;
    clearInterval(apBuzz);
  }

  function apTick() {
    if (!apCurrent) return;
    const left = apCurrent.expires - (Date.now() + clockOffset);
    const total = Math.max(1, apCurrent.expires - apCurrent.created);
    $("apTimer").style.width = Math.max(0, Math.min(100, 100 * left / total)).toFixed(1) + "%";
  }

  async function apDecide(action, message) {
    if (!apCurrent || apBusy || Date.now() < apReady) return;
    apBusy = true;
    setApButtons(false);
    const req = apCurrent;
    vibrate(20);
    try {
      const r = await api("/api/approval", { body: { id: req.id, action: action, message: message || "" } });
      toast(r.message === "permitida" ? "✓ Permitido" : r.message === "denegada" ? "Denegado" : "✓ " + r.message);
      if (state) state.approvals = (state.approvals || []).filter((x) => x.id !== req.id);
      apCurrent = null;
      renderApprovals(state || {});
    } catch (e) {
      toast(e.message, true);
      apBusy = false;
      setApButtons(true);
    }
  }

  $("apAllow").addEventListener("click", () => apDecide("allow"));
  $("apAlways").addEventListener("click", () => apDecide("always"));
  $("apDeny").addEventListener("click", () => apDecide("deny"));
  $("apPc").addEventListener("click", () => apDecide("pc"));
  $("apWhy").addEventListener("click", () => {
    $("apReasonBox").hidden = false;
    $("apReason").focus();
  });
  $("apReasonSend").addEventListener("click", () => apDecide("deny", $("apReason").value));
  $("apReason").addEventListener("keydown", (e) => { if (e.key === "Enter") apDecide("deny", $("apReason").value); });
  setInterval(apTick, 1000);

  // ---------------------------------------------------------------- avisos de Claude (sin hooks)
  let prevClaude = null;

  function claudeAlerts(c, features) {
    const list = c.sessions || [];
    const now = {};
    list.forEach((x) => { now[x.id] = x.state; });
    if (prevClaude && features.claude_alerts !== false) {
      list.forEach((x) => {
        const before = prevClaude[x.id];
        if (!before || before === x.state) return;
        if (x.state !== "waiting" && x.state !== "blocked") return;
        if (!["working", "tool", "blocked"].includes(before)) return;
        const title = x.title.length > 42 ? x.title.slice(0, 41) + "…" : x.title;
        vibrate(x.state === "blocked" ? [220, 90, 220, 90, 220] : [120, 70, 120]);
        toast("Claude · " + title + (x.state === "blocked" ? ": necesita atencion" : ": te toca"));
      });
    }
    prevClaude = now;
  }

  // ---------------------------------------------------------------- HOY EN EL PC
  function fmtHM(s) {
    const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
    return h ? h + " h " + m + " min" : Math.max(m, s > 0 ? 1 : 0) + " min";
  }

  function renderUsage(s) {
    const u = s.usage || {};
    const enabled = u.enabled !== false;
    $("usageCard").hidden = !enabled;
    document.querySelector(".page-focus").classList.toggle("no-usage", !enabled);
    if (!enabled) return;
    setText($("usageTotal"), u.total ? fmtHM(u.total) + " de actividad" : "");
    const apps = u.apps || [];
    const max = apps.length ? apps[0].seconds : 1;
    const html = apps.map((a) =>
      '<div class="use-row' + (a.name === u.current ? " now" : "") + '"><div class="use-top"><span>' + esc(a.name) +
      "</span><span>" + fmtHM(a.seconds) + '</span></div><div class="bar"><i style="width:' +
      (100 * a.seconds / max).toFixed(1) + '%"></i></div></div>').join("") ||
      '<div class="empty">Aun no hay datos de hoy. Se cuenta el tiempo de la ventana activa mientras usas el PC.</div>';
    if ($("usage").innerHTML !== html) $("usage").innerHTML = html;
  }

  // ---------------------------------------------------------------- MANDO
  const rq = [];
  let rqBusy = false;
  let remoteErrAt = 0;
  let remoteMode = "pad";
  let live = false;
  let liveTimer = null;
  let screenUrl = null;
  let screenBusy = false;
  let lastCursor = null;

  function remoteSend(cmd) {
    if (cmd.type === "move" || cmd.type === "scroll") {
      const last = rq[rq.length - 1];
      if (last && last.type === cmd.type) {
        last.dx = (last.dx || 0) + (cmd.dx || 0);
        last.dy = (last.dy || 0) + (cmd.dy || 0);
        return pump();
      }
    }
    rq.push(Object.assign({}, cmd));
    return pump();
  }

  async function pump() {
    if (rqBusy) return;
    rqBusy = true;
    while (rq.length) {
      const cmd = rq.shift();
      if ((cmd.type === "move" || cmd.type === "scroll") && !Math.round(cmd.dx || 0) && !Math.round(cmd.dy || 0)) continue;
      try {
        await api("/api/remote", { body: cmd, timeout: 4000 });
      } catch (e) {
        if (Date.now() - remoteErrAt > 4000) { remoteErrAt = Date.now(); toast(e.message, true); }
      }
    }
    rqBusy = false;
  }

  function renderRemote(s) {
    const f = s.features || {};
    const remoteOn = f.remote !== false;
    $("remoteOff").hidden = remoteOn;
    $("pad").hidden = !remoteOn || remoteMode !== "pad";
    $("padButtons").hidden = !remoteOn || remoteMode !== "pad";
    $("screenView").hidden = !remoteOn || remoteMode !== "screen";
    $("slidesView").hidden = !remoteOn || remoteMode !== "slides";
    $("kbForm").hidden = !remoteOn;
    $("keys").hidden = !remoteOn;
    document.querySelector(".kb-card").hidden = !remoteOn && f.clipboard === false;
    document.querySelector('.seg-btn[data-mode="screen"]').hidden = f.screen === false;
    $("liveBtn").hidden = remoteMode !== "screen" || f.screen === false;
    $("clipRow").hidden = f.clipboard === false;
    if (f.screen === false && remoteMode === "screen") setRemoteMode("pad");
  }

  function setRemoteMode(mode) {
    remoteMode = mode;
    document.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.mode === mode));
    if (state) renderRemote(state);
    if (mode === "screen") refreshScreen();
    updateLive();
  }

  document.querySelectorAll(".seg-btn").forEach((b) => {
    b.addEventListener("click", () => { vibrate(8); setRemoteMode(b.dataset.mode); });
  });

  // --- touchpad
  const pad = $("pad");
  const fingers = new Map();
  const acc = { mx: 0, my: 0, sx: 0, sy: 0 };
  let gesture = { start: 0, moved: false, max: 0, dragging: false };
  let holdTimer = null;

  function accel(d, dt) {
    const speed = Math.abs(d) / Math.max(dt, 4);       // px por ms
    return d * 1.9 * (1 + Math.min(2.6, speed * 1.3));
  }

  function touchDot(id, x, y) {
    let dot = pad.querySelector('[data-touch="' + id + '"]');
    const r = pad.getBoundingClientRect();
    if (!dot) {
      dot = document.createElement("i");
      dot.className = "pad-touch";
      dot.dataset.touch = id;
      pad.appendChild(dot);
    }
    dot.style.left = (x - r.left) + "px";
    dot.style.top = (y - r.top) + "px";
  }

  pad.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    try { pad.setPointerCapture(e.pointerId); } catch (err) { /* sin captura */ }
    fingers.set(e.pointerId, { x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, t: performance.now() });
    touchDot(e.pointerId, e.clientX, e.clientY);
    pad.classList.add("active");
    if (fingers.size === 1) {
      gesture = { start: performance.now(), moved: false, max: 1, dragging: false };
      clearTimeout(holdTimer);
      holdTimer = setTimeout(() => {
        if (!gesture.moved && fingers.size === 1) {
          gesture.dragging = true;
          pad.classList.add("dragging");
          vibrate(35);
          remoteSend({ type: "down", button: "left" });
        }
      }, 480);
    } else {
      gesture.max = Math.max(gesture.max, fingers.size);
      clearTimeout(holdTimer);
    }
  });

  pad.addEventListener("pointermove", (e) => {
    const f = fingers.get(e.pointerId);
    if (!f) return;
    const now = performance.now();
    const dx = e.clientX - f.x, dy = e.clientY - f.y, dt = now - f.t;
    f.x = e.clientX; f.y = e.clientY; f.t = now;
    touchDot(e.pointerId, e.clientX, e.clientY);
    if (Math.hypot(e.clientX - f.sx, e.clientY - f.sy) > 9) { gesture.moved = true; clearTimeout(holdTimer); }
    if (fingers.size === 1) {
      acc.mx += accel(dx, dt);
      acc.my += accel(dy, dt);
      const ix = Math.trunc(acc.mx), iy = Math.trunc(acc.my);
      if (ix || iy) { acc.mx -= ix; acc.my -= iy; remoteSend({ type: "move", dx: ix, dy: iy }); }
    } else if (fingers.size === 2) {
      // desplazamiento "natural": el contenido sigue al dedo (cada dedo aporta la mitad)
      acc.sy += dy * 2.6 / 2;
      acc.sx += -dx * 2.6 / 2;
      if (Math.abs(acc.sy) >= 12 || Math.abs(acc.sx) >= 12) {
        const sy = Math.round(acc.sy), sx = Math.round(acc.sx);
        acc.sy -= sy; acc.sx -= sx;
        remoteSend({ type: "scroll", dy: sy, dx: sx });
      }
    }
  });

  function padEnd(e) {
    if (!fingers.has(e.pointerId)) return;
    fingers.delete(e.pointerId);
    const dot = pad.querySelector('[data-touch="' + e.pointerId + '"]');
    if (dot) dot.remove();
    if (fingers.size) return;
    clearTimeout(holdTimer);
    pad.classList.remove("active");
    const dur = performance.now() - gesture.start;
    if (gesture.dragging) {
      pad.classList.remove("dragging");
      remoteSend({ type: "up", button: "left" });
    } else if (!gesture.moved && dur < 350 && e.type === "pointerup") {
      remoteSend({ type: "click", button: gesture.max >= 2 ? "right" : "left" });
      vibrate(8);
    }
    acc.mx = acc.my = acc.sx = acc.sy = 0;
  }
  pad.addEventListener("pointerup", padEnd);
  pad.addEventListener("pointercancel", padEnd);

  document.querySelectorAll(".pad-btn").forEach((b) => {
    const button = b.dataset.mouse;
    b.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      b.classList.add("held");
      vibrate(8);
      remoteSend({ type: "down", button: button });
    });
    const release = () => {
      if (!b.classList.contains("held")) return;
      b.classList.remove("held");
      remoteSend({ type: "up", button: button });
    };
    b.addEventListener("pointerup", release);
    b.addEventListener("pointercancel", release);
    b.addEventListener("pointerleave", release);
  });

  // --- presentacion
  let slideStart = null;
  $("slidesView").addEventListener("click", (e) => {
    const b = e.target.closest("[data-key]");
    if (!b) return;
    vibrate(b.classList.contains("slide-big") ? 15 : 8);
    remoteSend({ type: "key", key: b.dataset.key });
    if ((b.dataset.key === "f5" || b.dataset.key === "shift+f5") && !slideStart) slideStart = Date.now();
  });
  $("slideReset").addEventListener("click", () => { slideStart = null; setText($("slideTimer"), "00:00"); });
  setInterval(() => {
    if (slideStart) setText($("slideTimer"), fmtDur((Date.now() - slideStart) / 1000).padStart(5, "0"));
  }, 1000);

  // --- teclado
  $("kbForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const input = $("kbText");
    const text = input.value;
    if (!text) { remoteSend({ type: "key", key: "enter" }); return; }
    remoteSend({ type: "text", text: text });
    input.value = "";
    vibrate(10);
  });
  $("keys").addEventListener("click", (e) => {
    const b = e.target.closest("[data-key]");
    if (!b) return;
    vibrate(8);
    remoteSend({ type: "key", key: b.dataset.key });
  });

  // --- portapapeles
  $("clipFromPc").addEventListener("click", async () => {
    vibrate(10);
    try {
      const r = await api("/api/clipboard");
      const text = r.text || "";
      if (!text) { toast("El portapapeles del PC no tiene texto"); return; }
      try {
        await navigator.clipboard.writeText(text);
        toast("Copiado en el movil (" + text.length + " caracteres)");
      } catch (err) {
        const input = $("kbText");
        input.value = text;
        input.focus();
        input.select();
        toast("Texto del PC en el cuadro de texto");
      }
    } catch (err) { toast(err.message, true); }
  });
  $("clipToPc").addEventListener("click", async () => {
    vibrate(10);
    let text = $("kbText").value;
    if (!text) {
      try { text = await navigator.clipboard.readText(); } catch (err) { text = ""; }
    }
    if (!text) { toast("Escribe algo en el cuadro o copia un texto en el movil"); return; }
    try {
      const r = await api("/api/clipboard", { body: { text: text } });
      toast(r.message || "Enviado al PC");
    } catch (err) { toast(err.message, true); }
  });

  // --- pantalla del PC
  async function refreshScreen() {
    if (screenBusy) return;
    screenBusy = true;
    try {
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 8000);
      const res = await fetch("/api/screen", { headers: { "X-PC-Token": TOKEN }, cache: "no-store", signal: ctrl.signal });
      clearTimeout(timer);
      if (!res.ok) {
        const d = await res.json().catch(() => ({}));
        throw new Error(d.error || "error " + res.status);
      }
      lastCursor = res.headers.get("X-Screen-Cursor");
      const url = URL.createObjectURL(await res.blob());
      const img = $("screenImg");
      await new Promise((resolve) => {
        img.onload = img.onerror = resolve;
        img.src = url;
      });
      if (screenUrl) URL.revokeObjectURL(screenUrl);
      screenUrl = url;
      placeCursor();
    } catch (e) {
      toast(e.name === "AbortError" ? "La captura tardo demasiado" : e.message, true);
      setLive(false);
    } finally {
      screenBusy = false;
    }
  }

  function placeCursor() {
    const el = $("screenCursor");
    const img = $("screenImg");
    if (!lastCursor || !img.naturalWidth) { el.style.display = "none"; return; }
    const parts = lastCursor.split(",").map(Number);
    const box = $("screenBox").getBoundingClientRect();
    const r = img.getBoundingClientRect();
    el.style.left = (r.left - box.left + parts[0] * r.width) + "px";
    el.style.top = (r.top - box.top + parts[1] * r.height) + "px";
    el.style.display = "block";
  }

  function setLive(on) {
    live = on;
    $("liveBtn").classList.toggle("on", on);
    updateLive();
  }

  function updateLive() {
    const active = live && remoteMode === "screen" && current === PAGE_REMOTE && document.visibilityState === "visible";
    if (active && !liveTimer) {
      liveTimer = setInterval(refreshScreen, 1300);
      refreshScreen();
    } else if (!active && liveTimer) {
      clearInterval(liveTimer);
      liveTimer = null;
    }
  }

  $("liveBtn").addEventListener("click", () => { vibrate(8); setLive(!live); if (!live) refreshScreen(); });

  let screenHold = null;
  let screenHeld = false;
  $("screenImg").addEventListener("pointerdown", (e) => {
    screenHeld = false;
    clearTimeout(screenHold);
    const x = e.clientX, y = e.clientY;
    screenHold = setTimeout(() => { screenHeld = true; screenTap(x, y, "right"); }, 550);
  });
  $("screenImg").addEventListener("pointerup", (e) => {
    clearTimeout(screenHold);
    if (!screenHeld) screenTap(e.clientX, e.clientY, "left");
  });
  $("screenImg").addEventListener("pointercancel", () => clearTimeout(screenHold));
  $("screenImg").addEventListener("contextmenu", (e) => e.preventDefault());

  function screenTap(cx, cy, button) {
    const img = $("screenImg");
    const r = img.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const x = (cx - r.left) / r.width, y = (cy - r.top) / r.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    vibrate(button === "right" ? 30 : 10);
    const box = $("screenBox").getBoundingClientRect();
    const ring = document.createElement("i");
    ring.className = "screen-ripple";
    ring.style.left = (cx - box.left) + "px";
    ring.style.top = (cy - box.top) + "px";
    $("screenBox").appendChild(ring);
    setTimeout(() => ring.remove(), 600);
    remoteSend({ type: "tap", x: x, y: y, button: button }).then(() => setTimeout(refreshScreen, 350));
  }

  window.addEventListener("resize", placeCursor);

  // ---------------------------------------------------------------- BANDEJA
  const PAGE_INBOX = 6;
  let filesSig = "";
  let notesSig = "";
  let inboxLoaded = 0;

  function fmtWhen(epochSec) {
    const d = new Date(epochSec * 1000);
    const today = new Date().toDateString() === d.toDateString();
    return today ? d.toLocaleTimeString("es", { hour: "2-digit", minute: "2-digit" })
      : d.toLocaleDateString("es", { day: "numeric", month: "short" });
  }

  async function loadInbox() {
    inboxLoaded = Date.now();
    const f = (state && state.features) || {};
    $("filesOff").hidden = f.files !== false;
    try {
      if (f.files !== false) {
        const r = await api("/api/files");
        setText($("inboxFolder"), r.folder.replace(/^.*\\(Downloads|Descargas)\\/i, "$1\\"));
        const sig = JSON.stringify(r.files);
        if (sig !== filesSig) {
          filesSig = sig;
          $("files").innerHTML = r.files.length ? r.files.map((x) =>
            '<div class="file-row" data-file="' + esc(x.name) + '"><span class="f-text"><b>' + esc(x.name) + "</b><small>" +
            fmtBytes(x.size, 1) + " · " + fmtWhen(x.mtime) + '</small></span>' +
            '<button class="icon-btn" data-fact="get" aria-label="Guardar en el movil">' + icon("download") + "</button>" +
            '<button class="icon-btn" data-fact="reveal" aria-label="Mostrar en el PC">' + icon("eye") + "</button>" +
            '<button class="icon-btn danger" data-fact="delete" aria-label="Borrar">' + icon("trash") + "</button></div>").join("")
            : '<div class="empty">Vacia. Envia fotos o archivos desde aqui, o deja archivos en la carpeta del PC para pasarlos al movil.</div>';
        }
      }
      const n = await api("/api/notes");
      const nsig = JSON.stringify(n.notes);
      if (nsig !== notesSig) {
        notesSig = nsig;
        $("notes").innerHTML = n.notes.length ? n.notes.map((x, i) =>
          '<div class="note" data-note="' + i + '"><small><span>' + esc(x.time) + "</span><span>" +
          '<button class="icon-btn" data-nact="pc" aria-label="Copiar en el PC">' + icon("copy") + "</button></span></small><p>" +
          esc(x.text) + "</p></div>").join("") : '<div class="empty">Sin notas todavia.</div>';
        $("notes").dataset.items = JSON.stringify(n.notes.map((x) => x.text));
      }
    } catch (e) { /* se reintenta al volver a la pagina */ }
  }

  function uploadFiles(list) {
    const files = Array.from(list || []);
    if (!files.length) return;
    const bar = $("uploadBar"), text = $("uploadText"), box = $("uploadProgress");
    box.hidden = false;
    let index = 0;
    const next = () => {
      if (index >= files.length) {
        setTimeout(() => { box.hidden = true; }, 1500);
        loadInbox();
        return;
      }
      const file = files[index++];
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/files");
      xhr.setRequestHeader("X-PC-Token", TOKEN);
      xhr.setRequestHeader("X-File-Name", encodeURIComponent(file.name || "foto.jpg"));
      xhr.setRequestHeader("Content-Type", "application/octet-stream");
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) bar.style.width = (100 * e.loaded / e.total).toFixed(1) + "%";
        setText(text, (files.length > 1 ? index + "/" + files.length + " · " : "") + file.name + " · " + fmtBytes(e.loaded, 1));
      };
      xhr.onload = () => {
        let msg = "";
        try { msg = JSON.parse(xhr.responseText).error || ""; } catch (err) { /* sin cuerpo */ }
        if (xhr.status === 200) { vibrate(20); toast("✓ " + file.name + " esta en el PC"); } else toast(msg || "No se pudo enviar " + file.name, true);
        next();
      };
      xhr.onerror = () => { toast("Se corto el envio de " + file.name, true); next(); };
      bar.style.width = "0%";
      xhr.send(file);
    };
    next();
  }

  $("fileInput").addEventListener("change", (e) => { uploadFiles(e.target.files); e.target.value = ""; });
  $("photoInput").addEventListener("change", (e) => { uploadFiles(e.target.files); e.target.value = ""; });

  $("files").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-fact]");
    if (!b) return;
    const name = b.closest("[data-file]").dataset.file;
    vibrate(10);
    try {
      if (b.dataset.fact === "get") {
        const res = await fetch("/api/files/" + encodeURIComponent(name), { headers: { "X-PC-Token": TOKEN } });
        if (!res.ok) throw new Error("No se pudo descargar");
        const url = URL.createObjectURL(await res.blob());
        const a = document.createElement("a");
        a.href = url;
        a.download = name;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 30000);
        toast("Guardando " + name + " en el movil");
      } else if (b.dataset.fact === "delete") {
        if (!confirm("¿Borrar " + name + " del PC?")) return;
        const r = await api("/api/files/delete", { body: { name: name } });
        toast(r.message);
        loadInbox();
      } else {
        const r = await api("/api/files/reveal", { body: { name: name } });
        toast(r.message);
      }
    } catch (err) { toast(err.message, true); }
  });

  $("noteForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = $("noteText").value.trim();
    if (!text) return;
    try {
      await api("/api/notes", { body: { text: text } });
      $("noteText").value = "";
      vibrate(15);
      toast("✓ Nota guardada en el PC");
      loadInbox();
    } catch (err) { toast(err.message, true); }
  });

  $("notes").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-nact]");
    if (!b) return;
    const items = JSON.parse($("notes").dataset.items || "[]");
    const text = items[+b.closest("[data-note]").dataset.note];
    try {
      const r = await api("/api/clipboard", { body: { text: text } });
      toast(r.message || "Copiado en el PC");
    } catch (err) { toast(err.message, true); }
  });

  setInterval(() => { if (current === PAGE_INBOX && document.visibilityState === "visible") loadInbox(); }, 15000);

  // ---------------------------------------------------------------- reloj ambiente
  let lastTouch = Date.now();
  let ambientOn = false;

  function updateAmbient() {
    const s = state;
    const cfg = (s && s.panel) || {};
    const pc = (s && s.pc) || {};
    const want = !!(s && cfg.ambient !== false && (pc.locked || pc.idle >= (cfg.ambient_minutes || 5) * 60) &&
      Date.now() - lastTouch > 60000 && !(s.approvals || []).length && $("offline").hidden);
    if (want !== ambientOn) {
      ambientOn = want;
      $("ambient").hidden = !want;
      if (want) moveAmbient();
    }
    if (!want) return;
    const now = new Date();
    setText($("ambTime"), String(now.getHours()).padStart(2, "0") + ":" + String(now.getMinutes()).padStart(2, "0"));
    setText($("ambDate"), now.toLocaleDateString("es", { weekday: "long", day: "numeric", month: "long" }));
    const info = [];
    if (s.weather && s.weather.temp != null) info.push("<span>" + icon(wx(s.weather.code, s.weather.is_day)[0]) + Math.round(s.weather.temp) + "°</span>");
    if (s.media && s.media.status === "playing") info.push("<span>" + icon("music") + esc(s.media.title) + "</span>");
    const c = s.claude || {};
    if (c.active) info.push('<span class="hot">' + icon("sparkle") + c.active + " trabajando</span>");
    if (c.attention) info.push('<span class="hot">' + icon("bell") + c.attention + " te esperan</span>");
    if (pc.locked) info.push("<span>" + icon("lock") + "PC bloqueado</span>");
    const html = info.join("");
    if ($("ambInfo").innerHTML !== html) $("ambInfo").innerHTML = html;
  }

  function moveAmbient() {
    const box = $("ambBox");
    box.style.left = (4 + Math.random() * 30) + "%";
    box.style.top = (6 + Math.random() * 34) + "%";
  }

  document.addEventListener("pointerdown", () => {
    lastTouch = Date.now();
    if (ambientOn) { ambientOn = false; $("ambient").hidden = true; }
  }, { capture: true });
  setInterval(updateAmbient, 2000);
  setInterval(() => { if (ambientOn) moveAmbient(); }, 60000);

  // ---------------------------------------------------------------- buscar movil
  let ringTimer = null;

  function startRing() {
    const el = $("ringAlert");
    el.hidden = false;
    const stopAt = Date.now() + 60000;
    clearInterval(ringTimer);
    const beat = () => {
      if (Date.now() > stopAt) return stopRing();
      vibrate([400, 200, 400]);
      tone([1318, 1046, 1318, 1046], 0.15, 0.14, 0.6);
    };
    beat();
    ringTimer = setInterval(beat, 1300);
  }

  function stopRing() {
    clearInterval(ringTimer);
    ringTimer = null;
    $("ringAlert").hidden = true;
  }
  $("ringAlert").addEventListener("pointerdown", stopRing);

  // ---------------------------------------------------------------- ENFOQUE
  const focus = Object.assign({ kind: "focus", total: 25 * 60, remaining: 25 * 60, endAt: null, running: false, done: false },
    store.get("focus", {}));

  function saveFocus() { store.set("focus", { kind: focus.kind, total: focus.total, remaining: focus.remaining, endAt: focus.endAt, running: focus.running }); }

  function focusRemaining() {
    return focus.running ? Math.max(0, (focus.endAt - Date.now()) / 1000) : focus.remaining;
  }

  function focusTick() {
    const rem = focusRemaining();
    if (focus.running && rem <= 0) finishFocus();
    const page = document.querySelector(".page-focus");
    page.classList.toggle("break", focus.kind === "break");
    page.classList.toggle("done", focus.done);
    setText($("focusTime"), fmtDur(Math.ceil(rem)));
    setText($("focusMode"), focus.done ? "Tiempo" : focus.kind === "break" ? "Descanso" : "Enfoque");
    $("focusArc").style.strokeDashoffset = (FOCUS_RING * (1 - rem / focus.total)).toFixed(1);
    setIcon($("focusStart"), focus.running ? "pause" : "play");
    const count = store.get("focusCount", { day: "", n: 0 });
    const today = new Date().toDateString();
    setText($("focusCount"), count.day === today && count.n ? count.n + " bloque" + (count.n === 1 ? "" : "s") + " hoy" : "");
    document.querySelectorAll("#focusPresets .chip-btn").forEach((b) => {
      b.classList.toggle("active", +b.dataset.min * 60 === focus.total && b.dataset.kind === focus.kind);
    });
  }

  function finishFocus() {
    focus.running = false;
    focus.remaining = 0;
    focus.done = true;
    if (focus.kind === "focus") {
      const today = new Date().toDateString();
      const count = store.get("focusCount", { day: today, n: 0 });
      store.set("focusCount", { day: today, n: (count.day === today ? count.n : 0) + 1 });
    }
    saveFocus();
    vibrate([300, 150, 300, 150, 600]);
    beep();
    toast(focus.kind === "break" ? "Fin del descanso" : "Bloque de enfoque terminado");
  }

  function beep() {
    try {
      if (!audioCtx) return;
      [0, 0.35, 0.7].forEach((t) => {
        const o = audioCtx.createOscillator(), g = audioCtx.createGain();
        o.type = "sine";
        o.frequency.value = 880;
        g.gain.setValueAtTime(0.0001, audioCtx.currentTime + t);
        g.gain.exponentialRampToValueAtTime(0.3, audioCtx.currentTime + t + 0.02);
        g.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + t + 0.3);
        o.connect(g).connect(audioCtx.destination);
        o.start(audioCtx.currentTime + t);
        o.stop(audioCtx.currentTime + t + 0.32);
      });
    } catch (e) { /* sin audio */ }
  }

  function focusSet(minutes, kind) {
    focus.kind = kind;
    focus.total = minutes * 60;
    focus.remaining = focus.total;
    focus.running = false;
    focus.endAt = null;
    focus.done = false;
    saveFocus();
    focusTick();
  }

  function focusToggle() {
    ensureAudio();
    if (focus.done) { focus.done = false; focus.remaining = focus.total; }
    if (focus.running) {
      focus.remaining = focusRemaining();
      focus.running = false;
    } else {
      focus.endAt = Date.now() + focus.remaining * 1000;
      focus.running = true;
    }
    saveFocus();
    focusTick();
  }

  function focusAdjust(delta) {
    const total = Math.max(60, Math.min(180 * 60, focus.total + delta * 60));
    const diff = total - focus.total;
    focus.total = total;
    if (focus.running) focus.endAt = Math.max(Date.now() + 1000, focus.endAt + diff * 1000);
    else focus.remaining = Math.max(0, Math.min(total, focus.remaining + diff));
    focus.done = false;
    saveFocus();
    focusTick();
  }

  // ---------------------------------------------------------------- ajustes del panel
  let panelCfg = {};
  let undimUntil = 0;

  function undimFor(ms) {
    undimUntil = Math.max(undimUntil, Date.now() + ms);
    updateDim();
  }

  function minutesOf(hhmm) {
    const m = /^(\d\d):(\d\d)$/.exec(hhmm || "");
    return m ? +m[1] * 60 + +m[2] : null;
  }

  function applyPanelSettings(cfg) { panelCfg = cfg; updateDim(); }

  function updateDim() {
    const dim = $("dim");
    const start = minutesOf(panelCfg.dim_start), end = minutesOf(panelCfg.dim_end);
    let on = false;
    if (panelCfg.night_dim && start != null && end != null && start !== end && Date.now() > undimUntil) {
      const now = new Date();
      const t = now.getHours() * 60 + now.getMinutes();
      on = start < end ? t >= start && t < end : t >= start || t < end;
    }
    dim.style.opacity = on ? String(Math.min(0.9, (panelCfg.dim_level || 60) / 100)) : "0";
  }

  function pixelShift() {
    const app = $("app");
    if (panelCfg.pixel_shift === false) { app.style.transform = ""; return; }
    const dx = Math.round(Math.random() * 6 - 3), dy = Math.round(Math.random() * 6 - 3);
    app.style.transform = "translate(" + dx + "px," + dy + "px)";
  }

  // ---------------------------------------------------------------- navegacion
  const pagesEl = $("pages");
  const navBtns = Array.from(document.querySelectorAll(".nav-btn"));

  function goTo(i, smooth) {
    i = Math.max(0, Math.min(navBtns.length - 1, i));
    pagesEl.scrollTo({ left: i * pagesEl.clientWidth, behavior: smooth === false ? "auto" : "smooth" });
    setPage(i);
  }

  function setPage(i) {
    if (i === current && navBtns[i].classList.contains("active")) return;
    current = i;
    navBtns.forEach((b, j) => b.classList.toggle("active", j === i));
    store.set("page", i);
    if (i === PAGE_SYSTEM) drawNet();
    if (i === PAGE_INBOX && Date.now() - inboxLoaded > 3000) loadInbox();
    updateLive();
  }

  pagesEl.addEventListener("scroll", () => {
    const i = Math.round(pagesEl.scrollLeft / Math.max(1, pagesEl.clientWidth));
    if (i !== current) setPage(i);
  }, { passive: true });

  window.addEventListener("resize", () => {
    goTo(current, false);
    gaugeSig = "";
    if (state) render(state);
  });

  // ---------------------------------------------------------------- acciones
  async function runAction(body, el, announce) {
    vibrate(12);
    try {
      const r = await api("/api/action", { body: body });
      flash(el, true);
      if (announce) toast("✓ " + (r.message || "Hecho"));
    } catch (e) {
      flash(el, false);
      toast(e.message, true);
    }
  }

  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-builtin],[data-sc],[data-goto],[data-page]");
    if (!el) return;
    if (el.dataset.builtin) { e.preventDefault(); runAction({ builtin: el.dataset.builtin }, el, false); return; }
    if (el.dataset.sc) { runAction({ id: el.dataset.sc }, el, true); return; }
    if (el.dataset.goto) { goTo(+el.dataset.goto); return; }
    if (el.dataset.page) { vibrate(8); goTo(+el.dataset.page); }
  });

  // Acciones peligrosas (suspender, reiniciar, apagar): mantener pulsado 1,2 s
  let scHoldTimer = null;
  $("shortcuts").addEventListener("pointerdown", (e) => {
    const b = e.target.closest("[data-hold]");
    if (!b) return;
    b.classList.add("holding");
    vibrate(10);
    scHoldTimer = setTimeout(() => {
      b.classList.remove("holding");
      vibrate([40, 60, 40]);
      runAction({ id: b.dataset.hold, confirmed: true }, b, true);
    }, 1200);
  });
  const cancelHold = (e) => {
    const b = e.target.closest && e.target.closest("[data-hold]");
    if (scHoldTimer) { clearTimeout(scHoldTimer); scHoldTimer = null; }
    if (b && b.classList.contains("holding")) { b.classList.remove("holding"); toast("Manten pulsado para confirmar"); }
  };
  $("shortcuts").addEventListener("pointerup", cancelHold);
  $("shortcuts").addEventListener("pointerleave", cancelHold, true);
  $("shortcuts").addEventListener("pointercancel", cancelHold);

  // Procesos: tocar uno para que avise cuando termine
  $("procs").addEventListener("click", async (e) => {
    const row = e.target.closest("[data-proc]");
    if (!row) return;
    const name = row.dataset.proc;
    const watched = row.classList.contains("watched");
    vibrate(10);
    try {
      const r = await api(watched ? "/api/unwatch" : "/api/watch", { body: { name: name } });
      toast(watched ? "Ya no se vigila " + name : r.message);
    } catch (err) { toast(err.message, true); }
  });

  const vol = $("vol");
  function sendVolume() {
    volSentAt = Date.now();
    api("/api/audio", { body: { volume: +vol.value } }).catch((err) => toast(err.message, true));
  }
  vol.addEventListener("input", () => {
    volDragging = true;
    updateVolUi(+vol.value);
    clearTimeout(volTimer);
    volTimer = setTimeout(sendVolume, 70);
  });
  vol.addEventListener("change", () => { clearTimeout(volTimer); sendVolume(); setTimeout(() => { volDragging = false; }, 800); });
  vol.addEventListener("pointerup", () => setTimeout(() => { volDragging = false; }, 1200));

  $("muteBtn").addEventListener("click", async () => {
    const a = (state && state.audio) || {};
    vibrate(10);
    try {
      const r = await api("/api/audio", { body: { muted: !a.muted } });
      if (state) state.audio = r.audio;
      renderControl(state);
    } catch (err) { toast(err.message, true); }
  });
  $("micBtn").addEventListener("click", async () => {
    const a = (state && state.audio) || {};
    vibrate(10);
    try {
      const r = await api("/api/audio", { body: { mic_muted: !a.mic_muted } });
      if (state) state.audio = r.audio;
      renderControl(state);
      toast(r.audio.mic_muted ? "Microfono silenciado" : "Microfono activo");
    } catch (err) { toast(err.message, true); }
  });

  document.querySelectorAll("#focusPresets .chip-btn").forEach((b) => {
    b.addEventListener("click", () => { vibrate(8); focusSet(+b.dataset.min, b.dataset.kind); });
  });
  $("focusStart").addEventListener("click", () => { vibrate(12); focusToggle(); });
  $("focusReset").addEventListener("click", () => { vibrate(8); focusSet(focus.total / 60, focus.kind); });
  $("focusMinus").addEventListener("click", () => { vibrate(6); focusAdjust(-1); });
  $("focusPlus").addEventListener("click", () => { vibrate(6); focusAdjust(1); });

  // ---------------------------------------------------------------- pantalla completa, instalacion, pantalla encendida
  const standalone = window.matchMedia("(display-mode: fullscreen), (display-mode: standalone)").matches;
  let installPrompt = null;
  let wakeLock = null;

  function isFullscreen() { return standalone || !!document.fullscreenElement; }

  function updateChips() {
    const full = isFullscreen();
    $("setupMini").hidden = (full && !installPrompt) || standalone;
    $("installChip").hidden = !installPrompt || standalone;
    $("fsChip").hidden = full || !!installPrompt || !document.documentElement.requestFullscreen;
    setText($("setupText"), installPrompt ? "Instala la app: siempre sin barras" : "Toca la pantalla");
  }

  function enterFullscreen() {
    const el = document.documentElement;
    if (isFullscreen() || !el.requestFullscreen) return;
    el.requestFullscreen({ navigationUI: "hide" }).catch(() => { /* el navegador lo rechazo */ });
  }

  document.addEventListener("pointerdown", (e) => {
    // El aviso de instalacion necesita el gesto del usuario: no gastarlo en la pantalla completa
    if (!e.target.closest("#installChip")) enterFullscreen();
    ensureAudio();  // Chrome solo deja sonar audio despues de un gesto del usuario
    if (Date.now() > undimUntil && $("dim").style.opacity !== "0") undimFor(30000);
  }, { capture: true });
  document.addEventListener("fullscreenchange", updateChips);
  $("fsChip").addEventListener("click", enterFullscreen);

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    installPrompt = e;
    updateChips();
  });
  window.addEventListener("appinstalled", () => { installPrompt = null; updateChips(); toast("App instalada"); });
  $("installChip").addEventListener("click", async () => {
    if (!installPrompt) return;
    installPrompt.prompt();
    try { await installPrompt.userChoice; } catch (e) { /* cancelado */ }
    installPrompt = null;
    updateChips();
  });

  async function keepAwake() {
    try {
      if ("wakeLock" in navigator && document.visibilityState === "visible" && !wakeLock) {
        wakeLock = await navigator.wakeLock.request("screen");
        wakeLock.addEventListener("release", () => { wakeLock = null; });
      }
    } catch (e) { wakeLock = null; }
  }
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") keepAwake();
    updateLive();
  });

  if ("serviceWorker" in navigator) {
    navigator.serviceWorker.register("/sw.js").catch(() => { /* sin service worker */ });
  }

  // ---------------------------------------------------------------- arranque
  function pageFromUrl() {
    const m = /[?#&]p=(\d)/.exec(location.search + location.hash);
    return m ? +m[1] : null;
  }
  window.addEventListener("hashchange", () => { const p = pageFromUrl(); if (p != null) goTo(p); });

  hydrateIcons(document);
  const fromUrl = pageFromUrl();
  const initial = Math.max(0, Math.min(navBtns.length - 1, fromUrl != null ? fromUrl : store.get("page", 0)));
  current = -1;
  requestAnimationFrame(() => goTo(initial, false));
  tick();
  focusTick();
  updateChips();
  keepAwake();
  setInterval(tick, 1000);
  setInterval(mediaTick, 500);
  setInterval(focusTick, 250);
  setInterval(updateDim, 30000);
  setInterval(pixelShift, 120000);
  poll();
})();
