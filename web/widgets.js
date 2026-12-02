/* PhoneController - motor de paginas de widgets.
   app.js crea el motor con sus utilidades: window.PCDash(h). */
(function () {
  "use strict";

  window.PCDash = function (h) {
    const icon = h.icon, esc = h.esc, setText = h.setText;
    const RING = 264;
    let tiles = [];
    let layoutSig = "";
    let lastState = null;

    function sizeOf(size) {
      const m = /^(\d)x(\d)$/.exec(size || "1x1");
      return m ? [+m[1], +m[2]] : [1, 1];
    }

    // compara con lo ultimo que se puso: la traduccion al ingles cambia el DOM
    function html(el, markup) { if (el && el._pcHtml !== markup) { el._pcHtml = markup; el.innerHTML = markup; } }

    function fmtTok(n) {
      n = n || 0;
      if (n < 1000) return String(n);
      if (n < 1e6) return (n / 1e3).toFixed(n < 1e4 ? 1 : 0) + " k";
      if (n < 1e9) return (n / 1e6).toFixed(n < 1e7 ? 1 : 0) + " M";
      return (n / 1e9).toFixed(1) + " B";
    }
    function fmtDur(sec) {
      sec = Math.max(0, Math.round(sec));
      if (sec < 3600) return Math.max(1, Math.floor(sec / 60)) + " min";
      if (sec < 86400) { const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60); return hh + " h" + (mm ? " " + mm + " min" : ""); }
      const d = Math.floor(sec / 86400), hh = Math.floor((sec % 86400) / 3600);
      return d + " d" + (hh ? " " + hh + " h" : "");
    }
    function fmtDay(ts) {
      try { return new Date(ts * 1000).toLocaleDateString(h.lang === "en" ? "en" : "es", { day: "numeric", month: "short" }); } catch (e) { return ""; }
    }

    // ------------------------------------------------------------ piezas reutilizables
    function gaugeMarkup(name, color) {
      return '<div class="ring"><div class="ring-in"><svg viewBox="0 0 100 100"><circle class="bg" cx="50" cy="50" r="42"/>' +
        '<circle class="fg" cx="50" cy="50" r="42"/></svg><div class="ring-val"><b>--</b><small>%</small></div></div></div>' +
        '<div class="g-name">' + name + '</div><div class="g-sub">&nbsp;</div>' +
        '<svg class="spark" viewBox="0 0 120 30" preserveAspectRatio="none"><path class="a"/><path class="l"/></svg>';
    }

    function setGauge(t, pct, sub, hist) {
      const p = Math.max(0, Math.min(100, pct || 0));
      t.q(".fg").style.strokeDashoffset = (RING * (1 - p / 100)).toFixed(1);
      setText(t.q(".ring-val b"), pct == null ? "--" : String(Math.round(p)));
      setText(t.q(".g-sub"), sub || " ");
      if (hist) {
        const ap = h.sparkPath(hist);
        t.q(".spark .a").setAttribute("d", ap[0]);
        t.q(".spark .l").setAttribute("d", ap[1]);
      }
    }

    function gauge(name, color, read) {
      return {
        cls: "gauge", init(t) { t.el.style.setProperty("--c", "var(--" + color + ")"); t.el.innerHTML = gaugeMarkup(name, color); },
        render(t, s) { const r = read(s.system || {}, s.history || {}); setGauge(t, r[0], r[1], r[2]); }
      };
    }

    function slider(t, sel, onSend) {
      const input = t.q(sel);
      let timer = null;
      t.dragging = false;
      input.addEventListener("input", () => {
        t.dragging = true;
        input.style.setProperty("--p", input.value + "%");
        clearTimeout(timer);
        timer = setTimeout(() => onSend(+input.value), 250);
      });
      input.addEventListener("change", () => { setTimeout(() => { t.dragging = false; }, 1500); });
      return input;
    }

    function drawChart(canvas, series, colors) {
      const dpr = window.devicePixelRatio || 1;
      const w = canvas.clientWidth, hh = canvas.clientHeight;
      if (!w || !hh) return;
      if (canvas.width !== Math.round(w * dpr)) { canvas.width = Math.round(w * dpr); canvas.height = Math.round(hh * dpr); }
      const ctx = canvas.getContext("2d");
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, w, hh);
      const max = Math.max(50 * 1024, ...series.flat()) * 1.15;
      series.forEach((values, n) => {
        if (values.length < 2) return;
        const step = w / 119, x0 = w - (values.length - 1) * step;
        ctx.beginPath();
        values.forEach((v, i) => { const x = x0 + i * step, y = hh - (v / max) * (hh - 4) - 2; if (i) ctx.lineTo(x, y); else ctx.moveTo(x, y); });
        ctx.strokeStyle = colors[n]; ctx.lineWidth = 1.6; ctx.stroke();
        ctx.lineTo(w, hh); ctx.lineTo(x0, hh); ctx.closePath();
        ctx.fillStyle = colors[n] + "33"; ctx.fill();
      });
    }

    const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

    // ------------------------------------------------------------ volumen por app
    function mixerSend(t, body) {
      h.api("/api/mixer", { body: body }).then((d) => mixerPaint(t, d.apps)).catch((e) => h.toast(e.message, true));
    }

    function mixerPaint(t, apps, err) {
      const box = t.q(".mx-rows");
      if (!apps || !apps.length) {
        t.apps = apps || null;
        t.rows.clear();
        html(box, '<div class="empty">' + esc(apps ? h.tr("Ninguna app esta sonando") : err || h.tr("Sin datos")) + "</div>");
        return;
      }
      t.apps = apps;
      const empty = box.querySelector(".empty");
      if (empty) empty.remove();
      const keys = new Set(apps.map((a) => a.key));
      t.rows.forEach((row, key) => { if (!keys.has(key)) { row.remove(); t.rows.delete(key); } });
      apps.forEach((a, i) => {
        let row = t.rows.get(a.key);
        if (!row) {
          row = document.createElement("div");
          row.className = "mx-row";
          row.dataset.key = a.key;
          row.innerHTML = '<button class="mx-mute" type="button"></button><div class="mx-main"><span class="mx-name"></span>' +
            '<div class="mx-ctl"><input type="range" min="0" max="100" step="1" class="mx-range"><b class="mx-val"></b></div></div>';
          t.rows.set(a.key, row);
        }
        if (box.children[i] !== row) box.insertBefore(row, box.children[i] || null);
        setText(row.querySelector(".mx-name"), a.name);
        const r = row.querySelector(".mx-range");
        if (t.drag !== a.key && Date.now() - (t.sent[a.key] || 0) > 1500) {
          r.value = a.volume;
          r.style.setProperty("--p", a.volume + "%");
          setText(row.querySelector(".mx-val"), String(a.volume));
        }
        row.classList.toggle("muted", !!a.muted);
        const b = row.querySelector(".mx-mute");
        if (b.dataset.m !== String(!!a.muted)) {
          b.dataset.m = String(!!a.muted);
          b.innerHTML = icon(a.muted ? "volume-x" : "volume");
          b.setAttribute("aria-label", a.muted ? h.tr("Quitar silencio") : h.tr("Silenciar"));
        }
      });
    }

    // ------------------------------------------------------------ agenda
    function calDate(v) {
      const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(v || "");
      return m ? new Date(+m[1], +m[2] - 1, +m[3]) : new Date(v);   // dia completo = medianoche LOCAL
    }

    function calDay(d, now) {
      const a = new Date(now.getFullYear(), now.getMonth(), now.getDate());
      const diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - a) / 86400000);
      if (diff <= 0) return h.tr("Hoy");
      if (diff === 1) return h.tr("Mañana");
      return d.toLocaleDateString(h.lang, { weekday: "long", day: "numeric" });
    }

    function calTime(o, now) {
      if (o.s <= now) return h.tr("Ahora");
      if (o.e.all_day) return h.tr("Todo el dia");
      return o.s.toLocaleTimeString(h.lang, { hour: "2-digit", minute: "2-digit" });
    }

    function calPaint(t, now, s) {
      const c = s && s.calendar;
      const sig = Math.floor(now.getTime() / 60000) + "|" + JSON.stringify(c || null);
      if (sig === t.sig) return;
      t.sig = sig;
      const rows = t.q(".w-rows"), warn = t.q(".cal-warn");
      if (!c) {
        setText(warn, "");
        html(rows, '<div class="empty">' + h.tr("Conecta un calendario en la configuracion del PC") + "</div>");
        return;
      }
      setText(warn, c.error ? h.tr("sin conexion") : "");
      warn.title = c.error || "";
      const evs = (c.events || []).map((e) => ({ e: e, s: calDate(e.start), x: calDate(e.end) }))
        .filter((o) => !isNaN(o.s) && !isNaN(o.x) && o.x > now);
      if (!evs.length) {
        html(rows, '<div class="empty">' + esc(c.error && !c.updated ? c.error : h.tr("Nada en los proximos dias")) + "</div>");
        return;
      }
      let out = "", last = "";
      if (t.h === 1) {
        evs.slice(0, 2).forEach((o) => {
          const when = o.s <= now ? h.tr("Ahora") : calDay(o.s, now) + " · " + calTime(o, now);
          out += '<div class="w-row cal-ev' + (o.s <= now ? " now" : "") + '"><small class="cal-t">' + esc(when) + '</small><span translate="no">' + esc(o.e.title) + "</span></div>";
        });
      } else {
        evs.slice(0, t.h * 4).forEach((o) => {
          const day = calDay(o.s < now ? now : o.s, now);
          if (day !== last) { out += '<div class="cal-day">' + esc(day) + "</div>"; last = day; }
          out += '<div class="w-row cal-ev' + (o.s <= now ? " now" : "") + '"><small class="cal-t">' + esc(calTime(o, now)) + '</small><span translate="no">' +
            esc(o.e.title) + "</span>" + (t.w >= 3 && o.e.location ? '<small class="cal-loc" translate="no">' + esc(o.e.location) + "</small>" : "") + "</div>";
        });
      }
      html(rows, out);
    }

    // ------------------------------------------------------------ radio (suena en el movil)
    const radio = { audio: null, url: "", state: "stopped", tiles: new Set() };
    try { radio.url = localStorage.getItem("pc.radio") || ""; } catch (e) { /* sin almacenamiento */ }
    const RADIO_STATE = { stopped: "Radio", loading: "Conectando…", playing: "En directo", error: "No se puede reproducir" };

    function radioStations() { return ((lastState && lastState.radio) || {}).stations || []; }

    function radioCurrent() {
      const list = radioStations();
      return list.find((x) => x.url === radio.url) || list[0] || null;
    }

    function radioSet(state) {
      radio.state = state;
      radio.tiles.forEach((t) => { try { radioPaint(t); } catch (e) { /* un widget roto no tumba el panel */ } });
    }

    function radioPlayer() {
      if (radio.audio) return radio.audio;
      const a = new Audio();
      a.preload = "none";
      a.addEventListener("playing", () => { if (radio.state !== "stopped") radioSet("playing"); });
      a.addEventListener("waiting", () => { if (radio.state === "playing") radioSet("loading"); });
      a.addEventListener("error", () => { if (radio.state !== "stopped") radioSet("error"); });
      radio.audio = a;
      return a;
    }

    function radioRemember(url) {
      radio.url = url;
      try { localStorage.setItem("pc.radio", url); } catch (e) { /* sin almacenamiento */ }
    }

    function radioPlay(st) {
      if (!st) return;
      const a = radioPlayer();
      radioRemember(st.url);
      radioSet("loading");
      a.src = st.url;
      a.play().catch((e) => { if (e && e.name !== "AbortError" && radio.url === st.url && radio.state !== "stopped") radioSet("error"); });
      if ("mediaSession" in navigator && window.MediaMetadata) {
        try { navigator.mediaSession.metadata = new MediaMetadata({ title: st.name, artist: "Radio" }); } catch (e) { /* opcional */ }
      }
    }

    function radioStop() {
      radio.state = "stopped";
      if (radio.audio) { radio.audio.pause(); radio.audio.removeAttribute("src"); radio.audio.load(); }
      radioSet("stopped");
    }

    function radioStep(dir) {
      const list = radioStations();
      if (!list.length) return;
      const i = Math.max(0, list.findIndex((x) => x.url === (radioCurrent() || {}).url));
      const next = list[(i + dir + list.length) % list.length];
      if (radio.state === "stopped" || radio.state === "error") { radioRemember(next.url); radioSet("stopped"); } else radioPlay(next);
    }

    function radioPaint(t) {
      const list = radioStations(), cur = radioCurrent(), on = radio.state === "playing" || radio.state === "loading";
      setText(t.q(".wr-name"), cur ? cur.name : h.tr("Sin emisoras"));
      setText(t.q(".wr-state"), cur ? h.tr(RADIO_STATE[radio.state]) : h.tr("Añadelas en la configuracion del PC"));
      t.el.classList.toggle("playing", radio.state === "playing");
      t.el.classList.toggle("loading", radio.state === "loading");
      t.el.classList.toggle("failed", radio.state === "error");
      h.setIcon(t.q(".wr-play"), on ? "pause" : "play");
      t.q(".wr-play").disabled = !cur;
      t.q(".wr-prev").hidden = t.q(".wr-next").hidden = list.length < 2 || t.w < 3;
      const box = t.q(".wr-list");
      if (!box) return;
      const sig = JSON.stringify(list);
      if (box.dataset.sig !== sig) {
        box.dataset.sig = sig;
        box.innerHTML = list.map((x, i) => '<button type="button" class="wr-st" data-i="' + i + '"><span translate="no">' + esc(x.name) + "</span><i></i></button>").join("");
      }
      Array.prototype.forEach.call(box.children, (b, i) => {
        const mine = !!cur && !!list[i] && list[i].url === cur.url;
        b.classList.toggle("cur", mine);
        b.classList.toggle("live", mine && on);
      });
    }

    // ------------------------------------------------------------ catalogo de widgets
    const W = {
      clock: {
        cls: "w-clock",
        init(t) {
          t.el.innerHTML = '<div class="wc-time"></div><div class="wc-date"></div>' +
            (t.h >= 2 ? '<div class="pills"><span class="pill"><span class="dot conn-dot"></span><b class="wc-host">PC</b></span>' +
              '<span class="pill wc-up"></span><span class="pill wc-bat" hidden></span></div>' : "");
        },
        tick(t, now, s) {
          const secs = s && s.panel && s.panel.clock_seconds;
          html(t.q(".wc-time"), String(now.getHours()).padStart(2, "0") + '<span class="colon">:</span>' +
            String(now.getMinutes()).padStart(2, "0") + (secs ? '<span class="sec">' + String(now.getSeconds()).padStart(2, "0") + "</span>" : ""));
          setText(t.q(".wc-date"), now.toLocaleDateString(h.lang, { weekday: "long", day: "numeric", month: "long" }));
        },
        render(t, s) {
          if (t.h < 2) return;
          const sys = s.system || {};
          setText(t.q(".wc-host"), s.host || "PC");
          html(t.q(".wc-up"), icon("clock") + h.tr("encendido") + " <b>" + h.fmtUptime(sys.uptime || 0) + "</b>");
          const bat = sys.battery, b = t.q(".wc-bat");
          b.hidden = !bat;
          if (bat) html(b, icon(bat.ac ? "bolt" : "battery") + "<b>" + bat.pct + "%</b>");
        }
      },
      date: {
        cls: "w-date",
        init(t) { t.el.innerHTML = '<small class="wd-day"></small><b class="wd-num"></b><small class="wd-month"></small>'; },
        tick(t, now) {
          setText(t.q(".wd-day"), now.toLocaleDateString(h.lang, { weekday: "long" }));
          setText(t.q(".wd-num"), String(now.getDate()));
          setText(t.q(".wd-month"), now.toLocaleDateString(h.lang, { month: "long", year: "numeric" }));
        }
      },
      worldclock: {
        cls: "w-list",
        init(t) {
          t.zones = (t.params.zones || "Europe/Madrid, America/New_York, Asia/Tokyo").split(",").map((z) => z.trim()).filter(Boolean).slice(0, 6);
          t.el.innerHTML = '<div class="w-head">' + icon("globe") + h.tr("Relojes del mundo") + '</div><div class="w-rows"></div>';
        },
        tick(t, now) {
          const rows = t.zones.map((z) => {
            try {
              const time = now.toLocaleTimeString(h.lang, { hour: "2-digit", minute: "2-digit", timeZone: z });
              return '<div class="w-row"><span>' + esc(z.split("/").pop().replace(/_/g, " ")) + "</span><b>" + time + "</b></div>";
            } catch (e) { return '<div class="w-row"><span>' + esc(z) + "</span><b>?</b></div>"; }
          }).join("");
          html(t.q(".w-rows"), rows);
        }
      },
      cpu: gauge("CPU", "cpu", (sys, hi) => [sys.cpu, sys.ghz ? sys.ghz.toFixed(1) + " GHz" : "", hi.cpu]),
      ram: gauge("RAM", "ram", (sys, hi) => [sys.mem && sys.mem.pct, sys.mem ? h.fmtPair(sys.mem.used, sys.mem.total) : "", hi.mem]),
      gpu: gauge("GPU", "gpu", (sys, hi) => [sys.gpu && sys.gpu.pct, sys.gpu && sys.gpu.vram_total ? "VRAM " + h.fmtPair(sys.gpu.vram_used, sys.gpu.vram_total) : "", hi.gpu]),
      disk: gauge("Disco", "disk", (sys, hi) => { const d = h.systemDrive(sys.drives); return [d && d.pct, d ? h.fmtBytes(d.free, 0) + " " + h.tr("libres") : "", hi.disk]; }),
      cores: {
        cls: "w-cores",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("cpu") + '<span class="wco-t">CPU</span></div><div class="cores"></div>'; t.n = -1; },
        render(t, s) {
          const sys = s.system || {}, cores = sys.cores || [];
          setText(t.q(".wco-t"), "CPU " + (sys.cpu == null ? "--" : Math.round(sys.cpu) + "%") + (sys.ghz ? " · " + sys.ghz.toFixed(2) + " GHz" : ""));
          const box = t.q(".cores");
          if (cores.length !== t.n) { t.n = cores.length; box.innerHTML = cores.map(() => '<div class="core"><i></i></div>').join(""); }
          cores.forEach((v, i) => { box.children[i].firstChild.style.height = v + "%"; });
        }
      },
      net: {
        cls: "w-net",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("globe") + h.tr("Red") + '</div><canvas></canvas><div class="net-vals"><span class="rx">' + icon("down") + '<b class="wn-rx">--</b></span><span class="tx">' + icon("up") + '<b class="wn-tx">--</b></span></div>'; },
        render(t, s) {
          const net = (s.system || {}).net || {}, hi = s.history || {};
          setText(t.q(".wn-rx"), h.fmtRate(net.rx));
          setText(t.q(".wn-tx"), h.fmtRate(net.tx));
          if (t.visible) drawChart(t.q("canvas"), [hi.rx || [], hi.tx || []], [css("--cpu") || "#38bdf8", css("--gpu") || "#f472b6"]);
        }
      },
      procs: {
        cls: "w-list",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("activity") + h.tr("Procesos") + '</div><div class="w-rows"></div>'; },
        render(t, s) {
          const rows = (s.procs || []).slice(0, t.h * 3 + 1).map((p) => '<div class="w-row" data-proc="' + esc(p.name) + '"><span>' + esc(p.name) +
            '</span><b class="' + (p.cpu >= 20 ? "hot" : "") + '">' + p.cpu.toFixed(1) + "%</b><small>" + h.fmtBytes(p.mem, 0) + "</small></div>").join("");
          html(t.q(".w-rows"), rows);
        }
      },
      drives: {
        cls: "w-list",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("drive") + h.tr("Discos") + '</div><div class="w-rows"></div>'; },
        render(t, s) {
          html(t.q(".w-rows"), ((s.system || {}).drives || []).map((d) => '<div class="w-row w-bar"><span>' + esc(d.name) + "</span><div class=\"bar\"><i style=\"width:" + d.pct + '%"></i></div><small>' + h.fmtBytes(d.free, 0) + "</small></div>").join(""));
        }
      },
      battery: {
        cls: "w-big",
        init(t) { t.el.innerHTML = '<span class="wb-ic"></span><b class="wb-v">--</b><small class="wb-s">' + h.tr("Bateria del PC") + "</small>"; },
        render(t, s) {
          const bat = (s.system || {}).battery;
          html(t.q(".wb-ic"), icon(bat && bat.ac ? "bolt" : "battery"));
          setText(t.q(".wb-v"), bat ? bat.pct + "%" : "—");
          setText(t.q(".wb-s"), bat ? (bat.ac ? h.tr("enchufado") : h.tr("con bateria")) : h.tr("sin bateria"));
        }
      },
      uptime: {
        cls: "w-big",
        init(t) { t.el.innerHTML = '<span class="wb-ic">' + icon("clock") + '</span><b class="wb-v">--</b><small>' + h.tr("encendido") + "</small>"; },
        render(t, s) { setText(t.q(".wb-v"), h.fmtUptime((s.system || {}).uptime || 0)); }
      },
      pc: {
        cls: "w-big",
        init(t) { t.el.innerHTML = '<span class="wb-ic">' + icon("desktop") + '</span><b class="wb-v">PC</b><small class="wb-s"></small>'; },
        render(t, s) {
          const pc = s.pc || {};
          setText(t.q(".wb-v"), s.host || "PC");
          setText(t.q(".wb-s"), pc.locked ? h.tr("bloqueado") : pc.idle > 120 ? h.tr("sin usar") + " " + Math.round(pc.idle / 60) + " min" : h.tr("en uso"));
        }
      },
      weather: {
        cls: "w-weather",
        init(t) { t.el.innerHTML = '<span class="ww-ic"></span><div class="ww-t"><b class="ww-temp">--</b><small class="ww-desc">' + h.tr("Elige una ciudad en la configuracion del PC") + '</small></div><div class="wx-days"></div>'; },
        render(t, s) {
          const w = s.weather;
          if (!w) return;
          const r = h.wx(w.code, w.is_day);
          html(t.q(".ww-ic"), icon(r[0]));
          setText(t.q(".ww-temp"), w.temp == null ? "--" : Math.round(w.temp) + (w.units === "fahrenheit" ? "°F" : "°"));
          setText(t.q(".ww-desc"), r[1] + (w.place ? " · " + w.place.split(",")[0] : ""));
          if (t.w >= 2) {
            html(t.q(".wx-days"), (w.days || []).slice(1, t.w >= 3 ? 4 : 3).map((d) => {
              const date = new Date(d.date + "T12:00:00");
              return '<div class="wx-day">' + esc(date.toLocaleDateString(h.lang, { weekday: "short" }).replace(".", "")) + icon(h.wx(d.code, true)[0]) + "<b>" + Math.round(d.max) + "°</b>" + Math.round(d.min) + "°</div>";
            }).join(""));
          }
        }
      },
      media: {
        cls: "w-media",
        init(t) {
          const art = t.h >= 2 || t.w >= 3;
          t.el.innerHTML = (art ? '<div class="wm-art"><img alt=""><span data-icon="music"></span></div>' : "") +
            '<div class="wm-info"><small class="wm-app">' + h.tr("Multimedia") + '</small><b class="wm-title" translate="no">' + h.tr("Nada sonando") + '</b><span class="wm-artist" translate="no"></span>' +
            '<div class="bar wm-bar"><i></i></div><div class="wm-ctl"><button class="round small" data-builtin="media_prev" data-icon="prev"></button>' +
            '<button class="round small wm-play" data-builtin="media_play_pause" data-icon="play"></button><button class="round small" data-builtin="media_next" data-icon="next"></button></div></div>';
          h.hydrate(t.el);
        },
        render(t, s) {
          const m = s.media;
          setText(t.q(".wm-app"), m ? m.app || h.tr("Multimedia") : h.tr("Multimedia"));
          setText(t.q(".wm-title"), m ? m.title : h.tr("Nada sonando"));
          setText(t.q(".wm-artist"), m ? m.artist || "" : "");
          h.setIcon(t.q(".wm-play"), m && m.status === "playing" ? "pause" : "play");
          const img = t.q(".wm-art img");
          if (img) {
            const key = m && m.art;
            if (!key) { img.removeAttribute("src"); img.dataset.key = ""; t.q(".wm-art").classList.remove("has-art"); }
            else if (img.dataset.key !== key) { img.dataset.key = key; img.onload = () => t.q(".wm-art").classList.add("has-art"); img.src = "/api/media/art?k=" + encodeURIComponent(key); }
          }
        },
        tick(t, now, s) {
          const m = s && s.media, bar = t.q(".wm-bar i");
          if (!m || !m.duration) { bar.style.width = "0%"; return; }
          let pos = m.position || 0;
          if (m.status === "playing" && m.updated) pos += (Date.now() + h.clockOffset() - m.updated) / 1000;
          bar.style.width = Math.max(0, Math.min(100, 100 * pos / m.duration)).toFixed(1) + "%";
        }
      },
      volume: {
        cls: "w-volume",
        init(t) {
          t.el.innerHTML = '<button class="round small wv-mute" data-icon="volume"></button><div class="vol"><input type="range" min="0" max="100" step="1" class="wv-range"><span class="vol-val wv-val">--</span></div><button class="round small wv-mic" data-icon="mic"></button>';
          h.hydrate(t.el);
          slider(t, ".wv-range", (v) => { t.sentAt = Date.now(); h.api("/api/audio", { body: { volume: v } }).catch((e) => h.toast(e.message, true)); });
          t.q(".wv-mute").addEventListener("click", () => { const a = (lastState && lastState.audio) || {}; h.vibrate(10); h.api("/api/audio", { body: { muted: !a.muted } }).catch((e) => h.toast(e.message, true)); });
          t.q(".wv-mic").addEventListener("click", () => { const a = (lastState && lastState.audio) || {}; h.vibrate(10); h.api("/api/audio", { body: { mic_muted: !a.mic_muted } }).catch((e) => h.toast(e.message, true)); });
        },
        render(t, s) {
          const a = s.audio || {}, r = t.q(".wv-range");
          if (a.volume != null && !t.dragging && Date.now() - (t.sentAt || 0) > 1500) { r.value = a.volume; r.style.setProperty("--p", a.volume + "%"); }
          setText(t.q(".wv-val"), a.volume == null ? "--" : String(Math.round(+r.value)));
          t.q(".wv-mute").classList.toggle("on", !!a.muted);
          h.setIcon(t.q(".wv-mute"), a.muted ? "volume-x" : "volume");
          t.q(".wv-mic").hidden = a.mic_muted == null || t.w < 3;
          t.q(".wv-mic").classList.toggle("on", !!a.mic_muted);
          h.setIcon(t.q(".wv-mic"), a.mic_muted ? "mic-off" : "mic");
        }
      },
      mic: {
        cls: "w-big w-tap",
        init(t) {
          t.el.innerHTML = '<span class="wb-ic wmic-ic"></span><b class="wb-v">' + h.tr("Micro") + '</b><small class="wb-s"></small>';
          t.el.addEventListener("click", () => { const a = (lastState && lastState.audio) || {}; h.vibrate(15); h.api("/api/audio", { body: { mic_muted: !a.mic_muted } }).catch((e) => h.toast(e.message, true)); });
        },
        render(t, s) {
          const muted = (s.audio || {}).mic_muted;
          html(t.q(".wmic-ic"), icon(muted ? "mic-off" : "mic"));
          setText(t.q(".wb-s"), muted == null ? h.tr("sin microfono") : muted ? h.tr("silenciado") : h.tr("activo"));
          t.el.classList.toggle("alarm", !!muted);
        }
      },
      brightness: {
        cls: "w-volume",
        init(t) {
          t.el.innerHTML = '<span class="bright-icon" data-icon="sun"></span><div class="vol"><input type="range" min="0" max="100" step="5" class="wbr-range"><span class="vol-val wbr-val">--</span></div>';
          h.hydrate(t.el);
          slider(t, ".wbr-range", (v) => { t.sentAt = Date.now(); h.api("/api/brightness", { body: { level: v }, timeout: 15000 }).catch((e) => h.toast(e.message, true)); });
        },
        render(t, s) {
          const b = s.brightness || {}, r = t.q(".wbr-range");
          if (b.level != null && !t.dragging && Date.now() - (t.sentAt || 0) > 3000) { r.value = b.level; r.style.setProperty("--p", b.level + "%"); }
          setText(t.q(".wbr-val"), b.available ? String(r.value) : "—");
          r.disabled = !b.available;
        }
      },
      shortcuts: {
        cls: "w-shortcuts",
        init(t) { t.el.innerHTML = '<div class="shortcuts"></div>'; t.sig = ""; },
        render(t, s) {
          const list = s.shortcuts || [], sig = JSON.stringify(list);
          if (sig === t.sig) return;
          t.sig = sig;
          t.q(".shortcuts").innerHTML = list.length ? list.map(h.shortcutButton).join("") : '<div class="empty">' + h.tr("Anade accesos desde la configuracion del PC") + "</div>";
        }
      },
      button: {
        cls: "w-button",
        init(t) { t.sig = ""; },
        render(t, s) {
          const sc = (s.shortcuts || []).find((x) => x.id === t.params.shortcut) || null;
          const sig = JSON.stringify(sc);
          if (sig === t.sig) return;
          t.sig = sig;
          t.el.innerHTML = sc ? h.shortcutButton(sc) : '<div class="empty">' + h.tr("Elige el acceso en la configuracion") + "</div>";
        }
      },
      claude: {
        cls: "w-claude",
        init(t) {
          t.el.innerHTML = '<button class="claude-strip" data-goto-id="claude"><span class="cs-icon" data-icon="sparkle"></span><span class="cs-text"><b>Claude Code</b><small class="wcl-line"></small></span><span class="cs-count wcl-n">0</span></button>';
          h.hydrate(t.el);
        },
        render(t, s) {
          const c = s.claude || {}, list = c.sessions || [];
          const blocked = list.filter((x) => x.state === "blocked").length, waiting = list.filter((x) => x.state === "waiting").length;
          const parts = [];
          if (c.active) parts.push(c.active + " " + h.tr("trabajando"));
          if (blocked) parts.push(blocked + " " + h.tr("necesitan atencion"));
          if (waiting) parts.push(waiting + " " + h.tr(waiting === 1 ? "te espera" : "te esperan"));
          if ((s.approvals || []).length) parts.unshift((s.approvals || []).length + " " + h.tr("permisos pendientes"));
          setText(t.q(".wcl-line"), parts.join(" · ") || (list.length ? list.length + " " + h.tr("recientes") : h.tr("sin sesiones recientes")));
          setText(t.q(".wcl-n"), String(c.active || 0));
          t.q(".claude-strip").classList.toggle("busy", (c.active || 0) > 0);
        }
      },
      sessions: {
        cls: "w-list",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("sparkle") + h.tr("Sesiones de IA") + '</div><div class="w-rows"></div>'; },
        render(t, s) {
          const all = h.allSessions(s).slice(0, t.h * 2 + 1);
          html(t.q(".w-rows"), all.length ? all.map((x) => '<div class="w-row w-sess ' + esc(x.state) + '"><i class="st"></i><span translate="no">' + esc(x.title) +
            '</span><small>' + esc(x.tool_label || h.stateLabel(x.state)) + "</small></div>").join("") : '<div class="empty">' + h.tr("Sin sesiones recientes") + "</div>");
        }
      },
      aiusage: {
        cls: "w-list w-ai",
        init(t) {
          t.el.innerHTML = '<div class="w-head">' + icon("activity") + h.tr("Uso de IA") + '<small>' + h.tr("en este PC") + '</small></div>' +
            '<div class="aiq"><div class="aiq-sec aiq-codex"></div><div class="aiq-sec aiq-claude"></div></div>';
        },
        render(t, s) {
          const ai = s.ai || {};
          if (!ai.enabled) {
            html(t.q(".aiq"), '<div class="empty">' + h.tr("Activa «Uso de IA» en la configuracion del PC") + "</div>");
            t.off = true;
            return;
          }
          if (t.off) { t.off = false; t.q(".aiq").innerHTML = '<div class="aiq-sec aiq-codex"></div><div class="aiq-sec aiq-claude"></div>'; }
          t.ai = ai;
          this.tick(t, Date.now());
        },
        tick(t, now) {
          const ai = t.ai;
          if (!ai || t.off) return;
          const pcNow = (now + h.clockOffset()) / 1000;
          // Codex: porcentaje oficial del ultimo dato conocido
          const lim = (ai.codex || {}).limits;
          let cx = '<div class="aiq-t"><b>Codex</b>';
          if (!lim) {
            cx += "<small>" + h.tr("sin datos: usa Codex en este PC") + "</small></div>";
          } else {
            const allExpired = lim.windows.every((w) => w.expired);
            const age = lim.as_of ? pcNow - lim.as_of : 0;
            cx += "<small>" + esc([lim.plan ? lim.plan.charAt(0).toUpperCase() + lim.plan.slice(1) : "",
              allExpired ? h.tr("sin datos desde") + " " + fmtDay(lim.as_of) : age > 3600 ? h.tr("dato de hace") + " " + fmtDur(age) : ""].filter(Boolean).join(" · ")) + "</small></div>";
            cx += lim.windows.map((w) => {
              const label = w.minutes === 300 ? "5 h" : w.minutes === 10080 ? h.tr("Semana") : fmtDur(w.minutes * 60);
              if (w.expired) {
                return '<div class="aiq-row off"><span>' + label + '</span><div class="bar"><i></i></div><b>—</b><small>' + h.tr("reiniciada") + "</small></div>";
              }
              const cls = w.used >= 90 ? " hot" : w.used >= 70 ? " warm" : "";
              return '<div class="aiq-row' + cls + '"><span>' + label + '</span><div class="bar"><i style="width:' + w.used.toFixed(0) + '%"></i></div><b>' +
                Math.round(w.used) + ' %</b><small>' + (w.resets_at ? fmtDur(w.resets_at - pcNow) : "") + "</small></div>";
            }).join("");
          }
          html(t.q(".aiq-codex"), cx);
          // Claude Code: tokens registrados en este PC
          const c = ai.claude || {};
          let cl = '<div class="aiq-t"><b>Claude Code</b><small>' + h.tr("tokens") + "</small></div>";
          [["h5", "5 h"], ["d7", h.tr("7 dias")]].forEach((p) => {
            const w = c[p[0]] || {};
            cl += '<div class="aiq-row tok"><span>' + p[1] + "</span><b>" + fmtTok(w.output) + "</b><small>" + h.tr("salida") + " · " +
              fmtTok((w.input || 0) + (w.cache_write || 0)) + " " + h.tr("entrada") + " · " + fmtTok(w.cache_read) + " " + h.tr("cache") + "</small></div>";
          });
          html(t.q(".aiq-claude"), cl);
        }
      },
      approvals: {
        cls: "w-big",
        init(t) { t.el.innerHTML = '<span class="wb-ic">' + icon("check") + '</span><b class="wb-v">--</b><small class="wb-s"></small>'; },
        render(t, s) {
          const pending = (s.approvals || []).length;
          setText(t.q(".wb-v"), pending ? String(pending) : s.claude_hooks && s.approvals_on ? h.tr("Activos") : h.tr("Apagados"));
          setText(t.q(".wb-s"), pending ? h.tr("permisos pendientes") : !s.claude_hooks ? h.tr("sin conectar") : h.tr("permisos de Claude"));
          t.el.classList.toggle("alarm", pending > 0);
        }
      },
      github: {
        cls: "w-list",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("pr") + 'GitHub<small class="wgh-u"></small></div><div class="w-rows"></div>'; },
        render(t, s) {
          const g = s.github;
          if (!g) { html(t.q(".w-rows"), '<div class="empty">' + h.tr("Activa GitHub en la configuracion del PC") + "</div>"); return; }
          setText(t.q(".wgh-u"), g.login ? "@" + g.login : "");
          if (g.error) { html(t.q(".w-rows"), '<div class="empty">' + esc(g.error) + "</div>"); return; }
          const rows = (g.review || []).map((p) => ({ p: p, ci: "PENDING", tag: h.tr("revisar") })).concat((g.mine || []).map((p) => ({ p: p, ci: p.ci || "", tag: "" })));
          html(t.q(".w-rows"), rows.slice(0, t.h * 3).map((r) => '<a class="w-row" href="' + esc(r.p.url) + '" target="_blank" rel="noopener"><i class="ci ' + esc(r.ci) + '"></i><span translate="no">' + esc(r.p.title) +
            "</span><small>" + esc((r.tag ? r.tag + " · " : "") + r.p.repo.split("/").pop() + "#" + r.p.number) + "</small></a>").join("") || '<div class="empty">' + h.tr("Nada pendiente") + "</div>");
        }
      },
      usage: {
        cls: "w-list",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("clock") + h.tr("Hoy en el PC") + '<small class="wu-t"></small></div><div class="w-rows"></div>'; },
        render(t, s) {
          const u = s.usage || {};
          if (u.enabled === false) { html(t.q(".w-rows"), '<div class="empty">' + h.tr("Desactivado") + "</div>"); return; }
          const apps = u.apps || [], max = apps.length ? apps[0].seconds : 1;
          setText(t.q(".wu-t"), u.total ? h.fmtHM(u.total) : "");
          html(t.q(".w-rows"), apps.slice(0, t.h * 2 + 1).map((a) => '<div class="w-row w-bar"><span>' + esc(a.name) + '</span><div class="bar"><i style="width:' + (100 * a.seconds / max).toFixed(0) + '%"></i></div><small>' + h.fmtHM(a.seconds) + "</small></div>").join("") || '<div class="empty">' + h.tr("Sin datos todavia") + "</div>");
        }
      },
      focus: {
        cls: "w-big w-tap",
        init(t) {
          t.el.innerHTML = '<small class="wf-mode"></small><b class="wb-v wf-time">25:00</b><small class="wb-s">' + h.tr("toca para empezar o pausar") + "</small>";
          t.el.addEventListener("click", () => { h.vibrate(12); h.focus.toggle(); });
        },
        tick(t) {
          const f = h.focus.info();
          setText(t.q(".wf-time"), f.time);
          setText(t.q(".wf-mode"), f.mode);
          t.el.classList.toggle("running", f.running);
        }
      },
      notes: {
        cls: "w-notes",
        init(t) {
          t.el.innerHTML = '<div class="w-head">' + icon("file") + h.tr("Notas rapidas") + '</div><form class="note-form"><textarea rows="2" maxlength="4000" placeholder="' + h.tr("Escribe o dicta una idea…") + '"></textarea><button class="round small" type="submit" data-icon="check"></button></form><div class="w-rows"></div>';
          h.hydrate(t.el);
          t.q("form").addEventListener("submit", async (e) => {
            e.preventDefault();
            const ta = t.q("textarea"), text = ta.value.trim();
            if (!text) return;
            try { await h.api("/api/notes", { body: { text: text } }); ta.value = ""; h.vibrate(15); h.toast("✓ " + h.tr("Nota guardada en el PC")); t.loaded = 0; } catch (err) { h.toast(err.message, true); }
          });
          t.loaded = 0;
        },
        render(t) {
          if (Date.now() - t.loaded < 20000 || !t.visible) return;
          t.loaded = Date.now();
          h.api("/api/notes").then((r) => {
            html(t.q(".w-rows"), r.notes.slice(0, 3).map((n) => '<div class="w-row w-note"><small>' + esc(n.time.slice(5)) + '</small><span translate="no">' + esc(n.text) + "</span></div>").join("") || '<div class="empty">' + h.tr("Sin notas todavia") + "</div>");
          }).catch(() => {});
        }
      },
      alerts: {
        cls: "w-list",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("bell") + h.tr("Ultimos avisos") + '</div><div class="w-rows"></div>'; },
        render(t) {
          const ev = h.recentEvents().slice(0, t.h * 2 + 1);
          html(t.q(".w-rows"), ev.map((e) => '<div class="w-row"><span>' + esc(e.title) + "</span><small>" + new Date(e.t).toLocaleTimeString(h.lang, { hour: "2-digit", minute: "2-digit" }) + "</small></div>").join("") || '<div class="empty">' + h.tr("Sin avisos") + "</div>");
        }
      },
      screen: {
        cls: "w-screen",
        init(t) { t.el.innerHTML = '<img alt=""><small class="empty">' + h.tr("Pantalla del PC") + "</small>"; t.at = 0; t.busy = false; },
        render(t, s) {
          if (!t.visible || t.busy || Date.now() - t.at < 3000 || (s.features || {}).screen === false) return;
          t.busy = true;
          t.at = Date.now();
          fetch("/api/screen", { headers: { "X-PC-Token": h.token }, cache: "no-store" }).then((r) => r.ok ? r.blob() : null).then((b) => {
            if (!b) return;
            const img = t.q("img"), url = URL.createObjectURL(b);
            img.onload = () => { if (t.url) URL.revokeObjectURL(t.url); t.url = url; t.q(".empty").hidden = true; };
            img.src = url;
          }).catch(() => {}).finally(() => { t.busy = false; });
        }
      },
      phonebat: {
        cls: "w-big",
        init(t) {
          t.el.innerHTML = '<span class="wb-ic">' + icon("phone") + '</span><b class="wb-v">--</b><small class="wb-s">' + h.tr("Bateria del movil") + "</small>";
          if (navigator.getBattery) navigator.getBattery().then((b) => { t.bat = b; }).catch(() => {});
        },
        tick(t) { if (t.bat) { setText(t.q(".wb-v"), Math.round(t.bat.level * 100) + "%"); setText(t.q(".wb-s"), t.bat.charging ? h.tr("cargando") : h.tr("Bateria del movil")); } }
      },
      mixer: {
        cls: "w-list w-mixer",
        init(t) {
          t.el.innerHTML = '<div class="w-head">' + icon("sliders") + h.tr("Volumen por app") + '</div><div class="mx-rows"><div class="empty">' + h.tr("Cargando…") + "</div></div>";
          t.rows = new Map();
          t.sent = {};
          t.at = 0;
          t.busy = false;
          t.drag = null;
          const box = t.q(".mx-rows"), timers = {};
          box.addEventListener("input", (e) => {
            const row = e.target.closest(".mx-row");
            if (!row) return;
            const key = row.dataset.key, v = +e.target.value;
            t.drag = key;
            t.sent[key] = Date.now();
            e.target.style.setProperty("--p", v + "%");
            setText(row.querySelector(".mx-val"), String(v));
            clearTimeout(timers[key]);
            timers[key] = setTimeout(() => { t.sent[key] = Date.now(); mixerSend(t, { key: key, volume: v }); }, 200);
          });
          box.addEventListener("change", () => { setTimeout(() => { t.drag = null; }, 1200); });
          box.addEventListener("click", (e) => {
            const btn = e.target.closest(".mx-mute");
            if (!btn) return;
            const key = btn.closest(".mx-row").dataset.key, app = (t.apps || []).find((a) => a.key === key);
            if (!app) return;
            h.vibrate(10);
            mixerSend(t, { key: key, muted: !app.muted });
          });
        },
        render(t) {
          if (!t.visible || t.busy || Date.now() - t.at < 2000) return;
          t.busy = true;
          t.at = Date.now();
          h.api("/api/mixer").then((d) => mixerPaint(t, d.apps)).catch((e) => mixerPaint(t, null, e.message)).finally(() => { t.busy = false; });
        }
      },
      calendar: {
        cls: "w-list w-cal",
        init(t) { t.el.innerHTML = '<div class="w-head">' + icon("calendar") + h.tr("Agenda") + '<small class="cal-warn"></small></div><div class="w-rows"></div>'; t.sig = ""; },
        render(t, s) { calPaint(t, new Date(), s); },
        tick(t, now, s) { calPaint(t, now, s); }
      },
      radio: {
        cls: "w-radio",
        init(t) {
          t.el.innerHTML = '<div class="wr-main"><span class="wr-ic">' + icon("radio") + '</span><div class="wr-info"><small class="wr-state">Radio</small><b class="wr-name" translate="no">--</b></div>' +
            '<div class="wr-ctl"><button type="button" class="round small wr-prev" data-icon="prev"></button><button type="button" class="round small wr-play" data-icon="play"></button>' +
            '<button type="button" class="round small wr-next" data-icon="next"></button></div></div>' + (t.h >= 2 ? '<div class="wr-list"></div>' : "");
          h.hydrate(t.el);
          radio.tiles.add(t);
          t.q(".wr-play").addEventListener("click", () => {
            h.vibrate(10);
            if (radio.state === "playing" || radio.state === "loading") radioStop(); else radioPlay(radioCurrent());
          });
          t.q(".wr-prev").addEventListener("click", () => { h.vibrate(8); radioStep(-1); });
          t.q(".wr-next").addEventListener("click", () => { h.vibrate(8); radioStep(1); });
          const box = t.q(".wr-list");
          if (box) box.addEventListener("click", (e) => {
            const b = e.target.closest(".wr-st");
            if (!b) return;
            const st = radioStations()[+b.dataset.i];
            if (!st) return;
            h.vibrate(10);
            if (b.classList.contains("live")) radioStop(); else radioPlay(st);
          });
          radioPaint(t);
        },
        render(t) {
          if (radio.state !== "stopped" && radio.url && !radioStations().some((x) => x.url === radio.url)) radioStop();
          radioPaint(t);
        }
      },
      label: {
        cls: "w-label",
        init(t) { t.el.textContent = t.params.text || ""; }
      }
    };

    // ------------------------------------------------------------ construccion de paginas
    function build(layout, pagesEl) {
      const sig = JSON.stringify(layout.pages);
      if (sig === layoutSig) return false;
      layoutSig = sig;
      tiles = [];
      radio.tiles.clear();
      pagesEl.querySelectorAll(".page-dash").forEach((p) => p.remove());
      const first = pagesEl.firstElementChild;
      layout.pages.forEach((page, n) => {
        const sec = document.createElement("section");
        sec.className = "page page-dash";
        sec.dataset.pageId = "dash:" + page.id;
        sec.dataset.name = page.name;
        sec.dataset.pageIcon = page.icon;
        sec.setAttribute("aria-label", page.name);
        page.widgets.forEach((w) => {
          const def = W[w.type];
          if (!def) return;
          const wh = sizeOf(w.size);
          const el = document.createElement("div");
          el.className = "card tile " + (def.cls || "");
          el.dataset.w = wh[0];
          el.dataset.h = wh[1];
          el.dataset.type = w.type;
          sec.appendChild(el);
          const t = { el: el, def: def, type: w.type, params: w.params || {}, w: wh[0], h: wh[1], page: sec, visible: false,
            q: (selector) => el.querySelector(selector) };
          try { if (def.init) def.init(t); } catch (e) { el.textContent = "Error: " + e.message; }
          tiles.push(t);
        });
        if (n === 0) { const setup = document.getElementById("setupMini"); if (setup) sec.appendChild(setup); }
        pagesEl.insertBefore(sec, first);
      });
      h.hydrate(pagesEl);
      if (lastState) render(lastState);
      return true;
    }

    function setVisiblePage(pageEl) { tiles.forEach((t) => { t.visible = t.page === pageEl; }); }

    function render(s) {
      lastState = s;
      tiles.forEach((t) => { if (t.def.render) { try { t.def.render(t, s); } catch (e) { /* un widget roto no tumba el panel */ } } });
    }

    function tick() {
      const now = new Date();
      tiles.forEach((t) => { if (t.def.tick) { try { t.def.tick(t, now, lastState); } catch (e) { /* idem */ } } });
    }

    return { build: build, render: render, tick: tick, setVisiblePage: setVisiblePage, count: () => Object.keys(W).length, types: W };
  };
})();
