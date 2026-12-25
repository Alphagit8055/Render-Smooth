/* Render Smooth 3.0 front end. All system work is done by the Python api (web_app.Api). */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (v, d = 0) => (v == null || isNaN(v) ? "--" : Number(v).toFixed(d));
  const assetUrl = (p) => encodeURI(p);

  let S = null;            // bootstrap state
  let api = null;
  let fixStatus = {};      // key -> [is_applied, badge, tone]
  let busy = new Set();    // fix keys in flight
  let logCount = 0;
  let diagFilter = "all";
  let diagFindings = [];
  let lastStats = null;
  let lastFps = null;
  let ftHist = [];
  const FT_RING = new Float32Array(120);
  let ftRingLen = 0, chartRaf = 0, chartDirty = false;
  let qualityMode = "full";
  const MAX_LOG_ROWS = 200;
  let pmOn = false, boostOn = false;
  let themeSaveTimer = null;

  /* ------------------------------------------------------------ api plumbing */
  const RPC_METHODS = ["bootstrap", "poll", "run_diagnosis", "sync_fix_status", "apply_fixes", "undo_all_fixes",
    "confirm_hyperv", "add_exe", "remove_exe", "save_settings", "set_theme", "set_glass", "set_window_glass",
    "set_boost", "set_monitor", "scan_procs", "export_text", "open_telegram", "clear_cache_note"];

  // Calls the Python backend over the loopback JSON bridge (POST /rpc/<method>).
  function rpcShim() {
    const shim = {};
    RPC_METHODS.forEach((name) => {
      shim[name] = async (...args) => {
        const r = await fetch("/rpc/" + name, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ args }),
        });
        const j = await r.json();
        if (!j.ok) throw new Error(j.error || "backend error");
        return j.result;
      };
    });
    return shim;
  }

  function ready() {
    if (window.pywebview && window.pywebview.api) return Promise.resolve(window.pywebview.api);
    return Promise.resolve(rpcShim());
  }

  function toast(msg, ms) {
    const t = document.createElement("div");
    t.className = "toast";
    t.textContent = msg;
    document.body.appendChild(t);
    setTimeout(() => t.remove(), ms || 3200);
  }

  function footer(msg) { $("#foot-status").textContent = msg; }

  /* ------------------------------------------------------------ navigation */
  function applyQuality(q) {
    qualityMode = (q === "balanced" || q === "static") ? q : "full";
    document.body.classList.toggle("perf-static", qualityMode === "static");
    document.body.classList.toggle("hero-drift", qualityMode === "balanced");
    const hv = $("#hero-video");
    if (hv) {
      const onHome = document.body.dataset.page === "home";
      const dsrc = hv.getAttribute("data-src");
      if (qualityMode === "full" && dsrc) {
        if (!hv.getAttribute("src")) hv.src = dsrc;
        hv.classList.remove("hidden");
        if (onHome && !document.hidden && !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches)) {
          hv.play().catch(() => {});
        } else {
          hv.pause();
        }
      } else {
        hv.pause();
        hv.classList.add("hidden");
      }
    }
  }

  function go(page) {
    document.body.dataset.page = page; // the root-level media layer shows only on Home
    setWindowGlass(page);
    applyQuality(qualityMode);
    $$(".page").forEach((p) => p.classList.toggle("active", p.id === "page-" + page));
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.go === page));
    $("#main").scrollTop = 0;
    if (window.RSHeader) {
      const tab = $(`.tab[data-go="${page}"]`);
      window.RSHeader.setSection(tab ? tab.textContent.trim() : page);
    }
    if (page === "fps") { syncPm(); scheduleChart(); }
    if (page === "log") renderLogCount();
  }

  document.addEventListener("click", (e) => {
    const el = e.target.closest("[data-go]");
    if (el) {
      go(el.dataset.go);
      if (el.dataset.run === "1" && api) runDiagnosis();
    }
  });

  /* ------------------------------------------------------------ bootstrap */
  async function boot() {
    api = await ready();
    S = await api.bootstrap();
    try {
      new PerformanceObserver((list) => list.getEntries().forEach((e) => {
        if (e.duration > 150) api.client_log("long task " + Math.round(e.duration) + " ms").catch(() => {});
      })).observe({ entryTypes: ["longtask"] });
    } catch (e) { /* longtask timing not available in this runtime */ }
    $("#ver").textContent = "v" + S.version;
    $("#st-ver").textContent = S.version + " · " + S.dev;
    $("#admin").textContent = S.is_admin ? "ADMINISTRATOR" : "STANDARD USER";
    $("#admin").classList.toggle("off", !S.is_admin);
    $("#foot-status").textContent = S.safety ? "Ready." : "";
    $("#tg").addEventListener("click", () => api.open_telegram());
    $("#st-pm").textContent = S.presentmon.ready ? (S.presentmon.bundled ? "Bundled Intel PresentMon · ready" : "Custom path · ready") : "NOT FOUND";
    renderThemes();
    $("#st-glass").checked = !!S.glass_on;
    $("#st-glass-debug").checked = !!S.glass_debug;
    document.body.classList.toggle("glass-debug", !!S.glass_debug);
    $("#st-glass-mode").value = S.glass_mode || "auto";
    fillSliders();
    glassStatus({ mode: S.glass_resolved || "—", build: S.glass_build || "—" });
    setWindowGlass(document.body.dataset.page);
    $("#st-adaptive-header").checked = S.adaptive_header !== false;
    $("#st-hide-600").checked = S.hide_600 !== false;
    $("#st-quality").value = S.quality || "full";
    applyQuality($("#st-quality").value);
    if (window.RSHeader) {
      window.RSHeader.init({ getFps: () => lastFps });
      window.RSHeader.setOptions({ enabled: $("#st-adaptive-header").checked, hideAfter600: $("#st-hide-600").checked });
    }
    fillSliders();
    applyTheme(S.theme_id, S.theme_dim, true);
    renderSettings();
    renderFixes();
    renderProfiles();
    setInterval(poll, 350);
    // Defer background diagnosis and sync until after first paint.
    requestAnimationFrame(() => setTimeout(() => { runDiagnosisQuiet(); syncFixes(); }, 0));
    document.addEventListener("visibilitychange", () => {
      applyQuality(qualityMode);
      if (document.hidden && chartRaf) { cancelAnimationFrame(chartRaf); chartRaf = 0; }
      else if (!document.hidden && document.body.dataset.page === "fps") scheduleChart();
    });
  }

  /* ------------------------------------------------------------ themes & hero */
  function themeById(id) { return S.themes.find((t) => t.id === id) || S.themes[0]; }

  function applyTheme(id, dim, initial) {
    const t = themeById(id);
    const v = $("#hero-video");
    const poster = $("#hero-poster");
    const still = assetUrl(t.image || t.preview);
    poster.src = still;
    v.poster = still;
    // Theme colour drives the fade, the solid area below the hero, and the text scrim together.
    document.documentElement.style.setProperty("--bg", t.bg || "#0B0714");
    // Uniform black dim from the Themes slider (black, not theme-coloured); the bottom fade is in CSS.
    $("#hero-dim").style.setProperty("--dim-pct", Math.round(Math.max(0, Math.min(0.85, dim)) * 60) + "%");
    $("#theme-chip").textContent = "Theme: " + t.name;
    const reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    if (t.video && qualityMode === "full") {
      const src = assetUrl(t.video);
      if (v.getAttribute("data-src") !== src) {
        v.setAttribute("data-src", src);
        v.src = src;
        v.onerror = () => { v.classList.add("hidden"); v.removeAttribute("src"); };
      }
      v.classList.remove("hidden");
      if (reduceMotion || document.hidden || document.body.dataset.page !== "home") v.pause(); else v.play().catch(() => {});
    } else {
      if (t.video) v.setAttribute("data-src", assetUrl(t.video));
      else v.removeAttribute("data-src");
      v.pause();
      v.removeAttribute("src");
      v.classList.add("hidden");
    }
    if (!initial) footer("Theme set to " + t.name + ".");
    renderThemeCards();
  }

  function renderThemes() {
    const grid = $("#theme-grid");
    grid.innerHTML = S.themes.map((t, i) => `
      <button class="theme-card" data-theme="${esc(t.id)}">
        <img src="${esc(assetUrl(t.preview))}" alt="${esc(t.name)} preview" loading="lazy">
        <div class="meta"><div><b>${i + 1}. ${esc(t.name)}</b><small>${t.kind === "video" ? "Video · full screen" : "Still image"}</small></div>
          <span class="badge muted" data-active="${esc(t.id)}"></span></div>
      </button>`).join("");
    $("#dim").value = Math.round(S.theme_dim * 100);
    $("#dim-val").textContent = Math.round(S.theme_dim * 100) + "%";
    fillSliders();
    renderThemeCards();
  }

  function renderThemeCards() {
    $$(".theme-card").forEach((c) => {
      const on = c.dataset.theme === S.theme_id;
      c.classList.toggle("active", on);
      const b = $(`[data-active="${c.dataset.theme}"]`, c);
      if (b) { b.textContent = on ? "● ACTIVE" : "SELECT"; b.className = "badge " + (on ? "violet" : "muted"); }
    });
  }

  $("#theme-grid").addEventListener("click", async (e) => {
    const c = e.target.closest(".theme-card");
    if (!c) return;
    S.theme_id = c.dataset.theme;
    applyTheme(S.theme_id, S.theme_dim);
    await api.set_theme(S.theme_id, S.theme_dim);
  });

  /* ------------------------------------------------------------ window glass (Windows backdrop) */
  function fillSliders() {
    document.querySelectorAll("input[type=range].slider").forEach((el) => {
      const pct = ((el.value - el.min) / (el.max - el.min)) * 100;
      el.style.setProperty("--fill", pct + "%");
    });
  }
  document.addEventListener("input", (e) => { if (e.target.matches && e.target.matches("input[type=range].slider")) fillSliders(); });

  // Off on Home (sharp video). On other pages the native window gets the Windows backdrop, and the page
  // turns transparent only after the native side confirms it (no host = no glass, page stays opaque).
  function setWindowGlass(page) {
    const on = !!S.glass_on && page !== "home";
    const root = document.documentElement;
    if (!api || !api.set_window_glass) { root.classList.remove("win-glass"); return; }
    if (!on) { root.classList.remove("win-glass"); api.set_window_glass(false).catch(() => {}); return; }
    api.set_window_glass(true)
      .then((r) => root.classList.toggle("win-glass", !!(r && r.ok)))
      .catch(() => root.classList.remove("win-glass"));
  }
  function glassStatus(r) {
    if (!r) return;
    $("#st-glass-status").textContent = "Resolved: " + r.mode + " · Windows build " + r.build;
  }
  let glassSaveTimer = null;
  function saveGlass() {
    S.glass_mode = $("#st-glass-mode").value;
    S.glass_debug = $("#st-glass-debug").checked;
    document.body.classList.toggle("glass-debug", !!S.glass_debug);
    return api.set_glass(S.glass_on, S.glass_mode, 0.55, S.glass_debug).then(glassStatus).catch(() => {});
  }
  $("#st-glass").addEventListener("change", (e) => {
    S.glass_on = e.target.checked;
    setWindowGlass(document.body.dataset.page);
    saveGlass();
  });
  $("#st-glass-debug").addEventListener("change", () => saveGlass());
  $("#st-adaptive-header").addEventListener("change", () => {
    if (window.RSHeader) window.RSHeader.setOptions({ enabled: $("#st-adaptive-header").checked });
  });
  $("#st-hide-600").addEventListener("change", () => {
    if (window.RSHeader) window.RSHeader.setOptions({ hideAfter600: $("#st-hide-600").checked });
  });
  $("#st-quality").addEventListener("change", () => applyQuality($("#st-quality").value));
  $("#st-glass-mode").addEventListener("change", () => saveGlass());

  $("#dim").addEventListener("input", (e) => {
    const v = Number(e.target.value) / 100;
    S.theme_dim = v;
    $("#dim-val").textContent = e.target.value + "%";
    applyTheme(S.theme_id, v, true);
    clearTimeout(themeSaveTimer);
    themeSaveTimer = setTimeout(() => api.set_theme(S.theme_id, v), 250);
  });

  /* ------------------------------------------------------------ diagnose */
  function runDiagnosisQuiet() { if (api) api.run_diagnosis(); }

  function runDiagnosis() {
    $("#diag-status").textContent = "Scanning Windows & emulators...";
    footer("Running diagnostics...");
    api.run_diagnosis();
  }

  $("#btn-run").addEventListener("click", runDiagnosis);
  $("#btn-export").addEventListener("click", async () => {
    const lines = diagFindings.map((f) => `[${f.sev}] ${f.title}: ${f.detail}${f.fix ? "  [fix: " + f.fix + "]" : ""}`);
    const r = await api.export_text("render_smooth_report.txt", "Render Smooth " + S.version + " report\n\n" + lines.join("\n"));
    if (r && r.ok) toast("Report saved: " + r.path);
  });

  function renderDiag() {
    const issues = diagFindings.filter((f) => f.sev === "WARN" || f.sev === "BAD");
    const passed = diagFindings.filter((f) => f.sev === "OK");
    const total = Math.max(1, diagFindings.filter((f) => f.sev !== "INFO").length);
    const pct = Math.round(100 * (total - issues.length) / total);
    $("#health-pct").textContent = pct + "%";
    $("#ring").style.setProperty("--p", pct);
    $("#health-sub").textContent = issues.length ? issues.length + " item(s) need attention" : "No issues found";
    $("#diag-status").textContent = `${diagFindings.length} checks · ${issues.length} issue(s)`;
    const list = diagFilter === "issues" ? issues : diagFilter === "passed" ? passed : diagFindings;
    $("#findings").innerHTML = list.map((f, i) => {
      const cls = { OK: "ok", INFO: "info", WARN: "warn", BAD: "bad" }[f.sev] || "muted";
      const fixBtn = f.fix ? `<button class="btn sm primary" data-fix="${esc(f.fix)}">Apply fix</button>` : "";
      return `<div class="finding"><div><span class="badge ${cls}">${esc(f.sev)}</span></div>
        <div><div class="t">${esc(f.title)}</div><div class="d">${esc(f.detail)}</div></div><div>${fixBtn}</div></div>`;
    }).join("") || `<div class="finding"><div></div><div class="muted">Nothing in this filter.</div><div></div></div>`;
  }

  $$(".filters [data-filter]").forEach((b) => b.addEventListener("click", () => {
    diagFilter = b.dataset.filter;
    $$(".filters [data-filter]").forEach((x) => x.classList.toggle("active", x === b));
    renderDiag();
  }));

  $("#findings").addEventListener("click", (e) => {
    const b = e.target.closest("[data-fix]");
    if (b) requestFix(b.dataset.fix, false);
  });

  /* ------------------------------------------------------------ fixes */
  function renderFixes() {
    $("#fixes-list").innerHTML = S.fixes.map((f) => {
      const st = fixStatus[f.key];
      const applied = !!(st && st[0]);
      const isBusy = busy.has(f.key);
      const badge = isBusy ? "⚡ WORKING…" : st ? (applied ? "● " : "○ ") + st[1] : "CHECKING…";
      const tone = isBusy ? "violet" : st ? st[2] : "muted";
      return `<div class="fix-row">
        <label><input type="checkbox" data-fixkey="${esc(f.key)}" ${applied ? "checked" : ""} ${isBusy ? "disabled" : ""}></label>
        <div><div class="t">${esc(f.label)}</div><div class="d">${esc(f.desc)}</div></div>
        <span class="badge ${esc(tone)}">${esc(badge)}</span></div>`;
    }).join("");
  }

  $("#fixes-list").addEventListener("change", (e) => {
    const cb = e.target;
    if (!cb.dataset.fixkey) return;
    requestFix(cb.dataset.fixkey, !cb.checked);
  });

  async function requestFix(key, undo) {
    if (busy.has(key)) return;
    if (!undo && key === "hyperv") {
      const ok = window.confirm("Turning off the hypervisor breaks WSL2, Docker Desktop and Windows Sandbox until you undo it, and needs a Windows restart. Continue?");
      await api.confirm_hyperv(ok);
      if (!ok) { syncFixes(); return; }
    }
    busy.add(key);
    renderFixes();
    footer((undo ? "Undoing " : "Applying ") + key + "...");
    api.apply_fixes([key], undo);
  }

  $("#btn-undo-all").addEventListener("click", undoAll);
  $("#st-undo").addEventListener("click", undoAll);
  async function undoAll() {
    if (!window.confirm("Undo every reversible fix applied by Render Smooth?")) return;
    S.fixes.forEach((f) => { if (f.reversible) busy.add(f.key); });
    renderFixes();
    api.undo_all_fixes();
  }

  function syncFixes() { if (api) api.sync_fix_status(); }

  /* ------------------------------------------------------------ live boost */
  function renderProfiles() {
    const boxes = S.profiles.map((p) => {
      const on = S.settings.profiles.includes(p);
      return `<label class="check"><input type="checkbox" data-prof="${esc(p)}" ${on ? "checked" : ""}>
        <span class="txt"><b>${esc(p)}</b><span>${p === "GameLoop" ? "GameLoop engines (aow_exe, AndroidEmulatorEx…)" : "MuMu Player engines (MuMuVMMHeadless, MuMuNxMain…)"}</span></span></label>`;
    }).join("");
    $("#lv-profiles").innerHTML = boxes;
    $("#lv-boost").checked = S.settings.boost;
    $("#lv-lower").checked = S.settings.lower;
    $("#st-auto").checked = S.settings.auto_boost;
    $("#st-boost").checked = S.settings.boost;
    $("#st-lower").checked = S.settings.lower;
    $("#st-extra").value = S.settings.extra || "";
  }

  function liveProfiles() { return $$("#lv-profiles [data-prof]").filter((c) => c.checked).map((c) => c.dataset.prof); }

  $("#btn-live").addEventListener("click", async () => {
    const want = !boostOn;
    const extra = S.settings.extra || "";
    footer(want ? "Starting Live Boost..." : "Stopping Live Boost...");
    const r = await api.set_boost(want, liveProfiles(), $("#lv-boost").checked, $("#lv-lower").checked, extra);
    setBoostUi(!!(r && r.on));
  });

  function setBoostUi(on) {
    boostOn = on;
    $("#btn-live").textContent = on ? "Stop Live Boost" : "Start Live Boost";
    $("#btn-live").className = "btn " + (on ? "danger" : "primary");
    $("#live-badge").textContent = on ? "● WORKING · ACTIVE" : "● STANDBY";
    $("#live-badge").className = "badge " + (on ? "ok" : "muted");
    $("#diag-boost").textContent = on ? "● ACTIVE" : "Standby";
  }

  $("#lv-boost").addEventListener("change", (e) => { S.settings.boost = e.target.checked; api.save_settings(S.settings.profiles, e.target.checked, $("#lv-lower").checked, S.settings.auto_boost, S.settings.extra); });
  $("#lv-lower").addEventListener("change", (e) => { S.settings.lower = e.target.checked; api.save_settings(S.settings.profiles, $("#lv-boost").checked, e.target.checked, S.settings.auto_boost, S.settings.extra); });

  function renderLive(st) {
    lastStats = st;
    $("#lv-cpu").textContent = fmt(st.total, 0) + "%";
    $("#lv-ram").textContent = fmt(st.ram, 0) + "%";
    $("#lv-ram-sub").textContent = `${fmt(st.ram_used_gb, 1)} / ${fmt(st.ram_total_gb, 1)} GB`;
    $("#lv-eng").textContent = fmt(st.eng_cpu, 0) + "%";
    $("#lv-hitch").textContent = st.hitches;
    $("#lv-worst").textContent = st.worst ? `worst ${fmt(st.worst, 0)} ms` : "";
    const counts = st.counts || {};
    const rows = Object.keys(counts).map((k) => `<tr><td class="mono">${esc(k)}</td><td class="r mono">${counts[k]}</td></tr>`).join("");
    $("#lv-table").innerHTML = rows || `<tr><td class="muted" colspan="2">${boostOn ? "No engine processes running yet." : "Start Live Boost to see running engines."}</td></tr>`;
  }

  /* ------------------------------------------------------------ fps / presentmon */
  function syncPm() {
    $("#pm-line").textContent = S.presentmon.ready ? (pmOn ? "PresentMon: capturing…" : "PresentMon ready (bundled Intel build).") : "PresentMon.exe not found.";
  }

  $("#btn-pm").addEventListener("click", async () => {
    const want = !pmOn;
    footer(want ? "Starting ETW capture..." : "Stopping capture...");
    const r = await api.set_monitor(want, $("#pm-target").value, S.settings.extra || "");
    if (r && r.error) toast(r.error);
    setPmUi(!!(r && r.on));
  });

  function setPmUi(on) {
    pmOn = on;
    $("#btn-pm").textContent = on ? "Stop Monitor" : "Start Monitor";
    $("#btn-pm").className = "btn " + (on ? "danger" : "primary");
    syncPm();
  }

  function renderPm(m) {
    lastFps = m.fps;
    $("#fps-live").textContent = fmt(m.fps, 0);
    $("#fps-low1").textContent = fmt(m.low1_fps, 0);
    $("#fps-p99").textContent = fmt(m.p99_ms, 1) + " ms";
    $("#fps-score").textContent = fmt(m.smooth_score, 0);
    $("#fps-jitter").textContent = fmt(m.jitter_ms, 2) + " ms";
    $("#fps-stutter").textContent = `${m.stutters || 0} (${fmt(m.stutter_pct, 1)}%)`;
    $("#fps-frames").textContent = (m.frames || 0).toLocaleString();
    $("#fps-mode").textContent = m.present_mode || "--";
    const labels = m.hist_labels || [], bins = m.hist_bins || [];
    const max = Math.max(1, ...bins);
    $("#hist").innerHTML = bins.map((b, i) => `<div title="${esc(labels[i] || "")}: ${b}" style="height:${Math.round(100 * b / max)}%"></div>`).join("");
    ftHist = m.history_ms || ftHist;
    const tail = ftHist.slice(-FT_RING.length);
    ftRingLen = tail.length;
    for (let i = 0; i < ftRingLen; i++) FT_RING[i] = tail[i];
    scheduleChart();
    $("#pm-line").textContent = m.active_target ? `Target: ${m.active_target}${m.active_pid ? " · PID " + m.active_pid : ""} · ${m.elapsed_s || 0}s` : "PresentMon: waiting for presents…";
  }

  function scheduleChart() {
    if (document.hidden || document.body.dataset.page !== "fps") return;
    chartDirty = true;
    if (!chartRaf) chartRaf = requestAnimationFrame(drawChart);
  }

  function drawChart() {
    chartRaf = 0;
    if (!chartDirty || document.hidden || document.body.dataset.page !== "fps") return;
    chartDirty = false;
    const c = $("#ft-chart");
    if (!c) return;
    const dpr = Math.min(1.5, window.devicePixelRatio || 1);
    const rect = c.getBoundingClientRect();
    const tw = Math.max(300, Math.round((rect.width || 640) * dpr));
    const th = Math.max(120, Math.round((rect.height || 180) * dpr));
    if (c.width !== tw || c.height !== th) { c.width = tw; c.height = th; }
    const ctx = c.getContext("2d");
    const w = c.width, h = c.height;
    ctx.clearRect(0, 0, w, h);
    ctx.strokeStyle = "rgba(53,41,82,.8)";
    ctx.lineWidth = 1;
    for (let i = 1; i < 4; i++) { ctx.beginPath(); ctx.moveTo(0, h * i / 4); ctx.lineTo(w, h * i / 4); ctx.stroke(); }
    if (ftRingLen < 2) return;
    let max = 20;
    for (let i = 0; i < ftRingLen; i++) if (FT_RING[i] > max) max = FT_RING[i];
    max *= 1.1;
    ctx.beginPath();
    for (let i = 0; i < ftRingLen; i++) {
      const x = (i / (ftRingLen - 1)) * w, y = h - (FT_RING[i] / max) * h;
      i ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
    }
    ctx.strokeStyle = "#38BDF8";
    ctx.lineWidth = 2 * dpr;
    ctx.stroke();
  }

  $("#btn-csv").addEventListener("click", async () => {
    const r = await api.export_text("frametime_export.csv", "frame_time_ms\n" + ftHist.map((v) => v.toFixed(3)).join("\n") + "\n");
    if (r && r.ok) toast("CSV saved: " + r.path);
  });

  /* ------------------------------------------------------------ log */
  function addLog(text, ts) {
    const box = $("#logbox");
    const line = document.createElement("div");
    line.innerHTML = `<span class="ts">${esc(ts)}</span>${esc(text)}`;
    box.appendChild(line);
    while (box.childElementCount > MAX_LOG_ROWS) box.removeChild(box.firstElementChild);
    box.scrollTop = box.scrollHeight;
    logCount++;
    renderLogCount();
  }
  function renderLogCount() { $("#log-count").textContent = logCount + " events"; }

  $("#btn-clear").addEventListener("click", () => { $("#logbox").innerHTML = ""; logCount = 0; renderLogCount(); });
  $("#btn-copy").addEventListener("click", () => {
    const txt = $("#logbox").innerText;
    const ta = document.createElement("textarea");
    ta.value = txt; document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); toast("Log copied."); } catch (e) { toast("Copy failed."); }
    ta.remove();
  });
  $("#btn-save").addEventListener("click", async () => {
    const r = await api.export_text("render_smooth_log.txt", $("#logbox").innerText + "\n");
    if (r && r.ok) toast("Log saved: " + r.path);
  });

  /* ------------------------------------------------------------ settings */
  function renderSettings() {
    const exes = S.settings.custom_exes || [];
    $("#st-exes").innerHTML = exes.length ? exes.map((p) => `<div class="exe-item"><span>${esc(p)}</span><span class="spacer"></span><button class="btn sm" data-rm="${esc(p)}">Remove</button></div>`).join("")
      : `<span class="muted">No custom executables. Auto-detected GameLoop &amp; MuMu exes are used automatically.</span>`;
  }

  $("#st-add").addEventListener("click", async () => {
    const r = await api.add_exe();
    if (r && r.error) toast(r.error);
    if (r && r.ok) { S.settings.custom_exes.push(r.path); renderSettings(); toast("Added: " + r.path); }
  });
  $("#st-exes").addEventListener("click", async (e) => {
    const b = e.target.closest("[data-rm]");
    if (!b) return;
    const r = await api.remove_exe(b.dataset.rm);
    if (r && r.ok) { S.settings.custom_exes = S.settings.custom_exes.filter((x) => x !== b.dataset.rm); renderSettings(); }
    else toast(r && r.error ? r.error : "Could not remove.");
  });
  $("#st-save").addEventListener("click", async () => {
    const profs = S.settings.profiles;
    const r = await api.save_settings(profs, $("#st-boost").checked, $("#st-lower").checked, $("#st-auto").checked, $("#st-extra").value);
    await saveGlass();
    S.settings.profiles = profs; S.settings.boost = $("#st-boost").checked; S.settings.lower = $("#st-lower").checked;
    S.settings.auto_boost = $("#st-auto").checked; S.settings.extra = $("#st-extra").value;
    $("#st-msg").textContent = r && r.ok ? "Saved." : "Could not save.";
    renderProfiles();
  });

  /* ------------------------------------------------------------ poll backend events */
  async function poll() {
    if (!api) return;
    let events = [];
    try { events = await api.poll(); } catch (e) { return; }
    events.forEach(handle);
  }

  function handle(ev) {
    switch (ev.type) {
      case "log": addLog(ev.text, ev.ts); break;
      case "diag":
        diagFindings = ev.findings.map((f) => ({ sev: f.sev, title: f.title, detail: f.detail, fix: f.fix || "" }));
        $("#emu-count").textContent = Object.values(ev.emulators || {}).reduce((a, b) => a + b, 0) || 0;
        renderDiag();
        footer("Diagnosis complete.");
        break;
      case "fix_status":
        fixStatus = ev.status || {};
        renderFixes();
        break;
      case "fix_done":
        busy.delete(ev.key);
        renderFixes();
        footer(ev.msg);
        addLog(ev.msg, new Date().toTimeString().slice(0, 8));
        break;
      case "fixes_done":
        busy.clear();
        renderFixes();
        footer("Fixes updated.");
        break;
      case "cache_cleared": footer("Shader cache cleared at " + ev.time + "."); break;
      case "live_stats": renderLive(ev.stats); break;
      case "booster": setBoostUi(false); break;
      case "pm_status": footer("PresentMon: " + ev.text); break;
      case "pm_error": setPmUi(false); toast(ev.text, 6000); break;
      case "pm_stats": setPmUi(true); renderPm(ev.stats); break;
      case "pm_idle": setPmUi(true); $("#pm-line").textContent = "Waiting for presents…"; break;
      default: break;
    }
  }

  let booted = false;
  function start() { if (booted) return; booted = true; boot(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
