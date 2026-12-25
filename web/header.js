(function () {
  "use strict";
  const STATES = { EXPANDED: "expanded", ISLAND: "island", HIDDEN: "hidden", PINNED: "pinned" };
  let state = STATES.EXPANDED;
  let enabled = true;
  let hideAfter600 = true;
  let scrollEl = null, topbar = null, hotzone = null, hotBtn = null, islandBtn = null, secLabel = null, fpsLabel = null;
  let lastY = 0, deltaAcc = 0, deltaStart = 0;
  let rafId = 0, idleTimer = 0, upTimer = 0, hoverTimer = 0, leaveTimer = 0, fpsTimer = 0, watchdogTimer = 0;
  let lastFrameAt = 0, starvedWarned = false;
  let touchStartY = 0;
  let spyObs = null;
  let getFpsFn = () => null;
  let onScrollExtra = null;
  let initialized = false;
  const counters = { listeners: 0, observers: 0, frames: 0, starved: 0 };

  function reducedMotion() {
    return !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function applyState(next) {
    if (!enabled && next !== STATES.EXPANDED) next = STATES.EXPANDED;
    if (state === next) return;
    state = next;
    topbar.classList.add("is-transitioning");
    topbar.classList.remove("state-expanded", "state-island", "state-hidden", "state-pinned", "is-hidden-settled");
    topbar.classList.add("state-" + next);
    if (islandBtn) islandBtn.setAttribute("aria-expanded", String(next === STATES.EXPANDED || next === STATES.PINNED));
    if (hotzone) hotzone.classList.toggle("active", next === STATES.HIDDEN || next === STATES.ISLAND);
    if (next === STATES.HIDDEN && reducedMotion()) {
      topbar.classList.add("is-hidden-settled");
    }
    updateFpsLoop();
  }

  function updateFpsLoop() {
    clearInterval(fpsTimer);
    if (state === STATES.ISLAND && !document.hidden) {
      const tick = () => {
        const v = getFpsFn();
        if (fpsLabel) fpsLabel.textContent = v != null && isFinite(v) && v > 0 ? Math.round(v) + " FPS" : "-- FPS";
      };
      tick();
      fpsTimer = setInterval(tick, 1000);
    }
  }

  function scheduleIdleHide() {
    clearTimeout(idleTimer);
    if (!enabled || !hideAfter600 || state === STATES.PINNED) return;
    const y = scrollEl ? scrollEl.scrollTop : 0;
    if (y > 600 && (state === STATES.ISLAND || state === STATES.EXPANDED)) {
      idleTimer = setTimeout(() => {
        if (state === STATES.ISLAND && (scrollEl ? scrollEl.scrollTop : 0) > 600) applyState(STATES.HIDDEN);
      }, 700);
    }
  }

  function onScrollFrame() {
    rafId = 0;
    lastFrameAt = performance.now();
    starvedWarned = false;
    counters.frames++;
    const y = scrollEl ? scrollEl.scrollTop : 0;
    const maxScroll = scrollEl ? Math.max(1, scrollEl.scrollHeight - scrollEl.clientHeight) : 1;
    const p = Math.max(0, Math.min(1, y / maxScroll));
    topbar.style.setProperty("--scroll-p", p.toFixed(4));
    if (onScrollExtra) onScrollExtra(y, p);

    if (!enabled || state === STATES.PINNED) { lastY = y; return; }
    const now = performance.now();
    const dy = y - lastY;
    lastY = y;

    if (y < 80) {
      clearTimeout(idleTimer);
      clearTimeout(upTimer);
      applyState(STATES.EXPANDED);
      return;
    }

    if (dy > 0) {
      if (now - deltaStart > 150) { deltaAcc = 0; deltaStart = now; }
      deltaAcc += dy;
      clearTimeout(upTimer);
      if (deltaAcc > 24 && y > 140 && state === STATES.EXPANDED) {
        applyState(STATES.ISLAND);
      }
      scheduleIdleHide();
    } else if (dy < -16) {
      deltaAcc = 0;
      clearTimeout(idleTimer);
      if (state === STATES.HIDDEN) applyState(STATES.ISLAND);
      clearTimeout(upTimer);
      upTimer = setTimeout(() => {
        if (state === STATES.ISLAND) applyState(STATES.EXPANDED);
      }, 250);
    }
  }

  function ensureLoop() {
    if (!rafId) rafId = requestAnimationFrame(onScrollFrame);
  }

  function scheduleWithWatchdog() {
    const tReq = performance.now();
    ensureLoop();
    clearTimeout(watchdogTimer);
    watchdogTimer = setTimeout(() => {
      if (lastFrameAt < tReq) {
        if (!starvedWarned) {
          starvedWarned = true;
          counters.starved++;
          console.warn("[RSHeader] loop-starved; forcing resync");
        }
        rafId = 0;
        onScrollFrame();
      }
    }, 100);
  }

  function resyncFromScroll() {
    if (!scrollEl) return;
    lastY = scrollEl.scrollTop;
    ensureLoop();
    if (lastY < 80 && state !== STATES.PINNED) applyState(STATES.EXPANDED);
    else if (lastY > 140 && state === STATES.EXPANDED && enabled && state !== STATES.PINNED) applyState(STATES.ISLAND);
    scheduleIdleHide();
  }

  function observeActiveSections() {
    if (!("IntersectionObserver" in window) || !scrollEl) return;
    if (spyObs) spyObs.disconnect();
    else counters.observers++;
    spyObs = new IntersectionObserver((entries) => {
      for (const e of entries) {
        if (e.isIntersecting && secLabel) {
          const title = e.target.getAttribute("data-section") || e.target.textContent.trim();
          if (title) secLabel.textContent = title.slice(0, 28);
        }
      }
    }, { root: scrollEl, rootMargin: "-15% 0px -70% 0px", threshold: 0 });
    const activePage = document.querySelector(".page.active") || document;
    activePage.querySelectorAll(".page-head h1, .card[data-section]").forEach((el) => spyObs.observe(el));
  }

  window.RSHeader = {
    init(opts) {
      if (initialized) return;
      initialized = true;
      scrollEl = document.getElementById("main");
      topbar = document.getElementById("topbar");
      hotzone = document.getElementById("header-hotzone");
      hotBtn = document.getElementById("hotzone-btn");
      islandBtn = document.getElementById("island-btn");
      secLabel = document.getElementById("island-section");
      fpsLabel = document.getElementById("island-fps-val");
      if (opts && opts.getFps) getFpsFn = opts.getFps;
      if (opts && opts.onScroll) onScrollExtra = opts.onScroll;
      if (!topbar || !scrollEl) return;

      topbar.addEventListener("transitionend", () => {
        topbar.classList.remove("is-transitioning");
        if (state === STATES.HIDDEN) topbar.classList.add("is-hidden-settled");
      });

      // Single passive scroll + wheel listeners (self-scheduling, never gated on document.hasFocus).
      scrollEl.addEventListener("scroll", scheduleWithWatchdog, { passive: true });
      scrollEl.addEventListener("wheel", (e) => {
        if (e.deltaY < 0 && scrollEl.scrollTop <= 5 && state !== STATES.EXPANDED && state !== STATES.PINNED) {
          applyState(STATES.EXPANDED);
        }
        scheduleWithWatchdog();
      }, { passive: true });
      counters.listeners += 2;

      if (islandBtn) islandBtn.addEventListener("click", () => applyState(STATES.EXPANDED));
      if (hotBtn) hotBtn.addEventListener("click", () => applyState(state === STATES.ISLAND ? STATES.EXPANDED : STATES.ISLAND));
      if (hotzone) {
        hotzone.addEventListener("pointerenter", () => {
          ensureLoop();
          if (state === STATES.HIDDEN) applyState(STATES.ISLAND);
        });
      }
      topbar.addEventListener("pointerenter", () => {
        clearTimeout(leaveTimer);
        if (state === STATES.ISLAND) {
          clearTimeout(hoverTimer);
          hoverTimer = setTimeout(() => applyState(STATES.EXPANDED), 120);
        }
      });
      topbar.addEventListener("pointerleave", () => {
        clearTimeout(hoverTimer);
        if (!enabled || state === STATES.PINNED) return;
        const y = scrollEl.scrollTop;
        if (y > 140) {
          leaveTimer = setTimeout(() => {
            if (scrollEl.scrollTop > 600 && hideAfter600) applyState(STATES.HIDDEN);
            else if (scrollEl.scrollTop > 140) applyState(STATES.ISLAND);
          }, 1200);
        }
      });

      topbar.addEventListener("focusin", () => applyState(STATES.PINNED));
      topbar.addEventListener("focusout", (e) => {
        if (!topbar.contains(e.relatedTarget)) {
          applyState(scrollEl.scrollTop > 140 && enabled ? STATES.ISLAND : STATES.EXPANDED);
          scheduleIdleHide();
        }
      });

      scrollEl.addEventListener("touchstart", (e) => {
        if (e.touches && e.touches[0]) touchStartY = e.touches[0].clientY;
      }, { passive: true });
      scrollEl.addEventListener("touchmove", (e) => {
        if (e.touches && e.touches[0] && scrollEl.scrollTop <= 5 && (e.touches[0].clientY - touchStartY) > 30) {
          applyState(STATES.EXPANDED);
        }
      }, { passive: true });

      // All resume paths: visibilitychange, window focus, pageshow.
      document.addEventListener("visibilitychange", () => {
        updateFpsLoop();
        if (!document.hidden) resyncFromScroll();
      });
      window.addEventListener("focus", resyncFromScroll);
      window.addEventListener("pageshow", resyncFromScroll);
      observeActiveSections();
    },
    onPageChange(name) {
      if (secLabel && name) secLabel.textContent = name;
      observeActiveSections();
      resyncFromScroll();
    },
    setOptions(o) {
      if (o.enabled != null) enabled = !!o.enabled;
      if (o.hideAfter600 != null) hideAfter600 = !!o.hideAfter600;
      if (!enabled) applyState(STATES.EXPANDED);
    },
    setSection(name) { this.onPageChange(name); },
    pin(on) { applyState(on ? STATES.PINNED : STATES.EXPANDED); },
    getState() { return state; },
    getCounters() { return Object.assign({}, counters); }
  };
})();
