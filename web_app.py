"""Render Smooth 3.1 — pywebview front end.

The UI is plain HTML/CSS/JS in web/ (Render Smooth 3.0 design tokens, Stitch layout).
All system work goes through rs_core (the same backend the Tk build used), exposed here
as the js_api object. A small loopback HTTP server serves web/ and assets/ so <video>
playback and seeking work the same in dev and inside the frozen exe.

Safety rules are unchanged: no DLL injection, no render hooks, no emulator memory/file
access, protected/anti-cheat processes are never touched, every registry/system change is
recorded in backup.json and can be undone.
"""
from __future__ import annotations

import datetime
import json
import os
import queue
import re
import sys
import threading
import traceback
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import rs_core as core

try:
    import webview  # pywebview
except Exception:  # pragma: no cover - allows headless tests
    webview = None


def _resource_root() -> Path:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(__file__).resolve().parent


WEB_DIR = _resource_root() / "web"
ASSETS_DIR = _resource_root() / "assets"


# ---------------------------------------------------------------- loopback media server
class _Handler(SimpleHTTPRequestHandler):
    """Serves only web/ (as /) and assets/ (as /assets/). Range requests are handled by
    SimpleHTTPRequestHandler's directory logic only for full files, so videos use the
    browser's progressive playback; looping restarts from the cached stream."""

    def log_message(self, fmt, *args):  # keep the console quiet
        pass

    # Only these file types are ever served; executables and source files never are.
    _ALLOWED_ASSET_EXT = {".mp4", ".png", ".jpg", ".jpeg", ".webp", ".ico"}
    _ALLOWED_WEB_EXT = {".html", ".css", ".js", ".woff2", ".png", ".svg"}

    def translate_path(self, path):
        from urllib.parse import unquote, urlparse
        p = unquote(urlparse(path).path)
        if p.startswith("/assets/"):
            root, rel, allowed = ASSETS_DIR, p[len("/assets/"):], self._ALLOWED_ASSET_EXT
        else:
            root, rel, allowed = WEB_DIR, (p.lstrip("/") or "index.html"), self._ALLOWED_WEB_EXT
        target = (root / rel).resolve()
        root_r = root.resolve()
        # Refuse anything that resolves outside its root (e.g. "..", symlinks) or has a non-media type.
        try:
            target.relative_to(root_r)
        except ValueError:
            return str(root_r / "__forbidden__")
        if target.suffix.lower() not in allowed:
            return str(root_r / "__forbidden__")
        return str(target)

    def send_head(self):
        if Path(self.translate_path(self.path)).name == "__forbidden__":
            self.send_error(404, "Not found")
            return None
        return super().send_head()


def start_media_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---------------------------------------------------------------- JS API
class Api:
    """Methods are callable from JS as window.pywebview.api.<name>(...)."""

    def __init__(self):
        self.q: "queue.Queue[tuple]" = queue.Queue()
        self.window = None
        self.booster = None
        self.pm_monitor = None
        self.detected_exes: list[str] = []
        self.emus: dict = {}
        self.findings: list = []
        self.fix_status_map: dict = {}
        self.last_cache_note = ""
        self._busy: set[str] = set()
        self.cfg = core.load_config()
        self.custom_exes = [e for e in self.cfg.get("custom_exes", []) if isinstance(e, str)]
        self.theme_id = self.cfg.get("theme_id", core.DEFAULT_THEME)
        if self.theme_id not in core.THEME_BY_ID:
            self.theme_id = core.DEFAULT_THEME
        try:
            self.theme_dim = max(0.0, min(0.85, float(self.cfg.get("theme_dim", core.DEFAULT_THEME_DIM))))
        except (TypeError, ValueError):
            self.theme_dim = core.DEFAULT_THEME_DIM
        self.last_cache_note = self.cfg.get("last_cache_clear", "")
        self.pm_path, self.pm_is_bundled = core.find_presentmon(self.cfg.get("presentmon_path", ""))

    # ---- plumbing
    def _log(self, msg):
        self.q.put(("log", msg))

    def _save(self):
        core.save_config({
            "profiles": self.cfg.get("profiles", list(core.PROFILES)),
            "boost": bool(self.cfg.get("boost", True)),
            "lower": bool(self.cfg.get("lower", False)),
            "auto_boost": bool(self.cfg.get("auto_boost", False)),
            "extra": self.cfg.get("extra", ""),
            "custom_exes": list(self.custom_exes),
            "presentmon_path": str(self.pm_path) if (self.pm_path and not self.pm_is_bundled) else "",
            "last_cache_clear": self.last_cache_note,
            "theme_id": self.theme_id,
            "theme_dim": round(self.theme_dim, 2),
        })

    def _targets(self):
        seen, out = set(), []
        for e in list(self.detected_exes) + list(self.custom_exes):
            if e.lower() not in seen:
                seen.add(e.lower())
                out.append(e)
        return out

    # ---- bootstrap / state
    def bootstrap(self):
        themes = []
        for t in core.THEMES:
            themes.append({
                "id": t["id"], "name": t["name"], "kind": t["kind"],
                "preview": "/assets/" + t["preview"],
                "video": ("/assets/" + t["src"]) if t["kind"] == "video" else None,
                "image": ("/assets/" + t["src"]) if t["kind"] == "png" else None,
            })
        return {
            "app": core.APP, "version": core.VERSION, "dev": core.DEV, "handle": core.HANDLE_TAG,
            "is_win": core.IS_WIN, "is_admin": core.is_admin() if core.IS_WIN else False,
            "themes": themes, "theme_id": self.theme_id, "theme_dim": self.theme_dim,
            "profiles": list(core.PROFILES),
            "settings": {
                "profiles": self.cfg.get("profiles", list(core.PROFILES)),
                "boost": bool(self.cfg.get("boost", True)),
                "lower": bool(self.cfg.get("lower", False)),
                "auto_boost": bool(self.cfg.get("auto_boost", False)),
                "extra": self.cfg.get("extra", ""),
                "custom_exes": list(self.custom_exes),
            },
            "presentmon": {"ready": bool(self.pm_path), "bundled": bool(self.pm_is_bundled),
                           "path": str(self.pm_path or "")},
            "fixes": [{"key": k, "label": v[0], "desc": v[1], "reversible": bool(v[3])}
                      for k, v in core.FIXES.items()],
            "safety": "SAFE BY DESIGN · No DLL injection · No render hooks · No emulator memory/file edits · Anti-cheat protected · All fixes reversible",
        }

    def poll(self):
        """Drain backend events for the UI (called ~3x/second)."""
        out = []
        while True:
            try:
                item = self.q.get_nowait()
            except queue.Empty:
                break
            kind = item[0]
            if kind == "log":
                out.append({"type": "log", "text": str(item[1]), "ts": datetime.datetime.now().strftime("%H:%M:%S")})
            elif kind == "diag":
                out.append({"type": "diag", "findings": item[1], "emulators": {k: len(v) for k, v in item[2].items()}})
            elif kind == "fix_status":
                out.append({"type": "fix_status", "status": item[1]})
            elif kind == "fix_one_done":
                _, key, undo, msg, res = item
                self._busy.discard(key)
                out.append({"type": "fix_done", "key": key, "undo": bool(undo), "msg": msg, "res": str(res)})
            elif kind == "fixes_done":
                out.append({"type": "fixes_done"})
            elif kind == "cache_cleared":
                self.last_cache_note = item[1]
                self._save()
                out.append({"type": "cache_cleared", "time": item[1]})
            elif kind == "stats":
                out.append({"type": "live_stats", "stats": item[1]})
            elif kind == "booster_stopped":
                self.booster = None
                out.append({"type": "booster", "on": False})
            elif kind == "pm_status":
                out.append({"type": "pm_status", "state": item[1], "text": item[2]})
            elif kind == "pm_error":
                self.pm_monitor = None
                out.append({"type": "pm_error", "text": item[1]})
            elif kind == "pm_stats":
                out.append({"type": "pm_stats", "stats": item[1]})
            elif kind == "pm_idle":
                out.append({"type": "pm_idle", "data": item[1]})
            elif kind == "scan_done":
                out.append({"type": "scan", "known": item[1], "candidates": item[2]})
        return out

    # ---- diagnose & fixes
    def run_diagnosis(self):
        self._log("Scanning Windows & emulators...")
        pm = str(self.pm_path) if self.pm_path else ""
        exes_custom = list(self.custom_exes)

        def work():
            try:
                findings, emus = core.diagnose(exes_custom, pm)
                self.findings = findings
                self.emus = emus
                self.detected_exes = [e for v in emus.values() for e in v]
                self.q.put(("diag", findings, emus))
                st = core.check_all_fixes_status(exes_custom + self.detected_exes, self.last_cache_note)
                self.fix_status_map = st
                self.q.put(("fix_status", st))
            except Exception:
                self._log("Diagnosis failed: " + traceback.format_exc(limit=2))
        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    def sync_fix_status(self):
        exes = self._targets()
        cache = self.last_cache_note

        def work():
            st = core.check_all_fixes_status(exes, cache)
            self.fix_status_map = st
            self.q.put(("fix_status", st))
        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    def apply_fixes(self, keys, undo=False):
        keys = [k for k in (keys or []) if k in core.FIXES and k not in self._busy]
        if not keys:
            return {"started": False}
        if not undo and "hyperv" in keys and not self.hyperv_confirmed:
            # Turning the hypervisor off breaks WSL2/Sandbox: the UI must confirm first.
            keys = [k for k in keys if k != "hyperv"]
            self._log("Hyper-V change skipped: confirmation required.")
            if not keys:
                return {"started": False}
        self.hyperv_confirmed = False
        exes = self._targets()
        for k in keys:
            self._busy.add(k)
        self._log(f"{'Undoing' if undo else 'Applying'} {len(keys)} fix(es)...")

        def work():
            for k in keys:
                label, _d, fn, _b, _p = core.FIXES[k]
                try:
                    res = fn(exes, undo=undo)
                except Exception as e:
                    res = f"error: {e}"
                if k == "cache" and not undo and "error" not in str(res).lower():
                    self.q.put(("cache_cleared", datetime.datetime.now().strftime("%H:%M")))
                self.q.put(("fix_one_done", k, undo, f"{'UNDO' if undo else 'FIX'} · {label}: {res}", res))
            self.q.put(("fixes_done",))
            self.sync_fix_status()
        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    hyperv_confirmed = False

    def confirm_hyperv(self, ok):
        """UI calls this after the user accepts the WSL2/Sandbox warning."""
        self.hyperv_confirmed = bool(ok)
        return True

    def undo_all_fixes(self):
        reversible = [k for k, v in core.FIXES.items() if v[3] is not None]
        return self.apply_fixes(reversible, undo=True)

    # ---- exes
    def add_exe(self):
        if not self.window:
            return {"ok": False}
        picked = self.window.create_file_dialog(webview.FileDialog.OPEN, file_types=("Executables (*.exe)",)) if webview else None
        if not picked:
            return {"ok": False}
        p = os.path.normpath(picked[0])
        name = Path(p).name
        if core.is_protected(name):
            return {"ok": False, "error": "Protected / anti-cheat executables cannot be added."}
        if p.lower() not in {e.lower() for e in self._targets()}:
            self.custom_exes.append(p)
            self._save()
            self._log(f"Added executable: {p}")
            self.run_diagnosis()
        return {"ok": True, "path": p}

    def remove_exe(self, path):
        before = len(self.custom_exes)
        self.custom_exes = [e for e in self.custom_exes if e.lower() != str(path).lower()]
        if len(self.custom_exes) != before:
            self._save()
            self._log(f"Removed executable: {path}")
            return {"ok": True}
        return {"ok": False, "error": "Only custom-added executables can be removed."}

    # ---- settings
    def save_settings(self, profiles, boost, lower, auto_boost, extra):
        self.cfg["profiles"] = [p for p in profiles if p in core.PROFILES]
        self.cfg["boost"] = bool(boost)
        self.cfg["lower"] = bool(lower)
        self.cfg["auto_boost"] = bool(auto_boost)
        self.cfg["extra"] = str(extra or "")
        self._save()
        return {"ok": True}

    def set_theme(self, theme_id, dim):
        if theme_id in core.THEME_BY_ID:
            self.theme_id = theme_id
        try:
            self.theme_dim = max(0.0, min(0.85, float(dim)))
        except (TypeError, ValueError):
            pass
        self._save()
        return {"theme_id": self.theme_id, "theme_dim": self.theme_dim}

    # ---- live boost
    def set_boost(self, on, profiles=None, boost=True, lower=False, extra=""):
        if not on:
            if self.booster:
                self.booster.stop_ev.set()
                self._log("Stopping Live Boost...")
            return {"on": False}
        if self.booster:
            return {"on": True}
        profs = [p for p in (profiles or []) if p in core.PROFILES]
        if not profs and not str(extra).strip():
            self._log("Live Boost: no emulator selected (enable GameLoop, MuMu Player, or add extra process names).")
        self.booster = core.Booster(self.q, {
            "profiles": profs, "boost": bool(boost), "lower": bool(lower),
            "extra": str(extra or "").split(","),
        })
        self.booster.start()
        return {"on": True}

    # ---- presentmon
    def set_monitor(self, on, target="auto_fallback", extra=""):
        if not on:
            if self.pm_monitor:
                self.pm_monitor.stop()
                self.pm_monitor = None
            return {"on": False}
        if self.pm_monitor:
            return {"on": True}
        if not self.pm_path:
            return {"on": False, "error": "PresentMon not found."}
        label = {"all": "All visible presents",
                 "auto": "GameLoop / MuMu engines only",
                 "auto_fallback": "Auto (GameLoop / MuMu + desktop fallback)"}.get(target, "Auto (GameLoop / MuMu + desktop fallback)")
        self.pm_monitor = core.PresentMonMonitor(self.q, {
            "exe_path": str(self.pm_path),
            "target_mode": target if target in ("all", "auto", "auto_fallback") else "auto_fallback",
            "target_label": label,
            "profiles": list(self.cfg.get("profiles", list(core.PROFILES))),
            "extra": {n.strip().lower() for n in str(extra or "").split(",") if n.strip()},
        })
        self.pm_monitor.start()
        return {"on": True}

    def scan_procs(self):
        def work():
            known, cand = [], []
            for p in core.psutil.process_iter(["name", "pid", "memory_info"]) if core.psutil else []:
                try:
                    n = (p.info["name"] or "").lower()
                    if not n or core.is_protected(n):
                        continue
                    c = core.classify(n, ())
                    rss = p.info["memory_info"].rss / (1024 ** 2) if p.info["memory_info"] else 0
                    if c:
                        known.append(f"{n} [pid {p.info['pid']} · {c[0]}/{c[1]}]")
                    elif re.search(r"(mumu|nemu|emulator|vmm|headless|aow|nx)", n) or rss > 1500:
                        cand.append(f"{n} [pid {p.info['pid']} · {rss:,.0f} MB]")
                except Exception:
                    pass
            self.q.put(("scan_done", sorted(set(known)), sorted(set(cand))))
        threading.Thread(target=work, daemon=True).start()
        return {"started": True}

    # ---- exports
    def export_text(self, suggested, text):
        if not self.window or not webview:
            return {"ok": False}
        path = self.window.create_file_dialog(webview.FileDialog.SAVE, save_filename=suggested)
        if not path:
            return {"ok": False}
        Path(path if isinstance(path, str) else path[0]).write_text(text, encoding="utf-8")
        return {"ok": True, "path": str(path)}

    def open_telegram(self):
        import webbrowser
        webbrowser.open(core.TELEGRAM_URL)
        return True

    def clear_cache_note(self):
        self.last_cache_note = ""
        self._save()
        return True


def _start_ui(api: Api):
    server, base = start_media_server()
    url = f"{base}/index.html"
    window = webview.create_window(
        f"{core.APP} {core.VERSION}", url,
        js_api=api, width=1280, height=860, min_size=(1040, 720),
    )
    api.window = window
    icon = core.asset("logo.ico")
    webview.start(gui=None, debug=False, icon=str(icon) if icon.is_file() else None)


def main():
    try:
        core._enable_windows_dpi_awareness()
        core._set_windows_app_identity()
        if core.psutil is None:
            raise RuntimeError("The 'psutil' package is missing.")
        if webview is None:
            raise RuntimeError("The 'pywebview' package is missing.")
        _start_ui(Api())
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        path = core._crash_log(details)
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                0, f"{core.APP} could not start.\n\n{details[-700:]}\n\nFull details: {path}", core.APP, 0x10)
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
