"""Render Smooth 3.1 — Edge app-window front end.

The UI is plain HTML/CSS/JS in web/ (Render Smooth 3.0 design tokens, Stitch layout), shown in
a native window hosted with WebView2 (the WebView2 Runtime, not the Edge browser, is all that is needed). System work goes through rs_core; the page
calls it through a loopback HTTP JSON bridge (POST /rpc/<method>, allowlisted in RPC_METHODS).
A loopback server serves web/ and assets/ so <video> playback works the same in dev and in the exe.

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
import time
import traceback
from functools import partial
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path

import rs_core as core
from glass import (GLASS_DEFAULT_ALPHA, GLASS_DEFAULT_MODE, GLASS_DEFAULT_TINT, GLASS_MODES, WindowGlass, glass_build, glass_resolve)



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

    protocol_version = "HTTP/1.1"
    _GZIP_EXT = {".html", ".css", ".js"}

    def send_head(self):
        import gzip as _gzip
        import io as _io
        path_str = self.translate_path(self.path)
        p = Path(path_str)
        if p.name == "__forbidden__" or not p.is_file():
            self.send_error(404, "Not found")
            return None
        st = p.stat()
        etag = f'W/"{st.st_mtime_ns}-{st.st_size}"'
        if self.headers.get("If-None-Match") == etag:
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return None
        ctype = self.guess_type(path_str)
        raw = p.read_bytes()
        use_gzip = p.suffix.lower() in self._GZIP_EXT and "gzip" in (self.headers.get("Accept-Encoding") or "")
        body = _gzip.compress(raw, compresslevel=5) if use_gzip else raw
        self.send_response(200)
        self.send_header("Content-type", ctype)
        self.send_header("ETag", etag)
        self.send_header("Cache-Control", "no-cache" if p.name == "index.html" else "public, max-age=31536000, immutable")
        if use_gzip:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return _io.BytesIO(body)


def start_media_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---------------------------------------------------------------- JS API
class Api:
    """Methods the page calls through the RPC bridge (see RPC_METHODS)."""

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
        self.glass_on = bool(self.cfg.get("glass_on", True))
        self.glass_debug = bool(self.cfg.get("glass_debug", False))
        self.glass_mode = self.cfg.get("glass_mode", GLASS_DEFAULT_MODE)
        if self.glass_mode not in GLASS_MODES:
            self.glass_mode = GLASS_DEFAULT_MODE
        try:
            self.glass_alpha = max(0.0, min(1.0, float(self.cfg.get("glass_alpha", GLASS_DEFAULT_ALPHA))))
        except (TypeError, ValueError):
            self.glass_alpha = GLASS_DEFAULT_ALPHA
        self._glass_logged = None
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
            "glass_on": bool(self.glass_on),
            "glass_debug": bool(self.glass_debug),
            "glass_mode": self.glass_mode,
            "glass_alpha": round(self.glass_alpha, 2),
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
                "id": t["id"], "name": t["name"], "kind": t["kind"], "bg": t["bg"],
                "preview": "/assets/" + t["preview"],
                "video": ("/assets/" + t["src"]) if t["kind"] == "video" else None,
                "image": ("/assets/" + t["src"]) if t["kind"] == "png" else None,
            })
        build = glass_build()
        return {
            "app": core.APP, "version": core.VERSION, "dev": core.DEV, "handle": core.HANDLE_TAG,
            "is_win": core.IS_WIN, "is_admin": core.is_admin() if core.IS_WIN else False,
            "themes": themes, "theme_id": self.theme_id, "theme_dim": self.theme_dim,
            "glass_on": bool(self.glass_on), "glass_debug": bool(self.glass_debug),
            "glass_mode": self.glass_mode, "glass_alpha": round(self.glass_alpha, 2),
            "glass_resolved": glass_resolve(self.glass_mode, build) if self.glass_on else "off", "glass_build": build,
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

    def client_log(self, text):
        """The page reports long tasks here so stalls can be seen in webview2.log."""
        _wv2_log("page: " + str(text)[:300])
        return True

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
        picked = _ask_open_exe()
        if not picked:
            return {"ok": False}
        p = os.path.normpath(picked)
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

    def set_window_glass(self, on):
        """Page-level switch from the UI: glass on pages other than Home. Applies on the UI thread."""
        if _GLASS_POST is None:
            return {"ok": False}
        _GLASS_REQ.update({"mode": self.glass_mode, "alpha": self.glass_alpha})
        _GLASS_POST(bool(on) and self.glass_on)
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

    def set_glass(self, on, mode="auto", alpha=0.55, debug=None):
        """Settings: glass on/off, mode (auto, acrylic-system, acrylic, off), tint alpha 0..1, debug."""
        self.glass_on = bool(on)
        if debug is not None:
            self.glass_debug = bool(debug)
        self.glass_mode = mode if mode in GLASS_MODES else GLASS_DEFAULT_MODE
        try:
            self.glass_alpha = max(0.0, min(1.0, float(alpha)))
        except (TypeError, ValueError):
            pass
        self._save()
        build = glass_build()
        resolved = glass_resolve(self.glass_mode, build) if self.glass_on else "off"
        key = (resolved, self.glass_mode, round(self.glass_alpha, 2))
        if key != self._glass_logged:
            self._glass_logged = key
            self._log(f"Window glass: {resolved} (setting {self.glass_mode}, tint {self.glass_alpha:.2f}, "
                      f"Windows build {build})")
        _GLASS_REQ.update({"mode": self.glass_mode, "alpha": self.glass_alpha})
        if _GLASS_POST is not None:
            _GLASS_POST(self.glass_on)
        return {"glass_on": self.glass_on, "mode": resolved, "build": build}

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
        path = _ask_save_path(suggested)
        if not path:
            return {"ok": False}
        Path(path).write_text(text, encoding="utf-8")
        return {"ok": True, "path": str(path)}

    def open_telegram(self):
        import webbrowser
        webbrowser.open(core.TELEGRAM_URL)
        return True

    def clear_cache_note(self):
        self.last_cache_note = ""
        self._save()
        return True


def _ask_open_exe():
    """Native Windows open-file dialog (tkinter is bundled with the app)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.askopenfilename(title="Select an emulator executable",
                                              filetypes=[("Executables", "*.exe")]) or ""
        finally:
            root.destroy()
    except Exception:
        return ""


def _ask_save_path(suggested):
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            return filedialog.asksaveasfilename(initialfile=suggested, defaultextension=Path(suggested).suffix,
                                                filetypes=[("Text / CSV", "*.txt *.csv"), ("All files", "*.*")]) or ""
        finally:
            root.destroy()
    except Exception:
        return ""


# Only these methods may be called from the page.
RPC_METHODS = {
    "bootstrap", "poll", "run_diagnosis", "sync_fix_status", "apply_fixes", "undo_all_fixes",
    "confirm_hyperv", "add_exe", "remove_exe", "save_settings", "set_theme", "set_glass", "set_window_glass",
    "set_boost", "set_monitor", "scan_procs", "export_text", "open_telegram", "clear_cache_note", "client_log",
}


def _make_rpc_handler(api: "Api"):
    import json as _json
    from http.server import BaseHTTPRequestHandler

    class RpcHandler(_Handler):
        def do_POST(self):
            import time as _time
            t0 = _time.perf_counter()
            try:
                self._handle_post()
            finally:
                elapsed = _time.perf_counter() - t0
                if elapsed > 0.2 and self.path.startswith("/rpc/") and self.path[5:] != "client_log":
                    _wv2_log(f"slow rpc {self.path[5:]}: {elapsed:.2f}s")

        def _handle_post(self):
            # Always read the body first so keep-alive connections stay in sync.
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(min(length, 1_000_000)) if length > 0 else b""
            name = self.path[len("/rpc/"):].split("?")[0] if self.path.startswith("/rpc/") else ""
            if name not in RPC_METHODS:
                self.send_error(404)
                return
            try:
                args = _json.loads(raw.decode("utf-8") or "{}").get("args", [])
                result = getattr(api, name)(*args)
                payload = _json.dumps({"ok": True, "result": result}, default=str).encode("utf-8")
                code = 200
            except Exception as e:  # keep the UI alive; report the error to the page
                payload = _json.dumps({"ok": False, "error": str(e)}).encode("utf-8")
                code = 500
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

    return RpcHandler


def _start_server(api: "Api"):
    handler = _make_rpc_handler(api)
    ThreadingHTTPServer.daemon_threads = True
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


# ---- Direct WebView2 host -------------------------------------------------------------------
# Hosts the page in a native window with Microsoft's WebView2Loader.dll and the WebView2 Runtime
# already installed with Windows 10/11 (no Edge browser window, no pythonnet, no .NET).
# COM calls go through vtable indices taken from WebView2.h (ICoreWebView2Environment,
# ICoreWebView2Controller, ICoreWebView2); completion handlers are small Python COM objects.

_WV2_WM_DESTROY = 0x0002
_WV2_WM_SIZE = 0x0005
_WV2_WM_ACTIVATE = 0x0006
_WV2_WM_SETFOCUS = 0x0007
_WV2_WM_CLOSE = 0x0010
_WV2_WM_SHOWWINDOW = 0x0018
_WV2_WM_SETICON = 0x0080
_WV2_WM_DPICHANGED = 0x02E0
_WV2_WS_OVERLAPPEDWINDOW = 0x00CF0000
_WV2_WINDOW_SIZE = (1280, 860)
_WM_APP_GLASS = 0x8000 + 7
_WM_APP_RESIZE = 0x8000 + 8
_GLASS_POST = None  # set by _host_webview2: post on/off to the UI thread (off = opaque Home)
_GLASS_REQ = {}     # mode and tint for the UI thread, written by Api before posting


def _ftype(ctypes_mod):
    """WINFUNCTYPE on Windows (stdcall); CFUNCTYPE elsewhere (identical calling convention on x64)."""
    return getattr(ctypes_mod, "WINFUNCTYPE", ctypes_mod.CFUNCTYPE)


_COM_PROTO_CACHE = {}


def _com_call(ptr, index, restype, argtypes, *args):
    """Call COM method `index` of the object at `ptr` (vtable slot index, IUnknown = 0..2), caching prototypes."""
    import ctypes
    key = (restype, tuple(argtypes))
    proto = _COM_PROTO_CACHE.get(key)
    if proto is None:
        proto = _ftype(ctypes)(restype, ctypes.c_void_p, *argtypes)
        _COM_PROTO_CACHE[key] = proto
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    fn = proto(vtbl[index])
    return fn(ptr, *args)


def _wv2_log(message):
    """Append a timestamped line to %APPDATA%\\RenderSmooth\\webview2.log (never raises)."""
    try:
        core.DATA_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(core.DATA_DIR / "webview2.log", "a", encoding="utf-8") as fh:
            fh.write(f"{stamp} {message}\n")
    except Exception:
        pass


def _com_object(invoke, argtypes, on_error):
    """Build a COM object implementing IUnknown + Invoke(argtypes...) for a WebView2 handler.

    `invoke(*args)` runs for each callback. Exceptions are reported through `on_error(text)`,
    never raised into native code. Returns (pointer_value, keep_alive).
    """
    import ctypes
    import traceback
    HRESULT = ctypes.c_long

    def _qi(this, riid, ppv):
        if ppv:
            ppv[0] = this
        return 0

    def _invoke(this, *args):
        try:
            invoke(*args)
        except BaseException:
            on_error(traceback.format_exc())
        return 0

    protos = [
        _ftype(ctypes)(HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))(_qi),
        _ftype(ctypes)(ctypes.c_ulong, ctypes.c_void_p)(lambda this: 2),
        _ftype(ctypes)(ctypes.c_ulong, ctypes.c_void_p)(lambda this: 1),
        _ftype(ctypes)(HRESULT, ctypes.c_void_p, *argtypes)(_invoke),
    ]
    vtbl = (ctypes.c_void_p * 4)(*[ctypes.cast(p, ctypes.c_void_p).value for p in protos])
    obj = (ctypes.c_void_p * 1)(ctypes.addressof(vtbl))
    return ctypes.addressof(obj), (protos, vtbl, obj)


def _dark_title_bar(hwnd):
    """Dark title bar via the Desktop Window Manager. Older Windows ignores unknown attributes."""
    import ctypes
    from ctypes import wintypes as wt
    try:
        dwm = ctypes.WinDLL("dwmapi")
    except OSError:
        return
    dwm.DwmSetWindowAttribute.argtypes = [wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD]
    dwm.DwmSetWindowAttribute.restype = ctypes.c_long

    def set_attr(attr, value):
        v = ctypes.c_int(value)
        return dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), ctypes.sizeof(v))

    set_attr(20, 1)           # DWMWA_USE_IMMERSIVE_DARK_MODE
    set_attr(35, 0x0D0B12)    # DWMWA_CAPTION_COLOR (Windows 11), COLORREF 0x00BBGGRR: same as the page background
    set_attr(36, 0xFFFFFF)    # DWMWA_TEXT_COLOR (Windows 11): white title text
    _wv2_log("title bar: dark mode and caption colour requested")


def _host_webview2(url, user_data_dir, title, icon_path, on_glass_log=None):
    """Open a native window that shows `url` in WebView2. Returns when the window is closed."""
    import ctypes
    import traceback
    from ctypes import wintypes as wt

    if os.name != "nt":
        raise RuntimeError("WebView2 is only available on Windows.")

    HRESULT = ctypes.c_long
    LRESULT = ctypes.c_ssize_t
    WNDPROC = _ftype(ctypes)(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

    class RECT(ctypes.Structure):
        _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                    ("right", ctypes.c_long), ("bottom", ctypes.c_long)]

    class MSG(ctypes.Structure):
        _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM),
                    ("lParam", wt.LPARAM), ("time", wt.DWORD), ("pt_x", ctypes.c_long),
                    ("pt_y", ctypes.c_long)]

    class WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", WNDPROC),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                    ("hbrBackground", wt.HANDLE), ("lpszMenuName", wt.LPCWSTR),
                    ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    ole32 = ctypes.WinDLL("ole32")
    loader_path = core.asset("WebView2Loader.dll")
    if not Path(loader_path).is_file():
        raise RuntimeError(f"WebView2Loader.dll is missing ({loader_path}).")
    loader = ctypes.WinDLL(str(loader_path))

    user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
    user32.RegisterClassExW.restype = wt.ATOM
    user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND,
                                       wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    user32.CreateWindowExW.restype = wt.HWND
    user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
    user32.DestroyWindow.argtypes = [wt.HWND]
    user32.PostQuitMessage.argtypes = [ctypes.c_int]
    user32.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
    user32.GetMessageW.argtypes = [ctypes.POINTER(MSG), wt.HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.LoadImageW.argtypes = [wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT]
    user32.LoadImageW.restype = wt.HANDLE
    user32.SendMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.SendMessageW.restype = LRESULT
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.SetTimer.argtypes = [wt.HWND, ctypes.c_size_t, wt.UINT, ctypes.c_void_p]
    user32.SetTimer.restype = ctypes.c_size_t
    user32.KillTimer.argtypes = [wt.HWND, ctypes.c_size_t]
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    gdi32.CreateSolidBrush.argtypes = [wt.DWORD]
    gdi32.CreateSolidBrush.restype = wt.HANDLE
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wt.HMODULE
    loader.CreateCoreWebView2EnvironmentWithOptions.argtypes = [
        wt.LPCWSTR, wt.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
    loader.CreateCoreWebView2EnvironmentWithOptions.restype = HRESULT

    ole32.CoInitializeEx(None, 0x2)  # COINIT_APARTMENTTHREADED: WebView2 needs an STA UI thread

    state = {"env": None, "ctrl": None, "webview": None, "error": None, "hwnd": None}
    keep = []  # keeps ctypes callbacks and handler objects alive
    _wv2_log(f"start: url={url} user_data={user_data_dir} loader={loader_path}")

    def fail(message):
        _wv2_log(f"error: {message}")
        if state["error"] is None:
            state["error"] = message
        if state["hwnd"]:
            user32.DestroyWindow(state["hwnd"])

    def on_callback_error(text):
        fail("WebView2 callback failed:\n" + text)

    def hr_text(hr):
        return f"0x{hr & 0xFFFFFFFF:08X}"

    rc_client = RECT()
    state["size_pending"] = False
    state["minimized"] = False
    _t0 = time.perf_counter()

    def _phase(name):
        _wv2_log(f"phase {name}: {(time.perf_counter() - _t0) * 1000:.1f}ms")

    def resize():
        state["size_pending"] = False
        if not state["ctrl"]:
            return
        user32.GetClientRect(state["hwnd"], ctypes.byref(rc_client))
        _com_call(state["ctrl"], 6, HRESULT, [RECT], rc_client)  # ICoreWebView2Controller::put_Bounds

    def on_navigation_completed(sender, args):
        ok, status = ctypes.c_int(0), ctypes.c_int(0)
        _com_call(args, 3, HRESULT, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(ok))
        _com_call(args, 4, HRESULT, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(status))
        _phase("first_paint" if not state.get("painted") else "nav_done")
        state["painted"] = True
        _wv2_log(f"navigation completed: success={ok.value} web_error_status={status.value}")

    nav_handler, nav_keep = _com_object(on_navigation_completed, [ctypes.c_void_p, ctypes.c_void_p],
                                        on_callback_error)
    keep.append(nav_keep)

    # IID_ICoreWebView2Controller2 {c979903e-d4ca-4228-92eb-47ee3fa96eab} in GUID byte order.
    # Written out as bytes: the packaged runtime does not include the 'uuid' standard module.
    ctrl2_iid = (ctypes.c_ubyte * 16)(0x3e, 0x90, 0x79, 0xc9, 0xca, 0xd4, 0x28, 0x42,
                                      0x92, 0xeb, 0x47, 0xee, 0x3f, 0xa9, 0x6e, 0xab)

    class _MARGINS(ctypes.Structure):
        _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]

    def apply_glass(on):
        """UI thread only. on: Windows backdrop + transparent WebView2 (pages other than Home).
        off: no backdrop, opaque page colour (Home). Every failure is logged and leaves the page opaque."""
        ctrl = state.get("ctrl")
        if not ctrl:
            return
        try:
            g = state.get("glass_obj")
            if g is None:
                g = WindowGlass(state["hwnd"], ctrl)
                state["glass_obj"] = g
            req = dict(_GLASS_REQ)
            g.set_tint(GLASS_DEFAULT_TINT, req.get("alpha", GLASS_DEFAULT_ALPHA))
            if on:
                resolved = g.apply(req.get("mode", GLASS_DEFAULT_MODE))
                hr_web = g.set_web_transparent(resolved != "off")
            else:
                resolved = g.disable()
                hr_web = g.set_web_transparent(False)
            state["glass_resolved"] = resolved
            hrs = ", ".join(f"{k}={hr_text(v)}" for k, v in g.last.items())
            msg = f"window glass: on={on} mode={req.get('mode', GLASS_DEFAULT_MODE)} resolved={resolved} build={g.build} web_bg={hr_text(hr_web)} ({hrs})"
            _wv2_log(msg)
            if on_glass_log is not None:
                on_glass_log(msg)
        except Exception:
            _wv2_log("window glass failed; page stays opaque:\n" + traceback.format_exc())
            try:
                state["glass_obj"].set_web_transparent(False)
            except Exception:
                pass

    def on_controller(hr, ctrl):
        _wv2_log(f"controller callback: hr={hr_text(hr)} ctrl={ctrl}")
        if hr < 0 or not ctrl:
            return fail(f"WebView2 could not create its window (HRESULT {hr_text(hr)}).")
        # The pointer is only valid during this call; keep our own reference (IUnknown::AddRef).
        _com_call(ctrl, 1, ctypes.c_ulong, [])
        state["ctrl"] = ctrl
        out = ctypes.c_void_p()
        _com_call(ctrl, 25, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(out))
        state["webview"] = out.value
        _wv2_log(f"webview: {out.value}")
        _phase("webview2_ctrl")
        # Release WebView2 settings: DevTools/context-menu/status/zoom off, built-in error page on.
        try:
            settings_ptr = ctypes.c_void_p()
            if _com_call(out.value, 3, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(settings_ptr)) >= 0 and settings_ptr.value:
                _com_call(settings_ptr.value, 10, HRESULT, [ctypes.c_int], 0)  # put_AreDevToolsEnabled
                _com_call(settings_ptr.value, 12, HRESULT, [ctypes.c_int], 1)  # put_IsBuiltInErrorPageEnabled
                _com_call(settings_ptr.value, 14, HRESULT, [ctypes.c_int], 0)  # put_AreDefaultContextMenusEnabled
                _com_call(settings_ptr.value, 18, HRESULT, [ctypes.c_int], 0)  # put_IsStatusBarEnabled
                _com_call(settings_ptr.value, 20, HRESULT, [ctypes.c_int], 0)  # put_IsZoomControlEnabled
                _com_call(settings_ptr.value, 2, ctypes.c_ulong, [])
        except Exception:
            pass
        # ICoreWebView2Controller3::put_ShouldDetectMonitorScaleChanges(TRUE)
        try:
            ctrl3_iid = (ctypes.c_ubyte * 16)(0x24, 0x47, 0x61, 0xf9, 0x2b, 0x5d, 0x1c, 0x4d,
                                              0xae, 0xf7, 0x73, 0xd6, 0x2b, 0x51, 0x54, 0x3b)
            ctrl3_ptr = ctypes.c_void_p()
            if _com_call(ctrl, 0, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                         ctypes.addressof(ctrl3_iid), ctypes.byref(ctrl3_ptr)) >= 0 and ctrl3_ptr.value:
                _com_call(ctrl3_ptr.value, 31, HRESULT, [ctypes.c_int], 1)
                state["ctrl3"] = ctrl3_ptr.value
        except Exception:
            pass
        apply_glass(False)  # after get_CoreWebView2, before Navigate
        _com_call(ctrl, 4, HRESULT, [ctypes.c_int], 1)  # put_IsVisible
        hr_mf = _com_call(ctrl, 12, HRESULT, [ctypes.c_int], 0)  # MoveFocus(PROGRAMMATIC)
        _wv2_log(f"initial MoveFocus(0): hr={hr_text(hr_mf)}")
        resize()
        token = ctypes.c_longlong(0)
        hr_nav = _com_call(out.value, 15, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong)],
                           nav_handler, ctypes.byref(token))  # add_NavigationCompleted
        _wv2_log(f"add_NavigationCompleted: hr={hr_text(hr_nav)}")
        for index, handler, name in ((7, nav_start_handler, "add_NavigationStarting"),
                                     (25, fail_handler, "add_ProcessFailed")):
            tok = ctypes.c_longlong(0)
            rc = _com_call(out.value, index, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong)],
                           handler, ctypes.byref(tok))
            _wv2_log(f"{name}: hr={hr_text(rc)}")
        hr_go = _com_call(out.value, 5, HRESULT, [ctypes.c_wchar_p], url)  # ICoreWebView2::Navigate
        _wv2_log(f"Navigate: hr={hr_text(hr_go)}")
        user32.SetTimer(state["hwnd"], 1, 3000, None)  # log the page state every 3 s for 12 s

    def read_lpwstr(ptr):
        """Read and free a COM-allocated wide string (LPWSTR out-parameter)."""
        if not ptr:
            return ""
        text = ctypes.wstring_at(ptr)
        ole32.CoTaskMemFree(ptr)
        return text

    def on_navigation_starting(sender, args):
        uri = ctypes.c_void_p()
        _com_call(args, 3, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(uri))  # get_Uri
        _wv2_log(f"navigation starting: {read_lpwstr(uri.value)}")

    def on_process_failed(sender, args):
        kind = ctypes.c_int(0)
        _com_call(args, 3, HRESULT, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(kind))  # get_ProcessFailedKind
        _wv2_log(f"WEBVIEW PROCESS FAILED: kind={kind.value}")

    def log_source(tag):
        if not state["webview"]:
            return
        src = ctypes.c_void_p()
        _com_call(state["webview"], 4, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(src))  # get_Source
        _wv2_log(f"{tag}: source={read_lpwstr(src.value)!r}")

    def on_tick():
        state["ticks"] = state.get("ticks", 0) + 1
        log_source(f"tick {state['ticks']}")
        if state["ticks"] >= 4:
            user32.KillTimer(state["hwnd"], 1)

    nav_start_handler, nav_start_keep = _com_object(on_navigation_starting, [ctypes.c_void_p, ctypes.c_void_p],
                                                    on_callback_error)
    keep.append(nav_start_keep)
    fail_handler, fail_keep = _com_object(on_process_failed, [ctypes.c_void_p, ctypes.c_void_p],
                                          on_callback_error)
    keep.append(fail_keep)

    ctrl_handler, ctrl_keep = _com_object(on_controller, [HRESULT, ctypes.c_void_p], on_callback_error)
    keep.append(ctrl_keep)

    def on_environment(hr, env):
        _wv2_log(f"environment callback: hr={hr_text(hr)} env={env}")
        if hr < 0 or not env:
            return fail(
                "The WebView2 Runtime was not found or could not start (HRESULT "
                f"{hr_text(hr)}). Install the Microsoft Edge WebView2 Runtime from "
                "https://developer.microsoft.com/microsoft-edge/webview2/ and try again.")
        # Keep our own reference: WebView2 releases its pointer when this callback returns.
        _com_call(env, 1, ctypes.c_ulong, [])  # IUnknown::AddRef
        state["env"] = env
        # ICoreWebView2Environment::CreateCoreWebView2Controller(parent, handler)
        hr2 = _com_call(env, 3, HRESULT, [wt.HWND, ctypes.c_void_p], state["hwnd"], ctrl_handler)
        _wv2_log(f"CreateCoreWebView2Controller: hr={hr_text(hr2)}")
        if hr2 < 0:
            fail(f"WebView2 could not attach to the window (HRESULT {hr_text(hr2)}).")

    env_handler, env_keep = _com_object(on_environment, [HRESULT, ctypes.c_void_p], on_callback_error)
    keep.append(env_keep)

    _wv3_iid = (ctypes.c_ubyte * 16)(0x20, 0xdf, 0xd6, 0xa0, 0x92, 0x3b, 0x6d, 0x41,
                                     0xaa, 0x0c, 0x43, 0x7a, 0x9c, 0x72, 0x79, 0x57)

    def _lifecycle_log(event, detail=""):
        msg = f"lifecycle {event}" + (f": {detail}" if detail else "")
        _wv2_log(msg)
        if on_glass_log is not None:
            on_glass_log(msg)

    def _set_suspended(suspend):
        wv = state.get("webview")
        if not wv:
            return
        wv3 = state.get("wv3")
        if not wv3:
            p = ctypes.c_void_p()
            if _com_call(wv, 0, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                         ctypes.addressof(_wv3_iid), ctypes.byref(p)) >= 0 and p.value:
                wv3 = p.value
                state["wv3"] = wv3
        if not wv3:
            return
        if suspend:
            hr_s = _com_call(wv3, 67, HRESULT, [ctypes.c_void_p], None)  # TrySuspend
            _lifecycle_log("suspend", f"hr={hr_text(hr_s)}")
        else:
            hr_r = _com_call(wv3, 68, HRESULT, [])  # Resume
            _lifecycle_log("resume", f"hr={hr_text(hr_r)}")

    @WNDPROC
    def wndproc(hwnd, msg, wp, lp):
        if msg == _WV2_WM_SIZE:
            if wp == 1:  # SIZE_MINIMIZED
                if not state["minimized"]:
                    state["minimized"] = True
                    if state["ctrl"]:
                        _com_call(state["ctrl"], 4, HRESULT, [ctypes.c_int], 0)  # put_IsVisible(false)
                    _set_suspended(True)
            else:
                if state["minimized"]:
                    state["minimized"] = False
                    _set_suspended(False)
                    if state["ctrl"]:
                        _com_call(state["ctrl"], 4, HRESULT, [ctypes.c_int], 1)  # put_IsVisible(true)
                if not state["size_pending"]:
                    state["size_pending"] = True
                    user32.PostMessageW(hwnd, _WM_APP_RESIZE, 0, 0)
            return 0
        if msg == _WV2_WM_SETFOCUS:
            if state["ctrl"]:
                hr_mf = _com_call(state["ctrl"], 12, HRESULT, [ctypes.c_int], 0)  # MoveFocus(PROGRAMMATIC=0)
                _lifecycle_log("focus", f"MoveFocus(0) hr={hr_text(hr_mf)}")
            return 0
        if msg == _WV2_WM_ACTIVATE:
            active = (wp & 0xFFFF) != 0
            if active:
                if state["ctrl"]:
                    _com_call(state["ctrl"], 4, HRESULT, [ctypes.c_int], 1)  # put_IsVisible(true)
                _set_suspended(False)
                _lifecycle_log("activate", f"wp={wp & 0xFFFF}")
            else:
                _lifecycle_log("deactivate", "WA_INACTIVE")
            return 0
        if msg == _WV2_WM_SHOWWINDOW:
            if wp and state["ctrl"]:
                _com_call(state["ctrl"], 4, HRESULT, [ctypes.c_int], 1)  # put_IsVisible(true)
                _set_suspended(False)
                _lifecycle_log("show", "visible+resume")
            return 0
        if msg == _WM_APP_RESIZE:
            resize()
            return 0
        if msg == _WV2_WM_DPICHANGED:
            suggested = RECT.from_address(lp)
            user32.SetWindowPos(hwnd, None, suggested.left, suggested.top,
                                suggested.right - suggested.left, suggested.bottom - suggested.top, 0x0014)
            resize()
            return 0
        if msg == _WM_APP_GLASS:
            apply_glass(bool(wp))
            return 0
        if msg == _WV2_WM_CLOSE:
            user32.DestroyWindow(hwnd)
            return 0
        if msg == 0x0113:  # WM_TIMER
            on_tick()
            return 0
        if msg == _WV2_WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)
    keep.append(wndproc)

    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = wndproc
    wc.hInstance = hinst
    wc.lpszClassName = "RenderSmoothWindow"
    wc.hbrBackground = gdi32.CreateSolidBrush(0x0D0B12)  # dark background until the page paints
    user32.RegisterClassExW(ctypes.byref(wc))  # returns 0 if already registered; that is fine

    w, h = _WV2_WINDOW_SIZE
    sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
    x, y = max(0, (sw - w) // 2), max(0, (sh - h) // 2)
    hwnd = user32.CreateWindowExW(0, "RenderSmoothWindow", title, _WV2_WS_OVERLAPPEDWINDOW,
                                  x, y, w, h, None, None, hinst, None)
    if not hwnd:
        raise ctypes.WinError(ctypes.get_last_error())
    state["hwnd"] = hwnd
    global _GLASS_POST
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.PostMessageW.restype = wt.BOOL
    _GLASS_POST = lambda mode: user32.PostMessageW(hwnd, _WM_APP_GLASS, int(mode), 0)
    if icon_path and Path(icon_path).is_file():
        IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x0010, 0x0040
        big = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
        small = user32.LoadImageW(None, str(icon_path), IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if big:
            user32.SendMessageW(hwnd, _WV2_WM_SETICON, 1, big)
        if small:
            user32.SendMessageW(hwnd, _WV2_WM_SETICON, 0, small)
    user32.ShowWindow(hwnd, 5)  # SW_SHOW
    _dark_title_bar(hwnd)

    Path(user_data_dir).mkdir(parents=True, exist_ok=True)
    hr = loader.CreateCoreWebView2EnvironmentWithOptions(None, str(user_data_dir), None, env_handler)
    _wv2_log(f"CreateCoreWebView2EnvironmentWithOptions: hr={hr_text(hr)}")
    if hr < 0:
        fail(f"The WebView2 Runtime was not found (HRESULT {hr_text(hr)}). Install the Microsoft "
             "Edge WebView2 Runtime from https://developer.microsoft.com/microsoft-edge/webview2/.")

    msg = MSG()
    while True:
        got = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if got == 0:  # WM_QUIT
            break
        if got == -1:
            raise ctypes.WinError(ctypes.get_last_error())
        user32.TranslateMessage(ctypes.byref(msg))
        t_disp = time.perf_counter()
        user32.DispatchMessageW(ctypes.byref(msg))
        busy = time.perf_counter() - t_disp
        if busy > 0.3:
            _wv2_log(f"window message {msg.message:#06x} took {busy:.2f}s on the UI thread")

    # Teardown: close the controller, then release COM references in order.
    _wv2_log("window closed; tearing down")
    if state["ctrl"]:
        try:
            _com_call(state["ctrl"], 24, HRESULT, [])  # Close
        except OSError:
            pass
    for key_rel in ("wv3", "webview", "ctrl3", "ctrl", "env"):
        ptr_rel = state.get(key_rel)
        if ptr_rel:
            try:
                _com_call(ptr_rel, 2, ctypes.c_ulong, [])
            except Exception:
                pass
    try:
        ctypes.windll.ole32.CoUninitialize()
    except Exception:
        pass
    if state["error"]:
        raise RuntimeError(state["error"])


def _run_app(api: "Api"):
    srv, base = _start_server(api)
    profile = core.DATA_DIR / "webui"
    try:
        # Check the local UI server answers before WebView2 is asked to load it.
        try:
            import urllib.request
            with urllib.request.urlopen(f"{base}/index.html", timeout=5) as resp:
                body = resp.read()
            _wv2_log(f"server check: HTTP {resp.status}, {len(body)} bytes, web_dir={WEB_DIR} exists={WEB_DIR.is_dir()}")
        except Exception as exc:
            _wv2_log(f"server check failed: {exc!r} web_dir={WEB_DIR} exists={WEB_DIR.is_dir()}")
        _host_webview2(f"{base}/index.html", profile, core.APP, core.asset("logo.ico"), on_glass_log=api._log)
    finally:
        # Closing the window stops every background job cleanly.
        if api.booster:
            api.booster.stop_ev.set()
        if api.pm_monitor:
            api.pm_monitor.stop()
        srv.shutdown()



def _create_shortcut(lnk_path: Path, target_exe: str, work_dir: str, desc: str) -> None:
    """Create a Windows .lnk shortcut using stdlib ctypes COM (IShellLinkW + IPersistFile)."""
    import ctypes
    ole32 = ctypes.windll.ole32
    HRESULT = ctypes.c_long
    clsid_sl = (ctypes.c_ubyte * 16)(0x01, 0x14, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00,
                                     0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46)
    iid_sl = (ctypes.c_ubyte * 16)(0xf9, 0x14, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00,
                                   0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46)
    iid_pf = (ctypes.c_ubyte * 16)(0x0b, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
                                   0xc0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46)
    ole32.CoInitialize(None)
    sl = ctypes.c_void_p()
    pf = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(ctypes.byref(clsid_sl), None, 1, ctypes.byref(iid_sl), ctypes.byref(sl))
        if hr < 0 or not sl.value:
            return
        _com_call(sl.value, 20, HRESULT, [ctypes.c_wchar_p], target_exe)          # SetPath
        _com_call(sl.value, 9, HRESULT, [ctypes.c_wchar_p], work_dir)             # SetWorkingDirectory
        _com_call(sl.value, 7, HRESULT, [ctypes.c_wchar_p], desc)                 # SetDescription
        _com_call(sl.value, 17, HRESULT, [ctypes.c_wchar_p, ctypes.c_int], target_exe, 0)  # SetIconLocation
        if _com_call(sl.value, 0, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                     ctypes.byref(iid_pf), ctypes.byref(pf)) >= 0 and pf.value:
            lnk_path.parent.mkdir(parents=True, exist_ok=True)
            _com_call(pf.value, 6, HRESULT, [ctypes.c_wchar_p, ctypes.c_int], str(lnk_path), 1)  # Save
    finally:
        if pf.value:
            _com_call(pf.value, 2, ctypes.c_ulong, [])
        if sl.value:
            _com_call(sl.value, 2, ctypes.c_ulong, [])
        ole32.CoUninitialize()


def _ensure_first_run_shortcuts() -> None:
    """On first run of the frozen exe, create Desktop and Start Menu shortcuts (never blocks startup)."""
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return
    marker = core.DATA_DIR / ".shortcuts_v1"
    if marker.exists():
        return
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        exe = str(Path(sys.executable).resolve())
        work = str(Path(exe).parent)
        created = 0
        for csidl in (0x0010, 0x0002):  # CSIDL_DESKTOPDIRECTORY, CSIDL_PROGRAMS
            if ctypes.windll.shell32.SHGetFolderPathW(None, csidl, None, 0, buf) == 0 and buf.value:
                lnk = Path(buf.value) / f"{core.APP}.lnk"
                _create_shortcut(lnk, exe, work, f"{core.APP} {core.VERSION}")
                if lnk.is_file():
                    created += 1
        if created:
            core.DATA_DIR.mkdir(parents=True, exist_ok=True)
            marker.write_text(exe + "\n", encoding="utf-8")
            _wv2_log(f"first-run shortcuts created ({created})")
    except Exception as exc:
        _wv2_log(f"shortcut creation failed: {exc!r}")


def main():
    try:
        core._enable_windows_dpi_awareness()
        core._set_windows_app_identity()
        if core.psutil is None:
            raise RuntimeError("The 'psutil' package is missing.")
        threading.Thread(target=_ensure_first_run_shortcuts, daemon=True).start()
        _run_app(Api())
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
