"""
Render Smooth  3.0  (by Alpha N · @Alpha0NemesiSS)
Windows desktop tool that diagnoses and fixes the settings that break GameLoop
and MuMu Player rendering, runs a reversible Live Boost while you play, and
ships Intel PresentMon bundled directly inside the executable for live FPS and
frame-time telemetry out of the box.

Pages (Render Smooth 3.0 dark violet UI):
  - Home (Homepage overview + interactive quick controls with live working status)
  - Diagnose (Windows, GPU, Hyper-V, power plan & GameLoop/MuMu checks + quick fixes)
  - FPS & Frame Time (built-in PresentMon 2.3.1 ETW telemetry + live graphs + CSV export)
  - Fixes (working interactive checkboxes + real-time Windows applied/working status)
  - Live Boost (emulator engine priority & EcoQoS boost + live status + CPU graph)
  - Activity Log (color-coded live event stream, copy/save/clear)
  - Settings (auto-start toggles, backup folder, undo all fixes, safety reference)

Supported emulators:
  - GameLoop (Tencent)
  - MuMu Player (NetEase: Nemu core v4 / Chinese builds, MuMuVMM core 12 / v5.x,
    MuMu 6.0) plus any custom emulator process names you add.

Hard safety rules (enforced throughout):
  - NO DLL injection
  - NO render hooks
  - NO reading or writing emulator memory or files
  - NEVER touch anti-cheat or protected processes
  - Every system change is a normal Windows setting, backed up in
    %APPDATA%\\RenderSmooth\\backup.json, and fully undoable.

Requires: Windows 10/11, Python 3.9+, psutil   (pip install psutil)
PresentMon 2.3.1 x64 is bundled inside RenderSmooth.exe (no separate download).
Run as administrator for the hypervisor fix and PresentMon ETW capture.
Logo & Banner: loaded automatically from assets/logo.png, assets/logo.ico,
and assets/header banner.png (plus pre-sized variants if present).
"""
from __future__ import annotations

import atexit
import csv
import ctypes
import datetime
import hashlib
import io
import json
import math
import os
import queue
import re
import shutil
import signal
import statistics
import subprocess
import sys
import threading
import time
import traceback
import urllib.request
import zipfile
import webbrowser
from collections import deque
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

try:
    from PIL import Image, ImageTk  # bundled Pillow: used for dimmed theme video frames
except Exception:  # pragma: no cover
    Image = ImageTk = None

try:
    import psutil
except ImportError:  # handled in main()
    psutil = None

IS_WIN = sys.platform == "win32"
if IS_WIN:
    import winreg
    HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE
else:
    HKCU, HKLM = None, None

APP = "Render Smooth"
VERSION = "3.0"
DEV = "Alpha N"
HANDLE_TAG = "@Alpha0NemesiSS"
TELEGRAM_URL = "https://t.me/Alpha0NemesiSS"
PRESENTMON_URL = "https://github.com/GameTechDev/PresentMon/releases/latest"

BUNDLED_PM_VERSION = "2.3.1"
BUNDLED_PM_SHA256 = "364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c"
BUNDLED_PM_SIZE = 421312

APPDATA = Path(os.environ.get("APPDATA", str(Path.home()) if IS_WIN else str(Path.home() / ".config")))
DATA_DIR = APPDATA / "RenderSmooth"
BACKUP = DATA_DIR / "backup.json"
CONFIG = DATA_DIR / "config.json"
BIN_DIR = DATA_DIR / "bin"
TOOLS_DIR = DATA_DIR / "tools"
OLD_BACKUP = APPDATA / "GLRenderSmoother" / "backup.json"  # legacy migration path
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"

# --------------------------------------------------------------------------- Render Smooth 3.0 Theme
# Faithfully matches Render Smooth 3.0 design tokens:
# surface #0B0714 · surface-container-low #110B1E · surface-container #171028
# surface-container-high #211836 · outline #352952 · outline-variant #241B38
# primary #7C3AED · primary-glow #A855F7 · accent-lavender #C084FC
# secondary #0F766E · on-secondary-container #5EEAD4 · info #38BDF8
# success #34D399 / #064E3B / #6EE7B7 · warning #FBBF24 / #451A03 / #FCD34D
# error #FB7185 / #4C0519 / #FDA4AF · magenta #E879F9
SURFACE                 = "#0B0714"
ON_SURFACE              = "#F5EEFB"
ON_SURFACE_VARIANT      = "#A89EC0"
SURFACE_CONTAINER_LOW   = "#110B1E"
SURFACE_CONTAINER       = "#171028"
SURFACE_CONTAINER_HIGH  = "#211836"
OUTLINE                 = "#352952"
OUTLINE_VARIANT         = "#241B38"
PRIMARY                 = "#7C3AED"
ON_PRIMARY              = "#FFFFFF"
PRIMARY_CONTAINER       = "#2E1065"
ON_PRIMARY_CONTAINER    = "#E9DDFF"
PRIMARY_GLOW            = "#A855F7"
ACCENT_LAVENDER         = "#C084FC"
SECONDARY               = "#0F766E"
ON_SECONDARY            = "#FFFFFF"
SECONDARY_CONTAINER     = "#042F2E"
ON_SECONDARY_CONTAINER  = "#5EEAD4"
INFO                    = "#38BDF8"
INFO_CONTAINER          = "#0C2C42"
SUCCESS                 = "#34D399"
SUCCESS_CONTAINER       = "#064E3B"
ON_SUCCESS_CONTAINER    = "#6EE7B7"
WARNING                 = "#FBBF24"
WARNING_CONTAINER       = "#451A03"
ON_WARNING_CONTAINER    = "#FCD34D"
ERROR                   = "#FB7185"
ERROR_CONTAINER         = "#4C0519"
ON_ERROR_CONTAINER      = "#FDA4AF"
MAGENTA                 = "#E879F9"
GRAPH_GRID              = "#1C1330"

# Semantic aliases
BG_DEEP     = SURFACE
BG_BAR      = SURFACE_CONTAINER_LOW
BG_CARD     = SURFACE_CONTAINER
BG_ELEVATED = SURFACE_CONTAINER_HIGH
BG_INPUT    = "#0E091A"
BG_HOVER    = "#291D42"
BG_ACTIVE   = PRIMARY_CONTAINER
BORDER      = OUTLINE_VARIANT
BORDER_HI   = OUTLINE
TEXT_MAIN   = ON_SURFACE
TEXT_DIM    = ON_SURFACE_VARIANT
TEXT_MUTED  = "#7E7296"
ACCENT      = PRIMARY
ACCENT_HI   = PRIMARY_GLOW
ACCENT_SOFT = ACCENT_LAVENDER
ACCENT_CYAN = INFO
ACCENT_PINK = MAGENTA
COL_OK      = SUCCESS
COL_INFO    = INFO
COL_WARN    = WARNING
COL_BAD     = ERROR

SEV_COLORS = {
    "OK": SUCCESS,
    "INFO": INFO,
    "WARN": WARNING,
    "BAD": ERROR,
}

TONE_STYLES = {
    "ok":     (SUCCESS_CONTAINER, ON_SUCCESS_CONTAINER, "#0F766E"),
    "info":   (INFO_CONTAINER, INFO, "#1E4E6E"),
    "violet": (PRIMARY_CONTAINER, ON_PRIMARY_CONTAINER, PRIMARY),
    "teal":   (SECONDARY_CONTAINER, ON_SECONDARY_CONTAINER, SECONDARY),
    "warn":   (WARNING_CONTAINER, ON_WARNING_CONTAINER, "#854D0E"),
    "err":    (ERROR_CONTAINER, ON_ERROR_CONTAINER, "#9F1239"),
    "muted":  (SURFACE_CONTAINER_HIGH, ON_SURFACE_VARIANT, OUTLINE),
}


# --------------------------------------------------------------------------- emulator profiles
# engine = processes that run/render the Android VM or its window (boosted)
# ui     = launchers/helpers/services (recognised, never boosted, never lowered)
# The *_rx patterns catch future/variant builds so MuMu v4 / v5 / v6 work without code edits.
PROFILES = {
    "GameLoop": {
        "engine": {
            "aow_exe.exe", "androidemulatorex.exe",
            "androidemulatoren.exe", "androidemulator.exe",
        },
        "ui": {
            "gameloop.exe", "appmarket.exe", "gameloader.exe",
            "txgameassistant.exe",
        },
        "engine_rx": [re.compile(r"^aow_exe\w*\.exe$")],
        "ui_rx": [re.compile(r"^(gameloop|gameloader|appmarket|txgameassistant)[\w\-]*\.exe$")],
        "fix_ui": True,
        "dir_globs": ["TxGameAssistant", "Tencent/TxGameAssistant", "GameLoop", "Program Files/TxGameAssistant"],
        "uninstall_kw": ("gameloop", "tencent gaming buddy"),
    },
    "MuMu Player": {
        "engine": {
            "mumuvmmheadless.exe", "nemuheadless.exe", "mumuplayer.exe",
            "nemuplayer.exe", "mumunxdevice.exe", "mumunxmain.exe",
        },
        "ui": {
            "mumuvmmsvc.exe", "nemusvc.exe", "mumuplayerservice.exe",
            "mumuplayerupdater.exe", "mumumanager.exe", "mumumultiplayer.exe",
            "nemumultiplayer.exe", "mumudownloader.exe", "nemu-downloader.exe",
            "colaboxchecker.exe", "hypervtool.exe", "rendererdetector.exe",
            "adb_server.exe", "adb.exe",
        },
        "engine_rx": [
            re.compile(
                r"^(mumu|nemu)(?!.*(svc|service|updater|download|install|checker|manager|monitor|remote|cli))"
                r"\w*(headless|vmm|nxdevice|nxmain|player)\w*\.exe$"
            )
        ],
        "ui_rx": [re.compile(r"^(mumu|nemu)[\w\-]*\.exe$")],
        "fix_ui": False,
        "dir_globs": [
            "Netease/MuMu*", "Netease/*MuMu*", "MuMu*",
            "MuMu/emulator/*", "Netease/MuMuPlayer*",
        ],
        "uninstall_kw": ("mumu", "nemu"),
    },
}

# Hard rule: NEVER touch anti-cheat, Windows core, GPU driver services, OBS, PresentMon, or this app.
PROTECTED_HINTS = (
    "tersafe", "tesafe", "tessafe", "tensafe", "tprt", "tenprotect", "anticheat", "aceservice", "ace-", "tgpa",
    "msmpeng", "defender", "easyanticheat", "eac_", "battleye", "beservice",
    "vgc", "vgtray", "vanguard", "faceit", "nprotect", "npgg", "sguard", "gamemon", "xigncode", "punkbuster",
    "fairfight", "xhunter", "mhyprot", "ricochet",
)
PROTECTED = {
    "system", "system idle process", "registry", "explorer.exe", "dwm.exe",
    "csrss.exe", "winlogon.exe", "audiodg.exe", "svchost.exe", "lsass.exe",
    "services.exe", "wininit.exe", "taskmgr.exe", "python.exe", "pythonw.exe",
    "rendersmooth.exe", "glrendersmoother.exe", "gamelooprendersmoother.exe",
    "presentmon.exe", "obs64.exe", "obs32.exe", "nvcontainer.exe",
    "nvdisplay.container.exe", "amdrsserv.exe", "radeonsoftware.exe",
    "audiosrv.exe", "spoolsv.exe",
}


def is_protected(name):
    """Return True if a process name is anti-cheat or protected (never touch)."""
    n = (name or "").strip().lower()
    if not n:
        return True
    return n in PROTECTED or any(h in n for h in PROTECTED_HINTS)


def classify(name, extra=()):
    """Return (profile, role) for a process name, or None. role is 'engine' or 'ui'."""
    n = (name or "").strip().lower()
    if not n or is_protected(n):
        return None
    if n in extra:
        return ("Custom", "engine")
    for prof, d in PROFILES.items():
        if n in d["engine"]:
            return (prof, "engine")
        if n in d["ui"]:
            return (prof, "ui")
    for prof, d in PROFILES.items():
        if any(rx.match(n) for rx in d["engine_rx"]):
            return (prof, "engine")
        if any(rx.match(n) for rx in d["ui_rx"]):
            return (prof, "ui")
    return None


def asset(name):
    """Locate an asset whether frozen in PyInstaller, beside rendersmooth.py, or in repo root."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / name)
        candidates.append(Path(meipass) / "assets" / name)
    src_dir = Path(__file__).resolve().parent
    candidates.append(src_dir / "assets" / name)
    candidates.append(src_dir / name)
    candidates.append(src_dir.parent / "assets" / name)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / name)
        candidates.append(Path(sys.executable).resolve().parent / "assets" / name)
    candidates.append(Path.cwd() / "assets" / name)
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            pass
    return candidates[0]


# --------------------------------------------------------------------------- themes
# 9 Homepage themes: 1 static PNG + 8 looping videos. Video frames are packed by the
# build step into assets' themes.pak (JPEG frames, 20 fps) and decoded in-process with
# Pillow -- no native video DLL, no external player window, no injection.
THEMES = [
    {"id": "neon", "name": "Render Smooth Neon", "kind": "png", "src": "header banner.png",
     "preview": "theme_previews/theme_1_neon_banner.png", "pak": None},
    {"id": "shadow", "name": "Shadow Protocol", "kind": "video", "src": "video.mp4",
     "preview": "theme_previews/theme_2_shadow_protocol.png", "pak": "shadow"},
    {"id": "six_eyes", "name": "Six Eyes Limitless", "kind": "video", "src": "video 2.mp4",
     "preview": "theme_previews/theme_3_six_eyes.png", "pak": "six_eyes"},
    {"id": "venom", "name": "Venom Eclipse", "kind": "video", "src": "video 3.mp4",
     "preview": "theme_previews/theme_4_venom_eclipse.png", "pak": "venom"},
    {"id": "crimson", "name": "Crimson Ronin", "kind": "video", "src": "video 4.mp4",
     "preview": "theme_previews/theme_5_crimson_ronin.png", "pak": "crimson"},
    {"id": "violet", "name": "Violet Eclipse Blade", "kind": "video", "src": "video 5.mp4",
     "preview": "theme_previews/theme_6_violet_blade.png", "pak": "violet"},
    {"id": "golden", "name": "Golden Dragon Archer", "kind": "video", "src": "video 6.mp4",
     "preview": "theme_previews/theme_7_golden_archer.png", "pak": "golden"},
    {"id": "void", "name": "Void Sovereign", "kind": "video", "src": "video 7.mp4",
     "preview": "theme_previews/theme_8_void_sovereign.png", "pak": "void"},
    {"id": "ember", "name": "Ember Crown", "kind": "video", "src": "video 8.mp4",
     "preview": "theme_previews/theme_9_ember_crown.png", "pak": "ember"},
]
THEME_BY_ID = {t["id"]: t for t in THEMES}
DEFAULT_THEME = "neon"
DEFAULT_THEME_DIM = 0.55


def theme_pak_path():
    return asset("themes.pak")


def _cover(im, w, h):
    """Scale to fill w x h (keeping aspect) and center-crop -- CSS 'object-fit: cover'."""
    iw, ih = im.size
    sc = max(w / iw, h / ih)
    nw, nh = max(w, round(iw * sc)), max(h, round(ih * sc))
    r = im.resize((nw, nh), Image.Resampling.BILINEAR)
    left, top = (nw - w) // 2, (nh - h) // 2
    return r.crop((left, top, left + w, top + h))


class ThemeStage:
    """Full-bleed dimmed background player drawn on a Tk Canvas (in-process, silent, seamless loop)."""

    FPS = 20

    def __init__(self, canvas, image_id):
        self.cv = canvas
        self.img_id = image_id
        self.dim = DEFAULT_THEME_DIM
        self.theme = None
        self.names = []
        self.idx = 0
        self.src_img = None
        self.zf = None
        self.manifest = {}
        self._pak_tried = False
        self.w = self.h = 0
        self.job = None
        self.playing = False
        self.photo = None

    def _open_pak(self):
        if not self._pak_tried:
            self._pak_tried = True
            try:
                self.zf = zipfile.ZipFile(theme_pak_path())
                self.manifest = json.loads(self.zf.read("manifest.json").decode("utf-8"))
            except Exception:
                self.zf = None
        return self.zf is not None

    def set_theme(self, theme):
        self.pause()
        self.theme = theme
        self.idx = 0
        self.names = []
        self.src_img = None
        if theme["kind"] == "video" and Image is not None and self._open_pak():
            n = int(self.manifest.get("frames", {}).get(theme["pak"], 0))
            if n > 0:
                self.names = [f"{theme['pak']}/{i:05d}.jpg" for i in range(n)]
        if not self.names and Image is not None:
            # Static fallback: the PNG theme itself, or the preview frame if the pak is absent (source runs)
            for rel in ((theme["src"],) if theme["kind"] == "png" else (theme["preview"],)):
                try:
                    self.src_img = Image.open(asset(rel)).convert("RGB")
                    break
                except Exception:
                    self.src_img = None
        self._render()
        if self.names:
            self.play()

    def set_dim(self, d):
        self.dim = max(0.0, min(0.9, float(d)))
        self._render()

    def on_resize(self, w, h):
        if (w, h) != (self.w, self.h):
            self.w, self.h = w, h
            self._render()

    def _render(self):
        if Image is None or self.w < 4 or self.h < 4:
            return
        base = None
        try:
            if self.names:
                base = Image.open(io.BytesIO(self.zf.read(self.names[self.idx]))).convert("RGB")
            else:
                base = self.src_img
            if base is None:
                return
            fitted = _cover(base, self.w, self.h)
            if self.dim > 0:
                fitted = Image.blend(fitted, Image.new("RGB", fitted.size, (0, 0, 0)), self.dim)
            self.photo = ImageTk.PhotoImage(fitted)
            self.cv.itemconfigure(self.img_id, image=self.photo)
            self.cv.coords(self.img_id, 0, 0)
        except Exception:
            # Never let a bad frame take the window down: drop to static/blank.
            self.names = []
            self.playing = False

    def play(self):
        if self.playing or not self.names:
            return
        self.playing = True
        self._tick()

    def pause(self):
        self.playing = False
        if self.job is not None:
            try:
                self.cv.after_cancel(self.job)
            except Exception:
                pass
            self.job = None

    def _tick(self):
        self.job = None
        if not self.playing:
            return
        self._render()
        if self.names:
            self.idx = (self.idx + 1) % len(self.names)
            self.job = self.cv.after(int(1000 / self.FPS), self._tick)
        else:
            self.playing = False


# --------------------------------------------------------------------------- helpers
def run(cmd, timeout=25):
    try:
        p = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            creationflags=0x08000000 if IS_WIN else 0,
        )
        out = (p.stdout or "").strip()
        if p.returncode and p.stderr:
            out = (out + " " + p.stderr.strip()).strip()
        return p.returncode, out.strip()
    except Exception as e:
        return 1, str(e)


def ps(script, timeout=30):
    return run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        timeout,
    )


def is_admin():
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    if not IS_WIN:
        return
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, ""
    else:
        exe, params = sys.executable, f'"{os.path.abspath(__file__)}"'
    try:
        ctypes.windll.shell32.ShellExecuteW.argtypes = [
            wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int,
        ]
        ctypes.windll.shell32.ShellExecuteW.restype = wintypes.HINSTANCE
    except Exception:
        pass
    ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)


def apply_dark_titlebar(root):
    """Enable native Windows 10/11 dark titlebar via DWM (no-op on non-Windows)."""
    if not IS_WIN:
        return
    try:
        root.update_idletasks()
        u32 = ctypes.windll.user32
        u32.GetParent.argtypes = [wintypes.HWND]
        u32.GetParent.restype = wintypes.HWND
        hwnd = u32.GetParent(root.winfo_id()) or root.winfo_id()
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long
        val = ctypes.c_int(1)
        for attr in (20, 19):
            if dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                break
    except Exception:
        pass


def open_path_in_shell(path):
    try:
        if IS_WIN and hasattr(os, "startfile"):
            os.startfile(str(path))
        else:
            webbrowser.open(Path(path).resolve().as_uri())
    except Exception:
        pass


def reg_get(hive, path, name):
    if not IS_WIN:
        return None
    try:
        with winreg.OpenKey(hive, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def reg_set(hive, path, name, value, reg_type=None):
    if not IS_WIN:
        return
    if reg_type is None:
        reg_type = winreg.REG_DWORD if isinstance(value, int) else winreg.REG_SZ
    with winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, reg_type, value)


def reg_del(hive, path, name):
    if not IS_WIN:
        return
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def load_backup():
    try:
        return json.loads(BACKUP.read_text(encoding="utf-8"))
    except Exception:
        try:  # carry over backups made by the old "GameLoop Render Smoother"
            return json.loads(OLD_BACKUP.read_text(encoding="utf-8"))
        except Exception:
            return {}


def save_backup(d):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP.write_text(json.dumps(d, indent=2), encoding="utf-8")


def backup_keys_present():
    return set(load_backup().keys())


def load_config():
    try:
        return json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_config(d):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(d, indent=2), encoding="utf-8")
    except OSError:
        pass


def _fix_wanted(prof, name):
    c = classify(name)
    return bool(c and c[0] == prof and (c[1] == "engine" or PROFILES[prof]["fix_ui"]))


def find_emulators():
    """Return {profile: sorted list of exe paths} for every supported emulator found."""
    found = {p: set() for p in PROFILES}
    roots = {p: set() for p in PROFILES}
    if psutil:
        for p in psutil.process_iter(["name", "exe"]):
            try:
                n, exe = (p.info["name"] or ""), p.info["exe"]
                c = classify(n)
                if c and exe:
                    roots[c[0]].add(str(Path(exe).parent))
                    if _fix_wanted(c[0], n):
                        found[c[0]].add(exe)
            except Exception:
                pass
    if IS_WIN:
        bases = {
            os.environ.get("ProgramFiles"),
            os.environ.get("ProgramFiles(x86)"),
            os.environ.get("ProgramData"),
            os.environ.get("LOCALAPPDATA"),
            os.environ.get("APPDATA"),
        }
        bases |= {f"{c}:\\" for c in "CDEFG"}
        bases |= {f"{c}:\\Program Files" for c in "CDEFG"}
        bases |= {f"{c}:\\Program Files (x86)" for c in "CDEFG"}
        for prof, d in PROFILES.items():
            for b in filter(None, bases):
                for pat in d["dir_globs"]:
                    try:
                        for m in Path(b).glob(pat):
                            if m.is_dir():
                                roots[prof].add(str(m))
                    except OSError:
                        pass
            for hive, key in (
                (HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                (HKLM, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                (HKCU, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
            ):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for i in range(winreg.QueryInfoKey(k)[0]):
                            try:
                                sub = winreg.EnumKey(k, i)
                                full = key + "\\" + sub
                                nm = str(reg_get(hive, full, "DisplayName") or "").lower()
                                if any(kw in nm for kw in d["uninstall_kw"]):
                                    loc = reg_get(hive, full, "InstallLocation")
                                    if loc and Path(loc).is_dir():
                                        roots[prof].add(loc)
                            except OSError:
                                pass
                except OSError:
                    pass
    for prof, rs in roots.items():
        for r in rs:
            base_depth = r.rstrip("\\/").count(os.sep)
            for dp, dn, fn in os.walk(r):
                if dp.count(os.sep) - base_depth >= 5:
                    dn.clear()
                for f in fn:
                    if f.lower().endswith(".exe") and _fix_wanted(prof, f):
                        found[prof].add(os.path.join(dp, f))
    return {p: sorted(v) for p, v in found.items()}


def mumu_core_label(exes):
    names = {Path(e).name.lower() for e in exes}
    if any("mumuvmm" in n or "mumunx" in n for n in names):
        return "MuMuVMM core (MuMu 12 / v5.x builds / MuMu 6.0 family)"
    if any(n.startswith("nemu") for n in names):
        return "Nemu core (older MuMu, v4 / Chinese builds family)"
    return "unknown MuMu build (add its process name under Live Boost > Extra process names)"


# --------------------------------------------------------------------------- Bundled PresentMon discovery
def _is_valid_pe_exe(p):
    try:
        if not p or not p.is_file():
            return False
        data = p.read_bytes()
        return len(data) >= 100000 and data[:2] == b"MZ"
    except OSError:
        return False


def _sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def locate_bundled_presentmon():
    """Locate the Intel PresentMon.exe binary shipped directly inside RenderSmooth.exe or assets/."""
    candidates = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "PresentMon.exe")
        candidates.append(Path(meipass) / "assets" / "PresentMon.exe")
    src_dir = Path(__file__).resolve().parent
    candidates.append(src_dir / "PresentMon.exe")
    candidates.append(src_dir / "assets" / "PresentMon.exe")
    candidates.append(src_dir.parent / "assets" / "PresentMon.exe")
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "PresentMon.exe")
        candidates.append(exe_dir / "assets" / "PresentMon.exe")
    candidates.append(Path.cwd() / "assets" / "PresentMon.exe")
    for p in candidates:
        if _is_valid_pe_exe(p):
            return p
    return None


def ensure_bundled_presentmon():
    """Extract the bundled PresentMon.exe into %APPDATA%\\RenderSmooth\\bin\\PresentMon.exe so it is always ready."""
    bundled = locate_bundled_presentmon()
    if not bundled:
        return None
    try:
        # If already in our stable bin directory, return directly
        BIN_DIR.mkdir(parents=True, exist_ok=True)
        dest = BIN_DIR / "PresentMon.exe"
        b_size = bundled.stat().st_size
        need_copy = True
        if _is_valid_pe_exe(dest) and dest.stat().st_size == b_size:
            try:
                if _sha256_file(dest) == _sha256_file(bundled):
                    need_copy = False
            except OSError:
                need_copy = True
        if need_copy:
            tmp = BIN_DIR / f"PresentMon.{os.getpid()}.tmp"
            shutil.copy2(str(bundled), str(tmp))
            os.replace(str(tmp), str(dest))
        return dest
    except Exception:
        return bundled


def find_presentmon(custom_path=""):
    """Locate Intel PresentMon executable — bundled inside RenderSmooth.exe first! Returns (path, is_bundled)."""
    # 1. Bundled PresentMon inside exe / assets (always available out of the box!)
    bundled_dest = ensure_bundled_presentmon()
    if bundled_dest and _is_valid_pe_exe(bundled_dest):
        # If user explicitly configured a DIFFERENT valid custom path, honor it unless it was our old path
        if custom_path:
            cp = Path(custom_path)
            try:
                if _is_valid_pe_exe(cp) and cp.resolve() != bundled_dest.resolve():
                    # Still prefer bundled if custom_path doesn't exist; if user manually browsed another exe, use it
                    if "render_smooth" not in cp.name.lower():
                        return cp, False
            except OSError:
                pass
        return bundled_dest, True

    # 2. Fallback: custom path / TOOLS_DIR / PATH
    if custom_path:
        cp = Path(custom_path)
        if _is_valid_pe_exe(cp):
            return cp, False
    if TOOLS_DIR.is_dir():
        for p in (TOOLS_DIR / "PresentMon.exe", TOOLS_DIR / "PresentMon-x64.exe"):
            if _is_valid_pe_exe(p):
                return p, False
        for p in sorted(TOOLS_DIR.glob("PresentMon*.exe")):
            if _is_valid_pe_exe(p):
                return p, False
    for name in ("PresentMon.exe", "PresentMon-x64.exe", "PresentMon64.exe"):
        p = asset(name)
        if _is_valid_pe_exe(p):
            return p, True
    which = shutil.which("PresentMon.exe") or shutil.which("PresentMon")
    if which and _is_valid_pe_exe(Path(which)):
        return Path(which), False
    return None, False


def probe_presentmon_flags(exe_path):
    """Inspect PresentMon --help once to determine supported CLI flags (1.x & 2.x safe)."""
    caps = {
        "output_stdout": True,
        "no_console_stats": True,
        "no_csv": False,
        "v1_metrics": True,
        "v2_metrics": True,
        "session_name": True,
        "stop_existing_session": True,
        "process_name": True,
        "process_id": True,
        "exclude": True,
        "version_hint": f"Intel PresentMon {BUNDLED_PM_VERSION}",
    }
    rc, out = run([str(exe_path), "--help"], timeout=8)
    low = out.lower()
    if out:
        caps["output_stdout"] = "--output_stdout" in low
        caps["no_console_stats"] = "--no_console_stats" in low
        caps["no_csv"] = "--no_csv" in low
        caps["v1_metrics"] = "--v1_metrics" in low
        caps["v2_metrics"] = "--v2_metrics" in low
        caps["session_name"] = "--session_name" in low
        caps["stop_existing_session"] = "--stop_existing_session" in low
        caps["process_name"] = "--process_name" in low
        caps["process_id"] = "--process_id" in low
        caps["exclude"] = "--exclude" in low
        m = re.search(r"presentmon[^\n\r]{0,50}(\d+\.\d+(?:\.\d+)?)", out, re.I)
        if m:
            caps["version_hint"] = f"Intel PresentMon {m.group(1)}"
    return caps


def _percentile(sorted_vals, pct):
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return float(sorted_vals[0])
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = int(math.floor(idx))
    hi = int(math.ceil(idx))
    if lo == hi:
        return float(sorted_vals[lo])
    return float(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo))


def compute_frame_metrics(ft_window, recent_timestamps, dropped_flags, present_modes, gpu_busy_vals):
    """Pure calculation of FPS, 1%/0.1% Low, frame-time percentiles, jitter, stutters, and histogram."""
    if not ft_window:
        return None
    n = len(ft_window)
    s_ft = sorted(ft_window)
    avg_ms = sum(s_ft) / n
    med_ms = _percentile(s_ft, 50.0)
    p95_ms = _percentile(s_ft, 95.0)
    p99_ms = _percentile(s_ft, 99.0)
    p999_ms = _percentile(s_ft, 99.9)
    min_ms = s_ft[0]
    max_ms = s_ft[-1]
    jitter_ms = statistics.pstdev(s_ft) if n >= 2 else 0.0

    avg_fps = 1000.0 / avg_ms if avg_ms > 0.1 else 0.0
    low1_fps = 1000.0 / p99_ms if p99_ms > 0.1 else 0.0
    low01_fps = 1000.0 / p999_ms if p999_ms > 0.1 else 0.0

    now = time.perf_counter()
    inst_cnt = sum(1 for t in recent_timestamps if now - t <= 1.0)
    fps_live = float(inst_cnt) if inst_cnt >= 3 else avg_fps

    stutter_thresh = max(33.33, med_ms * 1.75) if med_ms > 0 else 33.33
    stutters = sum(1 for ft, drp in zip(ft_window, dropped_flags) if drp or ft > stutter_thresh)
    stutter_pct = (100.0 * stutters / n) if n else 0.0

    consistency = min(1.0, (low1_fps / avg_fps)) if avg_fps > 1 else 0.0
    jitter_pen = min(30.0, (jitter_ms / max(1.0, avg_ms)) * 45.0)
    stutter_pen = min(35.0, stutter_pct * 4.5)
    smooth_score = int(round(max(0.0, min(100.0, consistency * 75.0 + 25.0 - jitter_pen - stutter_pen))))

    edges = [6.0, 8.5, 11.5, 14.5, 17.5, 21.0, 26.0, 34.0, 50.0]
    labels = ["<6", "6-8", "8-11", "11-14", "14-17", "17-21", "21-26", "26-34", "34-50", "50+"]
    bins = [0] * len(labels)
    for ft in ft_window:
        placed = False
        for i, e in enumerate(edges):
            if ft < e:
                bins[i] += 1
                placed = True
                break
        if not placed:
            bins[-1] += 1

    mode = ""
    if present_modes:
        counts = {}
        for m in present_modes:
            if m and m.upper() != "NA":
                counts[m] = counts.get(m, 0) + 1
        if counts:
            mode = max(counts.items(), key=lambda kv: kv[1])[0]
    gpu_busy = (sum(gpu_busy_vals) / len(gpu_busy_vals)) if gpu_busy_vals else None

    return {
        "fps": fps_live,
        "avg_fps": avg_fps,
        "low1_fps": low1_fps,
        "low01_fps": low01_fps,
        "avg_ms": avg_ms,
        "med_ms": med_ms,
        "p95_ms": p95_ms,
        "p99_ms": p99_ms,
        "min_ms": min_ms,
        "max_ms": max_ms,
        "jitter_ms": jitter_ms,
        "stutters": stutters,
        "stutter_pct": stutter_pct,
        "smooth_score": smooth_score,
        "frames": n,
        "hist_labels": labels,
        "hist_bins": bins,
        "present_mode": mode,
        "gpu_busy_ms": gpu_busy,
        "stutter_thresh": stutter_thresh,
    }


def parse_presentmon_header(header_line):
    """Map PresentMon 1.x and 2.x CSV column headers case-insensitively."""
    cols = [c.strip().lower() for c in header_line.split(",")]
    idx = {}

    def pick(*names):
        for nm in names:
            if nm in cols:
                return cols.index(nm)
        return -1

    idx["app"] = pick("application", "exe", "processname")
    idx["pid"] = pick("processid", "pid")
    idx["swapchain"] = pick("swapchainaddress", "swapchain")
    idx["ft"] = pick("msbetweenpresents", "frametime", "msbetweendisplaychange")
    idx["ft_disp"] = pick("msbetweendisplaychange", "displayedtime")
    idx["dropped"] = pick("dropped")
    idx["present_mode"] = pick("presentmode")
    idx["gpu_busy"] = pick("msgpubusy", "msgputime", "gpubusy", "gputime")
    return idx


def parse_presentmon_row(row, idx):
    """Parse one PresentMon CSV row into (app, pid, swapchain, ft_ms, dropped, present_mode, gpu_busy_ms)."""
    try:
        if not row:
            return None
        app_i, pid_i, sc_i = idx["app"], idx["pid"], idx["swapchain"]
        ft_i, ftd_i = idx["ft"], idx["ft_disp"]
        drp_i, mode_i, gpu_i = idx["dropped"], idx["present_mode"], idx["gpu_busy"]
        if ft_i < 0 or ft_i >= len(row):
            return None
        ft_raw = row[ft_i].strip()
        if not ft_raw or ft_raw.upper() == "NA":
            return None
        ft_ms = float(ft_raw)
        if ft_ms <= 0.05 or ft_ms > 2000.0:
            return None
        app = row[app_i].strip() if 0 <= app_i < len(row) else ""
        if app.lower().endswith(".exe.exe"):
            app = app[:-4]
        try:
            pid = int(row[pid_i].strip()) if 0 <= pid_i < len(row) else 0
        except ValueError:
            pid = 0
        swap = row[sc_i].strip() if 0 <= sc_i < len(row) else ""
        dropped = False
        if 0 <= drp_i < len(row):
            dv = row[drp_i].strip()
            dropped = dv in ("1", "true", "True")
        elif 0 <= ftd_i < len(row):
            dv = row[ftd_i].strip()
            dropped = ((not dv) or (dv.upper() == "NA")) and ft_ms > 22.0
        pmode = row[mode_i].strip() if 0 <= mode_i < len(row) else ""
        gpu_busy = None
        if 0 <= gpu_i < len(row):
            gv = row[gpu_i].strip()
            if gv and gv.upper() != "NA":
                try:
                    gpu_busy = float(gv)
                except ValueError:
                    gpu_busy = None
        return (app, pid, swap, ft_ms, dropped, pmode, gpu_busy)
    except Exception:
        return None


class PresentMonMonitor(threading.Thread):
    """Background ETW reader using Intel PresentMon (read-only, no hooks/injection)."""

    def __init__(self, q, opts):
        super().__init__(daemon=True)
        self.q = q
        self.opts = opts
        self.stop_ev = threading.Event()
        self.proc = None
        self.caps = probe_presentmon_flags(opts["exe_path"])
        self.frames = deque(maxlen=6000)
        self.stderr_tail = deque(maxlen=40)
        self.total_frames_seen = 0
        self.target_label = opts.get("target_label", "Auto")
        self.fps_hist = deque(maxlen=90)
        self.ft_hist = deque(maxlen=120)

    def log(self, msg):
        self.q.put(("log", f"[PresentMon] {msg}"))

    def _build_cmd(self):
        exe = str(self.opts["exe_path"])
        caps = self.caps
        cmd = [exe]
        if caps.get("output_stdout", True):
            cmd.append("--output_stdout")
        if caps.get("no_console_stats", True):
            cmd.append("--no_console_stats")
        if caps.get("v1_metrics"):
            cmd.append("--v1_metrics")
        if caps.get("session_name"):
            cmd += ["--session_name", "RenderSmoothPM"]
        if caps.get("stop_existing_session"):
            cmd.append("--stop_existing_session")

        tmode = self.opts.get("target_mode", "auto")
        if tmode.startswith("pid:") and caps.get("process_id", True):
            try:
                pid_str = tmode.split(":", 1)[1]
                cmd += ["--process_id", pid_str]
            except Exception:
                pass
        elif tmode.startswith("name:") and caps.get("process_name", True):
            pname = tmode.split(":", 1)[1].strip()
            if pname:
                cmd += ["--process_name", pname]
        elif caps.get("exclude"):
            cmd += ["--exclude", "RenderSmooth.exe", "--exclude", "obs64.exe"]
        return cmd

    def _read_stdout(self, stream):
        header_idx = None
        try:
            for raw_line in iter(stream.readline, ""):
                if self.stop_ev.is_set():
                    break
                line = raw_line.strip()
                if not line:
                    continue
                if header_idx is None:
                    low = line.lower()
                    if ("msbetweenpresents" in low or "frametime" in low) and ("," in line):
                        header_idx = parse_presentmon_header(line)
                        continue
                    if low.startswith("application,"):
                        header_idx = parse_presentmon_header(line)
                        continue
                    if any(w in low for w in ("error", "admin", "privilege", "access", "etw")):
                        self.stderr_tail.append(line)
                    continue
                parts = next(csv.reader([line]))
                parsed = parse_presentmon_row(parts, header_idx)
                if parsed is not None:
                    app, pid, swap, ft_ms, dropped, pmode, gpu_busy = parsed
                    self.frames.append((time.perf_counter(), app, pid, swap, ft_ms, dropped, pmode, gpu_busy))
                    self.total_frames_seen += 1
        except Exception as e:
            if not self.stop_ev.is_set():
                self.stderr_tail.append(f"reader error: {e}")

    def _read_stderr(self, stream):
        try:
            for line in iter(stream.readline, ""):
                if self.stop_ev.is_set():
                    break
                s = line.strip()
                if s:
                    self.stderr_tail.append(s)
        except Exception:
            pass

    def _terminate_etw_session(self):
        try:
            cmd = [str(self.opts["exe_path"]), "--terminate_existing_session"]
            if self.caps.get("session_name"):
                cmd += ["--session_name", "RenderSmoothPM"]
            run(cmd, timeout=4)
        except Exception:
            pass

    def stop(self):
        self.stop_ev.set()
        p = self.proc
        if p is not None:
            try:
                p.terminate()
                p.wait(timeout=1.5)
            except Exception:
                try:
                    p.kill()
                except Exception:
                    pass
        self._terminate_etw_session()

    def _select_target_frames(self, cutoff):
        tmode = self.opts.get("target_mode", "auto")
        extra = self.opts.get("extra", set())
        profiles = set(self.opts.get("profiles", ()))
        recent = [f for f in self.frames if f[0] >= cutoff]
        if not recent:
            return [], {}, ("Waiting for frames (start game or switch to 'All visible presents')...", 0, "")

        by_proc = {}
        for rec in recent:
            _, app, pid, swap, ft_ms, _, _, _ = rec
            key = (pid, app.lower())
            info = by_proc.get(key)
            if info is None:
                c = classify(app, extra)
                prof = f"{c[0]} ({c[1]})" if c else ""
                by_proc[key] = {"pid": pid, "app": app, "profile": prof, "count": 1, "sum_ft": ft_ms, "swap": swap}
            else:
                info["count"] += 1
                info["sum_ft"] += ft_ms

        proc_list = sorted(by_proc.values(), key=lambda d: d["count"], reverse=True)[:8]

        if tmode in ("auto", "auto_fallback"):
            filtered = []
            for rec in recent:
                c = classify(rec[1], extra)
                if c and c[1] == "engine" and (c[0] == "Custom" or not profiles or c[0] in profiles):
                    filtered.append(rec)
            if not filtered:
                if tmode == "auto":
                    return [], proc_list, ("No GameLoop / MuMu engine presents yet (launch a game)", 0, "")
                # Fallback to dominant visible non-protected app so monitor immediately proves live FPS
                visible = [rec for rec in recent if not is_protected(rec[1]) and rec[1].lower() != "rendersmooth.exe"]
                if not visible:
                    return [], proc_list, ("Waiting for visible presents...", 0, "")
                sc_v = {}
                for rec in visible:
                    k = (rec[2], rec[1], rec[3])
                    sc_v[k] = sc_v.get(k, 0) + 1
                bk = max(sc_v.items(), key=lambda kv: kv[1])[0]
                dom = [rec for rec in visible if (rec[2], rec[1], rec[3]) == bk]
                lbl = f"{bk[1]} (PID {bk[0]}) [Desktop live — launch emulator to auto-lock]"
                return dom, proc_list, (lbl, bk[0], bk[1])
        elif tmode.startswith("pid:"):
            try:
                want_pid = int(tmode.split(":", 1)[1])
            except ValueError:
                want_pid = -1
            filtered = [rec for rec in recent if rec[2] == want_pid]
            if not filtered:
                return [], proc_list, (f"Waiting for PID {want_pid} presents...", want_pid, "")
        elif tmode.startswith("name:"):
            want_name = tmode.split(":", 1)[1].strip().lower()
            filtered = [rec for rec in recent if rec[1].lower() == want_name]
            if not filtered:
                return [], proc_list, (f"Waiting for {want_name} presents...", 0, want_name)
        else:  # "all"
            filtered = [rec for rec in recent if not is_protected(rec[1]) and rec[1].lower() != "rendersmooth.exe"]
            if not filtered:
                return [], proc_list, ("Waiting for visible app presents...", 0, "")

        sc_counts = {}
        for rec in filtered:
            k = (rec[2], rec[1], rec[3])
            sc_counts[k] = sc_counts.get(k, 0) + 1
        best_key = max(sc_counts.items(), key=lambda kv: kv[1])[0]
        dom_frames = [rec for rec in filtered if (rec[2], rec[1], rec[3]) == best_key]
        active_label = f"{best_key[1]} (PID {best_key[0]})" if best_key[0] else best_key[1]
        return dom_frames, proc_list, (active_label, best_key[0], best_key[1])

    def run(self):
        cmd = self._build_cmd()
        self.log(f"Starting bundled PresentMon ETW capture ({self.caps.get('version_hint', 'PresentMon')}) · target: {self.target_label}")
        self.q.put(("pm_status", "starting", "Starting bundled PresentMon ETW session..."))
        try:
            cflags = 0x08000000 if IS_WIN else 0
            self.proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=cflags,
            )
        except Exception as e:
            self.q.put(("pm_error", f"Failed to start PresentMon: {e}"))
            return

        t_out = threading.Thread(target=self._read_stdout, args=(self.proc.stdout,), daemon=True)
        t_err = threading.Thread(target=self._read_stderr, args=(self.proc.stderr,), daemon=True)
        t_out.start()
        t_err.start()

        self.q.put(("pm_status", "running", f"Working · Capturing via {self.caps.get('version_hint') or 'Intel PresentMon'}"))
        start_ts = time.perf_counter()
        while not self.stop_ev.is_set():
            if self.proc.poll() is not None:
                err_txt = " | ".join(self.stderr_tail).strip()
                if not err_txt:
                    err_txt = f"PresentMon exited with code {self.proc.returncode}"
                if "admin" in err_txt.lower() or "access" in err_txt.lower() or "privilege" in err_txt.lower():
                    err_txt = "Administrator rights are required for PresentMon ETW capture. Click 'Restart as Admin' and try again."
                self.q.put(("pm_error", err_txt))
                return

            now = time.perf_counter()
            dom_frames, proc_list, target_info = self._select_target_frames(now - 10.0)
            win = dom_frames[-600:]
            ft_vals = [f[4] for f in win]
            ts_vals = [f[0] for f in dom_frames[-180:]]
            drp_vals = [f[5] for f in win]
            modes = [f[6] for f in win[-60:]]
            gpu_vals = [f[7] for f in win[-60:] if f[7] is not None]

            metrics = compute_frame_metrics(ft_vals, ts_vals, drp_vals, modes, gpu_vals)
            if metrics:
                thr = metrics["stutter_thresh"]
                for ft in ft_vals[-12:]:
                    self.ft_hist.append((ft, ft > thr))
                self.fps_hist.append(metrics["fps"])
                metrics["active_target"] = target_info[0]
                metrics["active_pid"] = target_info[1]
                metrics["proc_list"] = proc_list
                metrics["total_seen"] = self.total_frames_seen
                metrics["elapsed_s"] = int(now - start_ts)
                metrics["ft_hist"] = list(self.ft_hist)
                metrics["fps_hist"] = list(self.fps_hist)
                metrics["history_ms"] = list(ft_vals[-300:])
                self.q.put(("pm_stats", metrics))
            else:
                self.q.put(("pm_idle", {
                    "active_target": target_info[0],
                    "proc_list": proc_list,
                    "total_seen": self.total_frames_seen,
                    "elapsed_s": int(now - start_ts),
                    "ft_hist": list(self.ft_hist),
                    "fps_hist": list(self.fps_hist),
                }))
            self.stop_ev.wait(0.35)

        self.stop()
        self.log("PresentMon ETW capture stopped.")
        self.q.put(("pm_status", "stopped", "Monitor stopped."))


# --------------------------------------------------------------------------- diagnosis
def diagnose(custom_exes=(), presentmon_path=""):
    F = []

    def add(sev, title, detail, fix=""):
        F.append({"sev": sev, "title": title, "detail": detail, "fix": fix})

    if not IS_WIN:
        add("BAD", "Unsupported OS", "This tool only works on Windows 10/11.")
        return F, {}

    v = sys.getwindowsversion()
    add("INFO", "Windows", f"Build {v.build}  |  admin rights: {'yes' if is_admin() else 'no'}")

    rc, out = ps(
        "$c=Get-CimInstance Win32_ComputerSystem;$p=Get-CimInstance Win32_Processor|Select-Object -First 1;"
        "('{0}|{1}|{2}|{3}|{4}|{5}' -f $p.Name,$p.NumberOfCores,$p.NumberOfLogicalProcessors,"
        "$c.HypervisorPresent,$p.VirtualizationFirmwareEnabled,[math]::Round($c.TotalPhysicalMemory/1GB,1))"
    )
    parts = out.split("|")
    if len(parts) == 6:
        name, cores, threads, hv, virt, ram = [x.strip() for x in parts]
        add("INFO", "CPU", f"{name}  ({cores} cores / {threads} threads)")
        try:
            add(
                "WARN" if float(ram) < 8 else "OK",
                "RAM",
                f"{ram} GB installed" + ("  - 8 GB or more recommended" if float(ram) < 8 else ""),
            )
        except ValueError:
            pass
        if hv == "True":
            add(
                "WARN",
                "Windows hypervisor is running",
                "Hyper-V / Virtual Machine Platform / Sandbox / VBS owns virtualization, so emulators run nested and "
                "slower, and often show black screens, hangs or virtualization conflicts.",
                "hyperv",
            )
        elif virt != "True":
            add(
                "BAD",
                "CPU virtualization looks disabled",
                "Enable Intel VT-x / AMD SVM in the BIOS. This cannot be changed from Windows.",
            )
        else:
            add("OK", "CPU virtualization", "Enabled and not blocked by the Windows hypervisor.")
    else:
        add("WARN", "Hardware query failed", out[:200])

    mi = reg_get(
        HKLM,
        r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity",
        "Enabled",
    )
    if mi == 1:
        add(
            "WARN",
            "Memory Integrity (Core Isolation) is on",
            "It runs on the hypervisor and can hurt emulator speed. Manual: Windows Security > Device security > Core isolation.",
        )

    rc, out = ps(
        "Get-CimInstance Win32_VideoController | ForEach-Object { '{0}|{1}|{2}' -f $_.Name,$_.DriverVersion,"
        "$(if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')}) }"
    )
    gpus = []
    for line in out.splitlines():
        p = line.split("|")
        if len(p) == 3:
            gpus.append(p)
            sev, extra_txt = "INFO", ""
            try:
                age = (datetime.date.today() - datetime.datetime.strptime(p[2].strip(), "%Y-%m-%d").date()).days
                if age > 365 and not any(x in p[0].lower() for x in ("microsoft", "basic", "virtual")):
                    sev, extra_txt = "WARN", f"  - driver is {age // 30} months old, install a clean current one"
            except ValueError:
                pass
            add(sev, "GPU", f"{p[0]}  driver {p[1]} ({p[2]}){extra_txt}")
    real = [g for g in gpus if not any(x in g[0].lower() for x in ("microsoft", "remote", "virtual", "parsec", "basic", "idd"))]
    hybrid = len(real) >= 2

    rc, out = run(["powercfg", "/getactivescheme"])
    m = re.search(r"\(([^)]+)\)", out)
    plan = m.group(1) if m else out
    low = plan.lower()
    if "saver" in low:
        add("BAD", "Power plan", f"{plan} caps CPU speed hard.", "power")
    elif "high" in low or "ultimate" in low:
        add("OK", "Power plan", plan)
    else:
        add("WARN", "Power plan", f"{plan}: can be slow to ramp clocks, causing frame-time spikes.", "power")

    hags = reg_get(HKLM, r"SYSTEM\CurrentControlSet\Control\GraphicsDrivers", "HwSchMode")
    if hags is not None:
        add("INFO", "Hardware-accelerated GPU scheduling", "On" if hags == 2 else "Off")

    dvr1 = reg_get(HKCU, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled")
    dvr2 = reg_get(HKCU, r"System\GameConfigStore", "GameDVR_Enabled")
    if dvr1 == 1 or dvr2 == 1:
        add("INFO", "Windows Game Bar background capture", "Enabled; disabling can reduce frame-time micro-stutters.", "gamedvr")
    elif dvr1 == 0 and dvr2 == 0:
        add("OK", "Windows Game Bar background capture", "Disabled (cleaner frame pacing).")
    else:
        add("INFO", "Windows Game Bar background capture", "Default Windows setting (optional reversible tweak available).", "gamedvr")

    emus = find_emulators()
    all_exes = list(custom_exes) + [e for v in emus.values() for e in v]
    seen_e = set()
    dedup_exes = []
    for e in all_exes:
        el = e.lower()
        if el not in seen_e:
            seen_e.add(el)
            dedup_exes.append(e)

    for prof, exes in emus.items():
        if not exes:
            add("INFO", prof, "not found (start it once, or use 'Add Exe...' on the Fixes page)")
            continue
        detail = f"{len(exes)} executable(s) found"
        if prof == "MuMu Player":
            detail += "  |  " + mumu_core_label(exes)
            main_exe = next((e for e in exes if Path(e).name.lower() in ("mumuplayer.exe", "nemuplayer.exe")), exes[0])
            rc, ver = ps(f"(Get-Item -LiteralPath '{main_exe}').VersionInfo.ProductVersion")
            if rc == 0 and ver:
                detail += f"  |  version {ver}"
        add("OK", prof, detail)

    if dedup_exes:
        key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        missing = [e for e in dedup_exes if "GpuPreference=2" not in str(reg_get(HKCU, key, e) or "")]
        if missing:
            add(
                "WARN" if hybrid else "INFO",
                "GPU assignment",
                ("Hybrid graphics detected and " if hybrid else "")
                + f"{len(missing)} emulator exe(s) not forced to the high-performance GPU.",
                "gpu_pref",
            )
        else:
            add("OK", "GPU assignment", "Emulators are set to the high-performance GPU.")
        lk = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
        nofso = [e for e in dedup_exes if "DISABLEDXMAXIMIZEDWINDOWEDMODE" not in str(reg_get(HKCU, lk, e) or "")]
        if nofso:
            add(
                "INFO",
                "Fullscreen optimizations",
                "Still enabled for emulator exes; disabling can remove window-mode frame pacing hiccups.",
                "fso",
            )
        else:
            add("OK", "Fullscreen optimizations", "Disabled for emulator exes.")

    if emus.get("MuMu Player"):
        add(
            "INFO",
            "MuMu in-app settings",
            "MuMu's renderer (DirectX vs Vulkan), CPU/RAM allocation and FPS cap are set inside MuMu's own settings. "
            "Use the FPS & Frame Time page to compare DirectX vs Vulkan frame pacing live.",
        )

    pm, pm_bundled = find_presentmon(presentmon_path)
    if pm:
        src_lbl = "Bundled inside RenderSmooth.exe" if pm_bundled else str(pm)
        add("OK", "PresentMon telemetry", f"{src_lbl} — ready for read-only ETW FPS & frame-time capture.")
    else:
        add("WARN", "PresentMon telemetry", "PresentMon.exe not detected.")

    if psutil:
        counts = {}
        for p in psutil.process_iter(["name"]):
            c = classify(p.info["name"] or "")
            if c and c[1] == "engine":
                counts[c[0]] = counts.get(c[0], 0) + 1
        add(
            "INFO",
            "Engine processes running",
            ", ".join(f"{k}: {v}" for k, v in counts.items()) if counts else "none (start a game, then use Live Boost)",
        )
    return F, emus


# --------------------------------------------------------------------------- fixes & live Windows verification
def _exe_reg_fix(bkey, key, builder, exes, undo):
    if not IS_WIN:
        return "requires Windows"
    b = load_backup()
    store = b.setdefault(bkey, {})
    if not undo:
        if not exes:
            return "no emulator executables listed"
        for e in exes:
            if e not in store:
                store[e] = reg_get(HKCU, key, e)
            reg_set(HKCU, key, e, builder(store[e]))
        save_backup(b)
        return f"applied to {len(exes)} exe(s)"
    if not store:
        return "nothing to restore"
    for e, old in list(store.items()):
        reg_del(HKCU, key, e) if old is None else reg_set(HKCU, key, e, old)
    b.pop(bkey, None)
    save_backup(b)
    return "restored previous values"


def fix_gpu_pref(exes, undo=False):
    def build(old):
        parts = [p for p in str(old or "").split(";") if p.strip() and not p.strip().lower().startswith("gpupreference=")]
        parts.append("GpuPreference=2")
        return ";".join(parts) + ";"
    return _exe_reg_fix("gpu_pref", r"Software\Microsoft\DirectX\UserGpuPreferences", build, exes, undo)


def fix_fso(exes, undo=False):
    def build(old):
        toks = [t for t in str(old or "").split() if t != "~"]
        if "DISABLEDXMAXIMIZEDWINDOWEDMODE" not in toks:
            toks.append("DISABLEDXMAXIMIZEDWINDOWEDMODE")
        return "~ " + " ".join(toks)
    return _exe_reg_fix("fso", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers", build, exes, undo)


def fix_gamedvr(exes=None, undo=False):
    if not IS_WIN:
        return "requires Windows"
    b = load_backup()
    dvr_key = r"Software\Microsoft\Windows\CurrentVersion\GameDVR"
    gcs_key = r"System\GameConfigStore"
    if not undo:
        store = b.setdefault("gamedvr", {})
        if "AppCaptureEnabled" not in store:
            store["AppCaptureEnabled"] = reg_get(HKCU, dvr_key, "AppCaptureEnabled")
        if "GameDVR_Enabled" not in store:
            store["GameDVR_Enabled"] = reg_get(HKCU, gcs_key, "GameDVR_Enabled")
        save_backup(b)
        reg_set(HKCU, dvr_key, "AppCaptureEnabled", 0, winreg.REG_DWORD)
        reg_set(HKCU, gcs_key, "GameDVR_Enabled", 0, winreg.REG_DWORD)
        return "Game Bar background capture disabled (backed up)"
    store = b.pop("gamedvr", None)
    if not store:
        return "nothing to restore"
    for val_name, key in (("AppCaptureEnabled", dvr_key), ("GameDVR_Enabled", gcs_key)):
        old = store.get(val_name)
        if old is None:
            reg_del(HKCU, key, val_name)
        else:
            reg_set(HKCU, key, val_name, int(old), winreg.REG_DWORD)
    save_backup(b)
    return "previous Game DVR settings restored"


def fix_power(exes=None, undo=False):
    if not IS_WIN:
        return "requires Windows"
    b = load_backup()
    if not undo:
        rc, out = run(["powercfg", "/getactivescheme"])
        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F-]{27})", out)
        if m and "power" not in b:
            b["power"] = m.group(1)
            save_backup(b)
        rc, out = run(["powercfg", "/setactive", HIGH_PERF_GUID])
        if rc:
            rc, out = run(["powercfg", "-duplicatescheme", HIGH_PERF_GUID])
            m2 = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F-]{27})", out)
            if m2:
                rc, out = run(["powercfg", "/setactive", m2.group(1)])
        return "High performance plan active" if rc == 0 else f"failed: {out}"
    old = b.pop("power", None)
    if old:
        run(["powercfg", "/setactive", old])
        save_backup(b)
        return "previous power plan restored"
    return "nothing to restore"


def fix_hyperv(exes=None, undo=False):
    if not IS_WIN:
        return "requires Windows"
    if not is_admin():
        return "needs administrator rights"
    b = load_backup()
    if not undo:
        rc, out = run(["bcdedit", "/enum", "{current}"])
        m = re.search(r"hypervisorlaunchtype\s+(\w+)", out, re.I)
        b.setdefault("hyperv", m.group(1) if m else "Auto")
        save_backup(b)
        rc, out = run(["bcdedit", "/set", "hypervisorlaunchtype", "off"])
        return (
            "hypervisor disabled at boot - RESTART Windows (WSL2/Docker/Sandbox stop working until undone)"
            if rc == 0
            else f"failed: {out}"
        )
    old = b.pop("hyperv", "Auto")
    rc, out = run(["bcdedit", "/set", "hypervisorlaunchtype", old.lower()])
    save_backup(b)
    return "hypervisor restored - restart Windows" if rc == 0 else f"failed: {out}"


def fix_cache(exes=None, undo=False):
    if undo:
        return "caches rebuild automatically (nothing to undo)"
    la = os.environ.get("LOCALAPPDATA", "")
    if not la:
        return "LOCALAPPDATA not found"
    targets = [r"D3DSCache", r"NVIDIA\DXCache", r"NVIDIA\GLCache", r"AMD\DxCache", r"AMD\GLCache"]
    removed = skipped = 0
    for t in targets:
        d = Path(la) / t
        if not d.is_dir():
            continue
        for f in d.rglob("*"):
            if f.is_file():
                try:
                    f.unlink()
                    removed += 1
                except OSError:
                    skipped += 1
    return f"deleted {removed} Windows GPU shader cache files ({skipped} in use). First launch afterwards may rebuild shaders."


FIXES = {
    "gpu_pref": (
        "Force emulators onto the high-performance GPU",
        "Sets Windows Graphics preference (GpuPreference=2) for GameLoop & MuMu executables.",
        fix_gpu_pref,
        "gpu_pref",
        True,
    ),
    "fso": (
        "Disable fullscreen optimizations for emulator exes",
        "Sets DISABLEDXMAXIMIZEDWINDOWEDMODE on emulator exes to reduce window-mode frame pacing stutters.",
        fix_fso,
        "fso",
        True,
    ),
    "power": (
        "Switch to the High performance power plan",
        "Activates Windows High performance plan so CPU clocks ramp immediately without lag.",
        fix_power,
        "power",
        False,
    ),
    "gamedvr": (
        "Disable Windows Game Bar background capture",
        "Turns off GameDVR background recording to eliminate hidden frame-time micro-stutters.",
        fix_gamedvr,
        "gamedvr",
        False,
    ),
    "hyperv": (
        "Turn off Windows hypervisor at boot (needs admin + restart)",
        "Disables hypervisorlaunchtype for native VT-x/SVM speed. Reversible; affects WSL2/Docker until undone.",
        fix_hyperv,
        "hyperv",
        False,
    ),
    "cache": (
        "Clear Windows GPU driver shader caches",
        "Deletes stale DirectX / NVIDIA / AMD shader cache files (rebuilds cleanly on next launch).",
        fix_cache,
        None,
        False,
    ),
}


def verify_fix_status(key, exes, last_cache_note=""):
    """
    Inspect ACTUAL live Windows state for a fix and return (is_applied, badge_text, tone).
    tone is one of: 'ok', 'warn', 'info', 'muted'.
    """
    if not IS_WIN:
        if key == "cache" and last_cache_note:
            return False, f"CLEARED ({last_cache_note})", "info"
        return False, "WINDOWS ONLY", "muted"

    if key == "gpu_pref":
        if not exes:
            return False, "ADD EXE FIRST", "warn"
        rk = r"Software\Microsoft\DirectX\UserGpuPreferences"
        applied = sum(1 for e in exes if "GpuPreference=2" in str(reg_get(HKCU, rk, e) or ""))
        if applied == len(exes):
            return True, f"APPLIED · WORKING ({applied}/{len(exes)} exe)", "ok"
        if applied > 0:
            return False, f"PARTIAL ({applied}/{len(exes)} exe)", "warn"
        return False, "NOT APPLIED", "muted"

    if key == "fso":
        if not exes:
            return False, "ADD EXE FIRST", "warn"
        lk = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
        applied = sum(1 for e in exes if "DISABLEDXMAXIMIZEDWINDOWEDMODE" in str(reg_get(HKCU, lk, e) or ""))
        if applied == len(exes):
            return True, f"APPLIED · WORKING ({applied}/{len(exes)} exe)", "ok"
        if applied > 0:
            return False, f"PARTIAL ({applied}/{len(exes)} exe)", "warn"
        return False, "NOT APPLIED", "muted"

    if key == "power":
        rc, out = run(["powercfg", "/getactivescheme"])
        m = re.search(r"\(([^)]+)\)", out)
        plan = m.group(1) if m else (out[:28] or "Unknown")
        low = plan.lower()
        if "high" in low or "ultimate" in low:
            return True, f"APPLIED · WORKING ({plan[:20]})", "ok"
        return False, f"NOT APPLIED ({plan[:20]})", "warn"

    if key == "gamedvr":
        dvr1 = reg_get(HKCU, r"Software\Microsoft\Windows\CurrentVersion\GameDVR", "AppCaptureEnabled")
        dvr2 = reg_get(HKCU, r"System\GameConfigStore", "GameDVR_Enabled")
        if dvr1 == 0 and dvr2 == 0:
            return True, "APPLIED · WORKING", "ok"
        return False, "NOT APPLIED", "muted"

    if key == "hyperv":
        if not is_admin():
            return False, "NEEDS ADMIN", "warn"
        rc, out = run(["bcdedit", "/enum", "{current}"])
        m = re.search(r"hypervisorlaunchtype\s+(\w+)", out, re.I)
        val = m.group(1) if m else "Auto"
        if val.lower() == "off":
            return True, "APPLIED · WORKING (reboot if pending)", "ok"
        return False, f"NOT APPLIED ({val})", "muted"

    if key == "cache":
        if last_cache_note:
            return False, f"CLEARED ({last_cache_note})", "info"
        return False, "READY TO CLEAR", "info"

    return False, "READY", "muted"


def check_all_fixes_status(exes, last_cache_note=""):
    return {k: verify_fix_status(k, exes, last_cache_note) for k in FIXES}


# --------------------------------------------------------------------------- live booster
class PTS(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]


def disable_power_throttling(pid):
    """Opt a process out of EcoQoS / execution-speed throttling (matters on Win11 + hybrid CPUs)."""
    if not IS_WIN:
        return False
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k32.SetProcessInformation.restype = wintypes.BOOL
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle.restype = wintypes.BOOL
        h = k32.OpenProcess(0x0200, False, int(pid))
        if not h:
            return False
        try:
            st = PTS(1, 1, 0)
            ok = k32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))
            return bool(ok)
        finally:
            k32.CloseHandle(h)
    except Exception:
        return False


class Booster(threading.Thread):
    def __init__(self, q, opts):
        super().__init__(daemon=True)
        self.q, self.opts = q, opts
        self.stop_ev = threading.Event()
        self.boosted = {}   # pid -> (orig_nice, name, profile, ecoqos_ok)
        self.lowered = {}   # pid -> (orig_nice, name, cpu_at_lower)
        self.hitches = deque(maxlen=5000)
        self.cores = (psutil.cpu_count() if psutil else 1) or 1
        self.profiles = set(opts["profiles"])
        self.extra = {n.strip().lower() for n in opts.get("extra", []) if n.strip()}

    def update_opts(self, profiles=None, boost=None, lower=None):
        if profiles is not None:
            self.profiles = set(profiles)
        if boost is not None:
            self.opts["boost"] = bool(boost)
        if lower is not None:
            self.opts["lower"] = bool(lower)

    def log(self, m):
        self.q.put(("log", m))

    def _jitter(self):
        while not self.stop_ev.is_set():
            t = time.perf_counter()
            time.sleep(0.016)
            over = (time.perf_counter() - t) * 1000.0 - 16.0
            if over > 10.0:
                self.hitches.append((time.time(), over))

    def run(self):
        threading.Thread(target=self._jitter, daemon=True).start()
        self.log(f"Live Boost started for: {', '.join(sorted(self.profiles)) or 'custom names only'}")
        tick = 0
        while not self.stop_ev.is_set():
            try:
                self._cycle(tick)
            except Exception as e:
                self.log(f"booster error: {e}")
            tick += 1
            self.stop_ev.wait(1.0)
        self._restore()
        self.log("Live Boost stopped, priorities restored.")
        self.q.put(("booster_stopped",))

    def _cycle(self, tick):
        if not psutil:
            return
        eng_cpu = 0.0
        eng_mem = 0
        counts = {}
        engine_rows = []
        alive_pids = set()
        my_pid = os.getpid()

        for p in psutil.process_iter(["pid", "name", "cpu_percent", "memory_info"]):
            try:
                pid = p.info["pid"]
                name = (p.info["name"] or "").lower()
                if not name or is_protected(name):
                    continue
                c = classify(name, self.extra)
                cpu = (p.info["cpu_percent"] or 0.0) / self.cores
                rss = p.info["memory_info"].rss if p.info["memory_info"] else 0
                if c and c[1] == "engine" and (c[0] == "Custom" or c[0] in self.profiles):
                    alive_pids.add(pid)
                    counts[c[0]] = counts.get(c[0], 0) + 1
                    eng_cpu += cpu
                    eng_mem += rss
                    eco_ok = None
                    if self.opts["boost"] and pid not in self.boosted:
                        orig = p.nice()
                        if orig != psutil.HIGH_PRIORITY_CLASS:
                            p.nice(psutil.HIGH_PRIORITY_CLASS)
                        eco_ok = disable_power_throttling(pid)
                        self.boosted[pid] = (orig, name, c[0], eco_ok)
                        self.log(
                            f"boosted {name} [{c[0]}] pid {pid}: High priority, "
                            f"power-throttling opt-out {'ok' if eco_ok else 'n/a'}"
                        )
                    elif not self.opts["boost"] and pid in self.boosted:
                        rec = self.boosted.pop(pid)
                        try:
                            p.nice(rec[0])
                        except Exception:
                            pass
                        self.log(f"restored priority for {name} pid {pid} (Engine boost unchecked)")
                    boost_rec = self.boosted.get(pid)
                    try:
                        nice_now = p.nice()
                    except Exception:
                        nice_now = None
                    prio_label = (
                        "High"
                        if nice_now == getattr(psutil, "HIGH_PRIORITY_CLASS", 128)
                        else ("Normal" if nice_now == getattr(psutil, "NORMAL_PRIORITY_CLASS", 32) else str(nice_now))
                    )
                    eco_txt = (
                        "Opted out"
                        if (boost_rec and boost_rec[3])
                        else ("Attempted" if boost_rec else ("Standby" if self.opts["boost"] else "Off"))
                    )
                    engine_rows.append({
                        "pid": pid,
                        "name": name,
                        "profile": c[0],
                        "priority": prio_label,
                        "ecoqos": eco_txt,
                        "cpu": cpu,
                        "ram_mb": rss / (1024 * 1024),
                    })
                elif (
                    c is None
                    and self.opts["lower"]
                    and tick % 2 == 0
                    and cpu > 8.0
                    and pid != my_pid
                    and pid not in self.boosted
                    and pid not in self.lowered
                    and p.nice() == psutil.NORMAL_PRIORITY_CLASS
                ):
                    p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                    self.lowered[pid] = (psutil.NORMAL_PRIORITY_CLASS, name, cpu)
                    self.log(f"lowered background {name} (pid {pid}, {cpu:.0f}% CPU)")
                elif not self.opts["lower"] and pid in self.lowered:
                    rec = self.lowered.pop(pid)
                    try:
                        p.nice(rec[0])
                    except Exception:
                        pass
                    self.log(f"restored background priority for {name} pid {pid}")
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        for pid in list(self.boosted.keys()):
            if pid not in alive_pids:
                self.boosted.pop(pid, None)
        for pid in list(self.lowered.keys()):
            if pid not in alive_pids:
                try:
                    psutil.Process(pid)
                except Exception:
                    self.lowered.pop(pid, None)

        now = time.time()
        recent = [o for t, o in self.hitches if now - t < 60.0]
        vm = psutil.virtual_memory()
        self.q.put((
            "stats",
            {
                "total": psutil.cpu_percent(None),
                "ram": vm.percent,
                "ram_used_gb": vm.used / (1024 ** 3),
                "ram_total_gb": vm.total / (1024 ** 3),
                "eng_cpu": eng_cpu,
                "counts": counts,
                "eng_mem": eng_mem,
                "hitches": len(recent),
                "worst": max(recent) if recent else 0.0,
                "boosted": len(self.boosted),
                "lowered": len(self.lowered),
                "engines": engine_rows,
            },
        ))

    def _restore(self):
        for store in (self.boosted, self.lowered):
            for pid, rec in list(store.items()):
                orig = rec[0] if isinstance(rec, tuple) else rec
                try:
                    psutil.Process(pid).nice(orig)
                except Exception:
                    pass
            store.clear()


# --------------------------------------------------------------------------- custom widgets & helpers
def _hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _blend_hex(c1, c2, t):
    r1, g1, b1 = _hex_to_rgb(c1)
    r2, g2, b2 = _hex_to_rgb(c2)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02x}{g:02x}{b:02x}"


def bind_mousewheel(widget, target_widget):
    """Attach smooth Windows mousewheel scrolling on a canvas/list/text widget."""
    def _on_wheel(e):
        try:
            delta = int(getattr(e, "delta", 0))
            if delta == 0:
                return None
            step = -int(delta / 120) if abs(delta) >= 120 else (-1 if delta > 0 else 1)
            if step == 0:
                step = -1 if delta > 0 else 1
            target_widget.yview_scroll(step * 2, "units")
            return "break"
        except Exception:
            return None

    widget.bind("<MouseWheel>", _on_wheel, add="+")


class PrimaryButton(tk.Label):
    """Crisp flat Tailwind-style button using tk.Label (100% reliable dark colors on Windows 10/11)."""

    def __init__(self, parent, text, command, variant="primary", padx=13, pady=6):
        self.variant = variant
        self.command = command
        self.enabled = True
        self._text = text
        bg, fg, hov, bd = self._palette(variant)
        super().__init__(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            activebackground=hov,
            activeforeground=fg,
            font=("Segoe UI", 9, "bold"),
            padx=padx,
            pady=pady,
            cursor="hand2",
            highlightthickness=1,
            highlightbackground=bd,
            highlightcolor=bd,
        )
        self._bg, self._fg, self._hov, self._bd = bg, fg, hov, bd
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)

    @staticmethod
    def _palette(variant):
        if variant == "primary":
            return PRIMARY, ON_PRIMARY, PRIMARY_GLOW, PRIMARY_GLOW
        if variant == "teal":
            return SECONDARY_CONTAINER, ON_SECONDARY_CONTAINER, "#0D4A46", SECONDARY
        if variant == "danger":
            return ERROR_CONTAINER, ON_ERROR_CONTAINER, "#6B0E2B", "#9F1239"
        if variant == "ok":
            return SUCCESS_CONTAINER, ON_SUCCESS_CONTAINER, "#0A7556", "#10B981"
        # ghost / secondary
        return SURFACE_CONTAINER_HIGH, ON_SURFACE, "#2F234D", OUTLINE

    def config(self, cnf=None, **kw):
        if "text" in kw:
            self._text = kw["text"]
        if "variant" in kw:
            self.variant = kw.pop("variant")
            self._bg, self._fg, self._hov, self._bd = self._palette(self.variant)
            kw.setdefault("bg", self._bg)
            kw.setdefault("fg", self._fg)
            kw.setdefault("highlightbackground", self._bd)
        if "state" in kw:
            st = kw.pop("state")
            self.enabled = (st != "disabled")
            if not self.enabled:
                kw["bg"] = SURFACE_CONTAINER
                kw["fg"] = TEXT_MUTED
                kw["cursor"] = "arrow"
            else:
                kw["bg"] = self._bg
                kw["fg"] = self._fg
                kw["cursor"] = "hand2"
        return super().config(cnf, **kw)

    configure = config

    def _on_enter(self, _e):
        if self.enabled:
            super().config(bg=self._hov, highlightbackground=PRIMARY_GLOW if self.variant == "ghost" else self._fg)

    def _on_leave(self, _e):
        if self.enabled:
            super().config(bg=self._bg, highlightbackground=self._bd)

    def _on_click(self, _e):
        if self.enabled and self.command:
            self.command()


class StatusBadge(tk.Label):
    """Crisp Tailwind-container status pill."""

    def __init__(self, parent, text="", tone="muted", font_size=8):
        bg, fg, bd = TONE_STYLES.get(tone, TONE_STYLES["muted"])
        super().__init__(
            parent,
            text=text,
            bg=bg,
            fg=fg,
            font=("Segoe UI", font_size, "bold"),
            padx=9,
            pady=3,
            highlightthickness=1,
            highlightbackground=bd,
            highlightcolor=bd,
        )
        self._tone = tone

    def set_status(self, text, tone="muted"):
        bg, fg, bd = TONE_STYLES.get(tone, TONE_STYLES["muted"])
        self._tone = tone
        super().config(text=text, bg=bg, fg=fg, highlightbackground=bd, highlightcolor=bd)


class SmoothCheckBox(tk.Frame):
    """
    Custom high-contrast interactive checkbox widget — 100% reliable on Windows 10/11
    and all DPI scales, with a crisp drawn checkmark and live WORKING / APPLIED status badge!
    Replaces flaky ttk 'clam' TCheckbutton dark indicators completely.
    """

    def __init__(
        self,
        parent,
        text,
        checked=False,
        command=None,
        bg=SURFACE_CONTAINER,
        font_size=9,
        show_status=True,
        initial_status="OFF",
        initial_tone="muted",
        wraplength=0,
    ):
        super().__init__(parent, bg=bg, cursor="hand2")
        self._bg = bg
        self._text = text
        self._command = command
        self._hover = False
        self.var = tk.BooleanVar(value=bool(checked))

        self.box_canvas = tk.Canvas(
            self,
            width=24,
            height=24,
            bg=bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
            takefocus=1,
        )
        self.box_canvas.pack(side="left", padx=(0, 8))

        self.lbl_text = tk.Label(
            self,
            text=text,
            bg=bg,
            fg=ON_SURFACE if checked else ON_SURFACE_VARIANT,
            font=("Segoe UI", font_size, "bold" if checked else "normal"),
            anchor="w",
            justify="left",
            wraplength=wraplength,
            cursor="hand2",
        )
        self.lbl_text.pack(side="left", fill="x", expand=True)

        self.status_badge = None
        if show_status:
            self.status_badge = StatusBadge(self, text=initial_status, tone=initial_tone, font_size=8)
            self.status_badge.pack(side="right", padx=(10, 0))

        for w in (self, self.box_canvas, self.lbl_text):
            w.bind("<Button-1>", self._clicked)
            w.bind("<Enter>", lambda _e: self._set_hover(True))
            w.bind("<Leave>", lambda _e: self._set_hover(False))
        self.box_canvas.bind("<space>", self._clicked)
        self.box_canvas.bind("<Return>", self._clicked)

        self._draw_box()

    def _set_hover(self, state):
        self._hover = bool(state)
        self._draw_box()

    def _clicked(self, _e=None):
        new_val = not bool(self.var.get())
        self.var.set(new_val)
        self._draw_box()
        if self._command:
            self._command(new_val)
        return "break"

    def toggle(self):
        return self._clicked()

    def get(self):
        return bool(self.var.get())

    def set(self, val, notify=False):
        val = bool(val)
        changed = (val != bool(self.var.get()))
        self.var.set(val)
        self._draw_box()
        if notify and changed and self._command:
            self._command(val)

    def set_label(self, text):
        self._text = text
        self.lbl_text.config(text=text)

    def set_status(self, text, tone="muted"):
        if self.status_badge is not None:
            self.status_badge.set_status(text, tone)

    def set_card_bg(self, bg):
        self._bg = bg
        super().config(bg=bg)
        self.box_canvas.config(bg=bg)
        self.lbl_text.config(bg=bg)
        self._draw_box()

    def _draw_box(self):
        c = self.box_canvas
        c.delete("all")
        checked = bool(self.var.get())
        if checked:
            fill_c = PRIMARY_GLOW if self._hover else PRIMARY
            outline_c = ON_PRIMARY if self._hover else ACCENT_LAVENDER
            c.create_rectangle(2, 2, 22, 22, fill=fill_c, outline=outline_c, width=2)
            # Bold high-contrast white checkmark
            c.create_line(6, 12, 10, 17, 18, 7, fill="#FFFFFF", width=3, capstyle="round", joinstyle="round")
            self.lbl_text.config(fg=ON_SURFACE, font=("Segoe UI", 9, "bold"))
        else:
            fill_c = SURFACE_CONTAINER_HIGH if self._hover else BG_INPUT
            outline_c = PRIMARY_GLOW if self._hover else "#5A4A7A"
            c.create_rectangle(2, 2, 22, 22, fill=fill_c, outline=outline_c, width=2)
            self.lbl_text.config(
                fg=ON_PRIMARY_CONTAINER if self._hover else ON_SURFACE_VARIANT,
                font=("Segoe UI", 9, "normal"),
            )


class SidebarNavItem(tk.Frame):
    """Render Smooth 3.0 left-sidebar navigation item with active violet glow bar & live badge."""

    def __init__(self, parent, key, icon, label, on_click):
        super().__init__(parent, bg=SURFACE_CONTAINER_LOW, cursor="hand2")
        self.key = key
        self.icon = icon
        self.label_text = label
        self.on_click = on_click
        self.active = False
        self._hover = False
        self._badge_text = ""
        self._badge_tone = "muted"

        self.inner = tk.Frame(self, bg=SURFACE_CONTAINER_LOW, padx=10, pady=8, cursor="hand2")
        self.inner.pack(fill="x", pady=1)

        self.accent_bar = tk.Frame(self.inner, width=3, height=22, bg=SURFACE_CONTAINER_LOW, cursor="hand2")
        self.accent_bar.pack(side="left", padx=(0, 8))

        self.icon_lbl = tk.Label(
            self.inner, text=icon, width=2, bg=SURFACE_CONTAINER_LOW, fg=ACCENT_LAVENDER,
            font=("Segoe UI", 10, "bold"), cursor="hand2",
        )
        self.icon_lbl.pack(side="left", padx=(0, 6))

        self.txt_lbl = tk.Label(
            self.inner, text=label, bg=SURFACE_CONTAINER_LOW, fg=ON_SURFACE_VARIANT,
            font=("Segoe UI", 10), anchor="w", cursor="hand2",
        )
        self.txt_lbl.pack(side="left", fill="x", expand=True)

        self.badge_lbl = tk.Label(
            self.inner, text="", bg=SURFACE_CONTAINER_LOW, fg=ACCENT_LAVENDER,
            font=("Segoe UI", 7, "bold"), padx=4, cursor="hand2",
        )
        self.badge_lbl.pack(side="right")

        for w in (self, self.inner, self.accent_bar, self.icon_lbl, self.txt_lbl, self.badge_lbl):
            w.bind("<Button-1>", lambda _e, k=key: self.on_click(k))
            w.bind("<Enter>", lambda _e: self._set_hover(True))
            w.bind("<Leave>", lambda _e: self._set_hover(False))

    def _set_hover(self, val):
        self._hover = val
        self._render()

    def set_active(self, active):
        self.active = bool(active)
        self._render()

    def set_badge(self, text="", tone="violet"):
        self._badge_text = text
        self._badge_tone = tone
        self._render()

    def _render(self):
        if self.active:
            bg = PRIMARY_CONTAINER
            bar_c = PRIMARY_GLOW
            fg = ON_PRIMARY_CONTAINER
            ic_fg = ACCENT_LAVENDER
            fnt = ("Segoe UI", 10, "bold")
        elif self._hover:
            bg = SURFACE_CONTAINER
            bar_c = OUTLINE
            fg = ON_SURFACE
            ic_fg = ACCENT_LAVENDER
            fnt = ("Segoe UI", 10, "bold")
        else:
            bg = SURFACE_CONTAINER_LOW
            bar_c = SURFACE_CONTAINER_LOW
            fg = ON_SURFACE_VARIANT
            ic_fg = ON_SURFACE_VARIANT
            fnt = ("Segoe UI", 10)

        super().config(bg=SURFACE_CONTAINER_LOW)
        self.inner.config(bg=bg)
        self.accent_bar.config(bg=bar_c)
        self.icon_lbl.config(bg=bg, fg=ic_fg)
        self.txt_lbl.config(bg=bg, fg=fg, font=fnt)
        if self._badge_text:
            b_bg, b_fg, _ = TONE_STYLES.get(self._badge_tone, TONE_STYLES["violet"])
            self.badge_lbl.config(text=self._badge_text, bg=b_bg, fg=b_fg, padx=5, pady=1)
        else:
            self.badge_lbl.config(text="", bg=bg, padx=0, pady=0)


class ScrollablePage(tk.Frame):
    """Smooth mousewheel-scrollable page container for clean smaller-screen fit."""

    def __init__(self, parent, bg=SURFACE):
        super().__init__(parent, bg=bg)
        self.bg = bg
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vsb = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.inner = tk.Frame(self.canvas, bg=bg)

        self._win_id = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.canvas.configure(yscrollcommand=self.vsb.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.vsb.grid(row=0, column=1, sticky="ns")

        self.inner.bind("<Configure>", self._on_inner_cfg)
        self.canvas.bind("<Configure>", self._on_canvas_cfg)
        bind_mousewheel(self.canvas, self.canvas)
        bind_mousewheel(self.inner, self.canvas)

    def _on_inner_cfg(self, _e=None):
        try:
            self.canvas.configure(scrollregion=self.canvas.bbox("all"))
        except Exception:
            pass

    def _on_canvas_cfg(self, e):
        try:
            self.canvas.itemconfigure(self._win_id, width=e.width)
        except Exception:
            pass

    def bind_scroll_children(self):
        def _walk(w):
            bind_mousewheel(w, self.canvas)
            for ch in w.winfo_children():
                _walk(ch)
        _walk(self.inner)


# --------------------------------------------------------------------------- main application
class TopNavItem(tk.Frame):
    """Stitch 'floating pill' navigation tab: label with a violet underline when active."""

    def __init__(self, parent, key, label, on_click):
        super().__init__(parent, bg=SURFACE_CONTAINER_LOW, cursor="hand2")
        self.key = key
        self.on_click = on_click
        self.active = False
        self.lbl = tk.Label(self, text=label, bg=SURFACE_CONTAINER_LOW, fg=ON_SURFACE_VARIANT,
                            font=("Segoe UI", 10), padx=12, pady=6, cursor="hand2")
        self.lbl.pack(fill="x")
        self.bar = tk.Frame(self, height=2, bg=SURFACE_CONTAINER_LOW)
        self.bar.pack(fill="x", padx=10)
        for w in (self, self.lbl, self.bar):
            w.bind("<Button-1>", lambda _e: self.on_click(self.key))
            w.bind("<Enter>", lambda _e: self._hover(True))
            w.bind("<Leave>", lambda _e: self._hover(False))

    def _hover(self, on):
        if not self.active:
            self.lbl.config(fg=ON_SURFACE if on else ON_SURFACE_VARIANT)

    def set_active(self, on):
        self.active = bool(on)
        self.lbl.config(fg=ON_SURFACE if on else ON_SURFACE_VARIANT,
                        font=("Segoe UI", 10, "bold") if on else ("Segoe UI", 10))
        self.bar.config(bg=PRIMARY_GLOW if on else SURFACE_CONTAINER_LOW)


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP} {VERSION}  ·  by {DEV}  ({HANDLE_TAG})")
        self.configure(bg=SURFACE)
        try:
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        except Exception:
            sw, sh = 1280, 760
        win_w = min(1220, max(960, sw - 64))
        win_h = min(790, max(600, sh - 76))
        pos_x = max(0, (sw - win_w) // 2)
        pos_y = max(0, (sh - win_h) // 2 - 12)
        self.geometry(f"{win_w}x{win_h}+{pos_x}+{pos_y}")
        self.minsize(min(980, max(860, sw - 40)), min(630, max(560, sh - 60)))

        self.q = queue.Queue()
        self.cfg = load_config()
        self.findings = []
        self.detected_exes = []
        self.fix_status_map = {}
        self.custom_exes = list(self.cfg.get("custom_exes", []))
        self.last_cache_note = self.cfg.get("last_cache_clear", "")
        self.booster = None
        self.pm_monitor = None
        self.pm_path, self.pm_is_bundled = find_presentmon(self.cfg.get("presentmon_path", ""))
        self.pm_last_stats = None
        self.pm_csv_rows = deque(maxlen=5000)
        self.diag_filter = "all"
        self._health_score = 100
        self._last_live_stats = {
            "total": 0.0, "ram": 0.0, "ram_used_gb": 0.0, "ram_total_gb": 0.0,
            "eng_cpu": 0.0, "counts": {}, "eng_mem": 0, "hitches": 0,
            "worst": 0.0, "boosted": 0, "lowered": 0, "engines": [],
        }
        self._auto_boost_tried = False
        self._closing = False
        self._busy_fixes = set()

        # Rolling graph buffers
        self.hist_total = deque([0.0] * 90, maxlen=90)
        self.hist_eng = deque([0.0] * 90, maxlen=90)
        self.pm_ft_hist = deque(maxlen=120)
        self.pm_fps_hist = deque(maxlen=90)

        # Image references (prevent GC)
        self._window_icon = None
        self._side_logo_img = None
        self._home_logo_img = None
        self._home_banner_img = None
        self._stage = None
        self.theme_cards = {}
        self._theme_previews = {}
        self.theme_id = self.cfg.get("theme_id", DEFAULT_THEME)
        if self.theme_id not in THEME_BY_ID:
            self.theme_id = DEFAULT_THEME
        try:
            self.theme_dim = max(0.0, min(0.85, float(self.cfg.get("theme_dim", DEFAULT_THEME_DIM))))
        except (TypeError, ValueError):
            self.theme_dim = DEFAULT_THEME_DIM

        # Widget registries (populated in _build_*_page)
        self.nav_items = {}
        self.pages = {}
        self.fix_cbs = {}
        self.fix_cards = {}
        self.fix_sublabels = {}
        self.home_fix_cbs = {}

        self._setup_fonts()
        self._setup_styles()
        self._set_icon()
        self._build_ui()
        self._apply_dark_titlebar()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._bind_exit_handlers()

        # Sync initial live Windows fix state immediately, then run full diagnosis
        self.after(60, self._sync_fix_status_async)
        self.after(90, self._poll)
        self.after(140, self._refresh_target_procs)
        self.run_diagnosis()
        if self.cfg.get("auto_boost", False):
            self.after(1800, self._maybe_auto_boost)

    def _setup_fonts(self):
        avail = set(tkfont.families())
        self.f_ui = "Segoe UI" if "Segoe UI" in avail else "TkDefaultFont"
        self.f_mono = "Consolas" if "Consolas" in avail else ("DejaVu Sans Mono" if "DejaVu Sans Mono" in avail else "Courier")

    def _setup_styles(self):
        self.option_add("*TCombobox*Listbox.background", SURFACE_CONTAINER_HIGH)
        self.option_add("*TCombobox*Listbox.foreground", ON_SURFACE)
        self.option_add("*TCombobox*Listbox.selectBackground", PRIMARY)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.option_add("*TCombobox*Listbox.font", f"{{{self.f_ui}}} 9")

        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass

        st.configure(".", background=SURFACE, foreground=ON_SURFACE, font=(self.f_ui, 9))
        st.configure("TFrame", background=SURFACE)
        st.configure("TLabel", background=SURFACE, foreground=ON_SURFACE)

        st.configure(
            "TEntry",
            fieldbackground=BG_INPUT,
            foreground=ON_SURFACE,
            insertcolor=ON_SURFACE,
            bordercolor=OUTLINE,
            lightcolor=OUTLINE,
            darkcolor=OUTLINE,
            padding=5,
        )
        st.map("TEntry", bordercolor=[("focus", PRIMARY_GLOW)], fieldbackground=[("focus", BG_INPUT)])

        st.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=SURFACE_CONTAINER_HIGH,
            foreground=ON_SURFACE,
            arrowcolor=ACCENT_LAVENDER,
            bordercolor=OUTLINE,
            lightcolor=OUTLINE,
            darkcolor=OUTLINE,
            padding=4,
        )
        st.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            foreground=[("readonly", ON_SURFACE)],
            bordercolor=[("focus", PRIMARY_GLOW)],
            background=[("active", BG_HOVER)],
        )

        st.configure(
            "Treeview",
            background=SURFACE_CONTAINER,
            fieldbackground=SURFACE_CONTAINER,
            foreground=ON_SURFACE,
            bordercolor=OUTLINE_VARIANT,
            lightcolor=OUTLINE_VARIANT,
            darkcolor=OUTLINE_VARIANT,
            rowheight=30,
            font=(self.f_ui, 9),
        )
        st.map(
            "Treeview",
            background=[("selected", PRIMARY_CONTAINER)],
            foreground=[("selected", ON_PRIMARY_CONTAINER)],
        )
        st.configure(
            "Treeview.Heading",
            background=SURFACE_CONTAINER_HIGH,
            foreground=ACCENT_LAVENDER,
            bordercolor=OUTLINE_VARIANT,
            lightcolor=SURFACE_CONTAINER_HIGH,
            darkcolor=SURFACE_CONTAINER_HIGH,
            padding=(8, 6),
            font=(self.f_ui, 9, "bold"),
            relief="flat",
        )
        st.map("Treeview.Heading", background=[("active", BG_HOVER)])

        st.configure(
            "Vertical.TScrollbar",
            background="#352556",
            troughcolor=SURFACE_CONTAINER_LOW,
            bordercolor=SURFACE_CONTAINER_LOW,
            arrowcolor=ON_SURFACE_VARIANT,
            relief="flat",
        )
        st.map("Vertical.TScrollbar", background=[("active", PRIMARY_GLOW), ("pressed", ACCENT_LAVENDER)])

    def _set_icon(self):
        try:
            ico = asset("logo.ico")
            if IS_WIN and ico.exists():
                self.iconbitmap(str(ico))
            p64 = asset("logo_64.png")
            p_orig = asset("logo.png")
            if p64.exists():
                self._window_icon = tk.PhotoImage(file=str(p64))
                self.iconphoto(True, self._window_icon)
            elif p_orig.exists():
                img = tk.PhotoImage(file=str(p_orig))
                self.iconphoto(True, img)
                step = max(1, img.width() // 64)
                self._window_icon = img.subsample(step, step)
        except Exception:
            pass

    def _bind_exit_handlers(self):
        def _cleanup():
            try:
                if self.pm_monitor and self.pm_monitor.is_alive():
                    self.pm_monitor.stop()
            except Exception:
                pass
            try:
                if self.booster and self.booster.is_alive():
                    self.booster.stop_ev.set()
                    self.booster.join(timeout=2.0)
            except Exception:
                pass
        self._cleanup_all = _cleanup
        atexit.register(_cleanup)
        for sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
            if sig is not None:
                try:
                    signal.signal(sig, lambda *_: self.after(0, self._close))
                except Exception:
                    pass

    def _apply_dark_titlebar(self):
        apply_dark_titlebar(self)

    # ---- shared UI builders
    def _card(self, parent, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=14, pady=12):
        return tk.Frame(
            parent,
            bg=bg,
            padx=padx,
            pady=pady,
            highlightthickness=1,
            highlightbackground=border,
            highlightcolor=border,
        )

    def _metric_tile(self, parent, title, accent=INFO):
        box = self._card(parent, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=13, pady=10)
        lbl_t = tk.Label(box, text=title.upper(), bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                         font=(self.f_ui, 8, "bold"), anchor="w")
        lbl_t.pack(fill="x")
        lbl_v = tk.Label(box, text="--", bg=SURFACE_CONTAINER, fg=accent,
                         font=(self.f_mono, 19, "bold"), anchor="w")
        lbl_v.pack(fill="x", pady=(2, 0))
        lbl_s = tk.Label(box, text="", bg=SURFACE_CONTAINER, fg=TEXT_MUTED,
                         font=(self.f_ui, 8), anchor="w")
        lbl_s.pack(fill="x", pady=(2, 0))
        return box, lbl_v, lbl_s

    def _styled_listbox(self, parent, **kw):
        return tk.Listbox(
            parent,
            bg=BG_INPUT,
            fg=ON_SURFACE,
            selectbackground=PRIMARY_CONTAINER,
            selectforeground=ON_PRIMARY_CONTAINER,
            highlightthickness=1,
            highlightbackground=OUTLINE_VARIANT,
            highlightcolor=PRIMARY_GLOW,
            relief="flat",
            activestyle="none",
            font=(self.f_mono, 9),
            **kw,
        )

    def _page_heading(self, parent, title, subtitle):
        # grid, not pack: the page frame also grids its cards (mixing pack+grid in one master raises TclError)
        hdr = tk.Frame(parent, bg=SURFACE)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tk.Label(hdr, text=title, bg=SURFACE, fg=ON_SURFACE,
                 font=(self.f_ui, 17, "bold"), anchor="w").pack(anchor="w")
        tk.Label(hdr, text=subtitle, bg=SURFACE, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 9), anchor="w").pack(anchor="w", pady=(2, 0))
        return hdr

    # ========================================================================= SHELL (SIDEBAR + WORKSPACE)
    def _build_ui(self):
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        shell = tk.Frame(self, bg=SURFACE)
        shell.grid(row=0, column=0, sticky="nsew")
        shell.grid_rowconfigure(1, weight=1)
        shell.grid_columnconfigure(0, weight=1)

        self._build_sidebar(shell)   # top floating pill navigation (row 0)
        self._build_workspace(shell)  # page area (row 1)
        self._build_footer(shell)     # safety strip (row 2)

        self._switch_page("home")

    def _build_sidebar(self, parent):
        """Top navigation pill (Stitch design). Kept under the old name so existing hooks keep working."""
        bar = tk.Frame(parent, bg=SURFACE_CONTAINER_LOW, highlightthickness=1,
                       highlightbackground=OUTLINE_VARIANT)
        bar.grid(row=0, column=0, sticky="ew", padx=24, pady=(14, 0))

        left = tk.Frame(bar, bg=SURFACE_CONTAINER_LOW)
        left.pack(side="left", padx=(12, 6), pady=6)
        logo_shown = False
        try:
            lp = asset("logo_40.png")
            if not lp.exists():
                lp = asset("logo_64.png")
            if lp.exists():
                img = tk.PhotoImage(file=str(lp))
                if img.width() > 38:
                    step = max(1, img.width() // 36)
                    img = img.subsample(step, step)
                self._side_logo_img = img
                tk.Label(left, image=self._side_logo_img, bg=SURFACE_CONTAINER_LOW).pack(side="left", padx=(0, 8))
                logo_shown = True
        except Exception:
            logo_shown = False
        if not logo_shown:
            tk.Label(left, text="RS", bg=PRIMARY, fg=ON_PRIMARY, font=(self.f_ui, 10, "bold"),
                     padx=4, pady=2).pack(side="left", padx=(0, 8))
        tk.Label(left, text="RENDER SMOOTH", bg=SURFACE_CONTAINER_LOW, fg=ON_SURFACE,
                 font=(self.f_ui, 11, "bold")).pack(side="left")
        StatusBadge(left, text=f"v{VERSION}", tone="violet", font_size=7).pack(side="left", padx=(8, 0))

        right = tk.Frame(bar, bg=SURFACE_CONTAINER_LOW)
        right.pack(side="right", padx=(6, 12), pady=6)
        self.sb_admin_badge = StatusBadge(right, text="ADMINISTRATOR", tone="ok", font_size=7)
        self.sb_admin_badge.pack(side="right", padx=(8, 0))
        self.btn_admin = PrimaryButton(right, "Restart as Admin", self._admin, variant="primary", padx=10, pady=4)
        set_item = TopNavItem(right, "settings", "⚙  Settings", self._switch_page)
        set_item.pack(side="right", padx=(4, 0))
        self.nav_items["settings"] = set_item

        nav = tk.Frame(bar, bg=SURFACE_CONTAINER_LOW)
        nav.pack(side="left", fill="x", expand=True)
        inner = tk.Frame(nav, bg=SURFACE_CONTAINER_LOW)
        inner.pack(expand=True)
        for key, label in (("home", "Home"), ("diagnose", "Diagnose"), ("fps", "FPS & Frame Time"),
                           ("fixes", "Fixes"), ("live", "Live Boost"), ("log", "Activity Log"),
                           ("themes", "Themes")):
            item = TopNavItem(inner, key, label, self._switch_page)
            item.pack(side="left", padx=2)
            self.nav_items[key] = item

        # Compatibility widgets read/written by status code (never packed, so not visible)
        self.sb_admin_note = tk.Label(parent, text="")
        self.sb_pm_title = tk.Label(parent, text="")
        self.sb_pm_sub = tk.Label(parent, text="")
        self.sb_admin_card = tk.Frame(parent)

        self._update_admin_sidebar()

    def _update_admin_sidebar(self):
        if not IS_WIN:
            self.sb_admin_badge.set_status("NON-WINDOWS PREVIEW", "warn")
            self.sb_admin_note.config(text="Windows 10/11 runtime preview.")
            self.btn_admin.pack_forget()
        elif is_admin():
            self.sb_admin_badge.set_status("● ADMINISTRATOR", "ok")
            self.sb_admin_note.config(text="Full privileges active.")
            self.btn_admin.pack_forget()
        else:
            self.sb_admin_badge.set_status("⚠ LIMITED MODE", "warn")
            self.sb_admin_note.config(text="Restart as admin for Hyper-V & ETW capture.")
            if not self.btn_admin.winfo_ismapped():
                self.btn_admin.pack(side="right", padx=(0, 8))

    def _build_workspace(self, parent):
        self.workspace = tk.Frame(parent, bg=SURFACE)
        self.workspace.grid(row=1, column=0, sticky="nsew", padx=(24, 24), pady=(12, 6))
        self.workspace.grid_rowconfigure(0, weight=1)
        self.workspace.grid_columnconfigure(0, weight=1)

        self.pages = {}
        self.scroll_pages = {}

        # Page 1: HOME (Homepage!)
        sp_home = ScrollablePage(self.workspace, SURFACE)
        sp_home.grid(row=0, column=0, sticky="nsew")
        self.pages["home"] = sp_home
        self.scroll_pages["home"] = sp_home
        self._build_home_page(sp_home.inner)

        # Page 2: DIAGNOSE
        p_diag = tk.Frame(self.workspace, bg=SURFACE)
        p_diag.grid(row=0, column=0, sticky="nsew")
        self.pages["diagnose"] = p_diag
        self._build_diag_page(p_diag)

        # Page 3: FPS & FRAME TIME (PresentMon bundled!)
        p_fps = tk.Frame(self.workspace, bg=SURFACE)
        p_fps.grid(row=0, column=0, sticky="nsew")
        self.pages["fps"] = p_fps
        self._build_fps_page(p_fps)

        # Page 4: FIXES (100% working checkboxes + real-time Windows status!)
        sp_fixes = ScrollablePage(self.workspace, SURFACE)
        sp_fixes.grid(row=0, column=0, sticky="nsew")
        self.pages["fixes"] = sp_fixes
        self.scroll_pages["fixes"] = sp_fixes
        self._build_fixes_page(sp_fixes.inner)

        # Page 5: LIVE BOOST (100% working checkboxes + real-time working status!)
        p_live = tk.Frame(self.workspace, bg=SURFACE)
        p_live.grid(row=0, column=0, sticky="nsew")
        self.pages["live"] = p_live
        self._build_live_page(p_live)

        # Page 6: ACTIVITY LOG
        p_log = tk.Frame(self.workspace, bg=SURFACE)
        p_log.grid(row=0, column=0, sticky="nsew")
        self.pages["log"] = p_log
        self._build_log_page(p_log)

        # Page 7: SETTINGS & SUPPORT
        sp_set = ScrollablePage(self.workspace, SURFACE)
        sp_set.grid(row=0, column=0, sticky="nsew")
        self.pages["settings"] = sp_set
        self.scroll_pages["settings"] = sp_set
        self._build_settings_page(sp_set.inner)

        # Page 8: THEME SELECTION (9 themes: 1 PNG + 8 videos, with previews)
        sp_themes = ScrollablePage(self.workspace, SURFACE)
        sp_themes.grid(row=0, column=0, sticky="nsew")
        self.pages["themes"] = sp_themes
        self.scroll_pages["themes"] = sp_themes
        self._build_themes_page(sp_themes.inner)

    def _build_footer(self, parent):
        foot = tk.Frame(parent, bg=SURFACE_CONTAINER_LOW, padx=18, pady=7,
                        highlightthickness=1, highlightbackground=OUTLINE_VARIANT)
        foot.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 10))
        tk.Label(
            foot,
            text="SAFE BY DESIGN  ·  No DLL injection  ·  No render hooks  ·  No emulator memory/file edits  ·  Anti-cheat protected  ·  All fixes reversible",
            bg=SURFACE_CONTAINER_LOW, fg=TEXT_MUTED, font=(self.f_ui, 8),
        ).pack(side="left")
        cred = tk.Label(foot, text=f"{DEV}  ·  {HANDLE_TAG}", bg=SURFACE_CONTAINER_LOW, fg=ACCENT_LAVENDER,
                        font=(self.f_ui, 8, "bold"), cursor="hand2")
        cred.pack(side="right")
        cred.bind("<Button-1>", lambda _e: webbrowser.open(TELEGRAM_URL))
        self.foot_status = tk.Label(foot, text="Ready", bg=SURFACE_CONTAINER_LOW, fg=ON_SUCCESS_CONTAINER,
                                    font=(self.f_ui, 8, "bold"))
        self.foot_status.pack(side="right", padx=(0, 14))

    def _switch_page(self, key):
        if key not in self.pages:
            return
        for k, item in self.nav_items.items():
            item.set_active(k == key)
        for k, page in self.pages.items():
            if k == key:
                page.grid()
            else:
                page.grid_remove()
        if key in self.scroll_pages:
            self.scroll_pages[key].bind_scroll_children()
        if self._stage is not None:
            if key == "home":
                self._stage.play()
            else:
                self._stage.pause()  # stop decoding frames when off the Homepage
        if key == "home":
            self.after(30, self._draw_home_health_bar)
        elif key == "fps":
            self.after(30, self._draw_fps_charts)
        elif key == "live":
            self.after(30, self._draw_live_chart)

    # ========================================================================= PAGE 1: HOME (HOMEPAGE)
    def _build_home_page(self, p):
        p.grid_columnconfigure(0, weight=1)

        # Row 0: full-width dimmed theme stage (video / PNG) with the Stitch hero overlaid
        self.home_stage = tk.Canvas(p, height=430, bg="#05030a", highlightthickness=0, bd=0)
        self.home_stage.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self._stage_img = self.home_stage.create_image(0, 0, anchor="nw")
        self._stage_sub = self.home_stage.create_text(24, 420, anchor="sw", text="", fill="#C084FC",
                                                      font=(self.f_ui, 9, "bold"))
        hero_box = tk.Frame(self.home_stage, bg="#0E0919", highlightthickness=1,
                            highlightbackground=OUTLINE, padx=28, pady=20)
        tk.Label(hero_box, text="GAMELOOP & MUMU OPTIMIZER", bg="#0E0919", fg=ACCENT_LAVENDER,
                 font=(self.f_ui, 9, "bold")).pack()
        tk.Label(hero_box, text="RENDER SMOOTH", bg="#0E0919", fg=ON_SURFACE,
                 font=(self.f_ui, 34, "bold")).pack(pady=(2, 4))
        tk.Label(hero_box, text=("Eliminate emulator micro-stutters, lock silky frame pacing, and monitor "
                                 "real-time PresentMon telemetry, with zero DLL injection and 100% anti-cheat safety."),
                 bg="#0E0919", fg=ON_SURFACE_VARIANT, font=(self.f_ui, 10), wraplength=620,
                 justify="center").pack()
        badges = tk.Frame(hero_box, bg="#0E0919")
        badges.pack(pady=(10, 12))
        StatusBadge(badges, text="0 DLL Injections", tone="ok", font_size=8).pack(side="left", padx=3)
        StatusBadge(badges, text="1-Click Reversible", tone="violet", font_size=8).pack(side="left", padx=3)
        StatusBadge(badges, text="Read-Only ETW", tone="teal", font_size=8).pack(side="left", padx=3)
        StatusBadge(badges, text=f"PresentMon {BUNDLED_PM_VERSION} Built-In", tone="ok", font_size=8).pack(side="left", padx=3)
        acts = tk.Frame(hero_box, bg="#0E0919")
        acts.pack()
        PrimaryButton(acts, "RUN DIAGNOSIS", self.run_diagnosis, variant="primary", padx=18, pady=8).pack(side="left", padx=4)
        PrimaryButton(acts, "View FPS Panel", lambda: self._switch_page("fps"), variant="ghost", padx=14, pady=8).pack(side="left", padx=4)
        PrimaryButton(acts, "Live Boost", lambda: self._switch_page("live"), variant="teal", padx=14, pady=8).pack(side="left", padx=4)
        self._hero_win = self.home_stage.create_window(0, 0, window=hero_box, anchor="center")

        self.home_stage.bind("<Configure>", self._on_stage_cfg)
        self._stage = ThemeStage(self.home_stage, self._stage_img)
        self._stage.set_dim(self.theme_dim)

        # Row 1: Theme Selection button (below the stage, opens the Themes page)
        tbar = tk.Frame(p, bg=SURFACE)
        tbar.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        self.home_theme_btn = PrimaryButton(tbar, "", lambda: self._switch_page("themes"),
                                            variant="primary", padx=16, pady=8)
        self.home_theme_btn.pack(anchor="w")

        # Row 2: "Everything You Need" feature cards (Stitch design)
        fhdr = tk.Frame(p, bg=SURFACE)
        fhdr.grid(row=2, column=0, sticky="ew", pady=(4, 8))
        tk.Label(fhdr, text="Everything You Need for Silky Frame Pacing", bg=SURFACE, fg=ON_SURFACE,
                 font=(self.f_ui, 14, "bold")).pack(side="left")
        tk.Label(fhdr, text="Select any module to jump straight in", bg=SURFACE, fg=TEXT_MUTED,
                 font=(self.f_ui, 8)).pack(side="right")
        fgrid = tk.Frame(p, bg=SURFACE)
        fgrid.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        features = [
            ("Smart Diagnose", "10-point hardware, hypervisor, GPU scheduling, and power-plan audit with an instant Render Health score.", "Open Diagnose →", "diagnose", "◎", SECONDARY_CONTAINER, ON_SECONDARY_CONTAINER),
            ("FPS & Frame Time", "Track Live FPS, 1% lows, P99 frame time, jitter smoothness, and stutter spikes in real time via PresentMon.", "Open Telemetry →", "fps", "◈", PRIMARY_CONTAINER, ON_PRIMARY_CONTAINER),
            ("Reversible Fixes", "Force high-performance GPU routing, disable fullscreen optimizations, and clear shader caches safely.", "Open Fixes →", "fixes", "☑", SECONDARY_CONTAINER, ON_SECONDARY_CONTAINER),
            ("Live Boost", "Auto-elevate emulator engines, opt out of EcoQoS throttling, and tame noisy background apps on launch.", "Open Live Boost →", "live", "⚡", PRIMARY_CONTAINER, ON_PRIMARY_CONTAINER),
        ]
        for i in range(4):
            fgrid.grid_columnconfigure(i, weight=1, uniform="home_features")
        for i, (title, desc, link, key, glyph, ibg, ifg) in enumerate(features):
            card = self._card(fgrid, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=14, pady=12)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
            tk.Label(card, text=glyph, bg=ibg, fg=ifg, font=(self.f_ui, 12, "bold"), width=2, pady=4).pack(anchor="w")
            tk.Label(card, text=title, bg=SURFACE_CONTAINER, fg=ON_SURFACE, font=(self.f_ui, 11, "bold"),
                     anchor="w").pack(anchor="w", pady=(10, 2))
            tk.Label(card, text=desc, bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9),
                     wraplength=200, justify="left", anchor="w").pack(anchor="w")
            lk = tk.Label(card, text=link, bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER, font=(self.f_ui, 9, "bold"),
                          cursor="hand2", anchor="w")
            lk.pack(anchor="w", pady=(10, 0))
            for w in (card, lk):
                w.bind("<Button-1>", lambda _e, k=key: self._switch_page(k))

        # Row 4+: existing health card, live overview and quick controls (unchanged logic)
        hero = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE, padx=18, pady=14)
        hero.grid(row=4, column=0, sticky="ew", pady=(0, 12))
        hero.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        hero.grid_columnconfigure(0, weight=1)

        hleft = tk.Frame(hero, bg=SURFACE_CONTAINER)
        hleft.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        htop = tk.Frame(hleft, bg=SURFACE_CONTAINER)
        htop.pack(anchor="w", fill="x")
        tk.Label(htop, text="Render Smooth 3.0", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                 font=(self.f_ui, 20, "bold")).pack(side="left")
        StatusBadge(htop, text=f"v{VERSION}", tone="violet", font_size=8).pack(side="left", padx=(10, 6))
        StatusBadge(htop, text="GameLoop + MuMu Player", tone="teal", font_size=8).pack(side="left", padx=(0, 6))
        StatusBadge(htop, text=f"PresentMon {BUNDLED_PM_VERSION} Built-In", tone="ok", font_size=8).pack(side="left")

        tk.Label(
            hleft,
            text="Optimize GameLoop & MuMu Player smoothness with live diagnostics, verified reversible fixes, Live Boost, and built-in PresentMon FPS & frame-time monitoring.",
            bg=SURFACE_CONTAINER,
            fg=ON_SURFACE_VARIANT,
            font=(self.f_ui, 9),
            anchor="w",
            justify="left",
            wraplength=660,
        ).pack(anchor="w", pady=(6, 10))

        qbar = tk.Frame(hleft, bg=SURFACE_CONTAINER)
        qbar.pack(anchor="w")
        PrimaryButton(qbar, "Run Diagnosis", self.run_diagnosis, variant="primary").pack(side="left", padx=(0, 8))
        PrimaryButton(qbar, "Open Fixes", lambda: self._switch_page("fixes"), variant="ghost").pack(side="left", padx=(0, 8))
        PrimaryButton(qbar, "FPS & Frame Time", lambda: self._switch_page("fps"), variant="teal").pack(side="left", padx=(0, 8))
        PrimaryButton(qbar, "Live Boost", lambda: self._switch_page("live"), variant="ghost").pack(side="left")

        # Right health score panel inside Hero
        hright = self._card(hero, bg=SURFACE_CONTAINER_HIGH, border=OUTLINE, padx=16, pady=10)
        hright.grid(row=0, column=1, sticky="ns")
        tk.Label(hright, text="SYSTEM RENDER HEALTH", bg=SURFACE_CONTAINER_HIGH, fg=ACCENT_LAVENDER,
                 font=(self.f_ui, 8, "bold")).pack(anchor="e")
        self.home_health_val = tk.Label(hright, text="--%", bg=SURFACE_CONTAINER_HIGH, fg=SUCCESS,
                                        font=(self.f_mono, 28, "bold"))
        self.home_health_val.pack(anchor="e", pady=(2, 0))
        self.home_health_sub = tk.Label(hright, text="Scanning Windows...", bg=SURFACE_CONTAINER_HIGH,
                                        fg=ON_SURFACE_VARIANT, font=(self.f_ui, 8))
        self.home_health_sub.pack(anchor="e")
        self.home_health_bar = tk.Canvas(hright, width=160, height=7, bg=BG_INPUT, highlightthickness=0, bd=0)
        self.home_health_bar.pack(fill="x", pady=(8, 0))

        # Row 1: 4 Live Status Overview Cards
        ov = tk.Frame(p, bg=SURFACE)
        ov.grid(row=5, column=0, sticky="ew", pady=(0, 12))
        for i in range(4):
            ov.grid_columnconfigure(i, weight=1, uniform="home_ov")

        # Card 1: Diagnostics
        c1 = self._card(ov, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=13, pady=11)
        c1.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(c1, text="DIAGNOSTICS", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 8, "bold")).pack(anchor="w")
        self.home_diag_val = tk.Label(c1, text="Scanning...", bg=SURFACE_CONTAINER, fg=INFO,
                                      font=(self.f_ui, 13, "bold"), anchor="w")
        self.home_diag_val.pack(anchor="w", pady=(4, 2))
        self.home_diag_sub = tk.Label(c1, text="Checking PC & emulators", bg=SURFACE_CONTAINER,
                                      fg=TEXT_MUTED, font=(self.f_ui, 8), anchor="w", wraplength=200, justify="left")
        self.home_diag_sub.pack(anchor="w", pady=(0, 8))
        PrimaryButton(c1, "View Diagnose →", lambda: self._switch_page("diagnose"), variant="ghost", padx=9, pady=4).pack(anchor="w")

        # Card 2: Fixes Applied & Working
        c2 = self._card(ov, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=13, pady=11)
        c2.grid(row=0, column=1, sticky="nsew", padx=3)
        tk.Label(c2, text="FIXES WORKING", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 8, "bold")).pack(anchor="w")
        self.home_fixes_val = tk.Label(c2, text="0 / 6 Active", bg=SURFACE_CONTAINER, fg=SUCCESS,
                                       font=(self.f_mono, 15, "bold"), anchor="w")
        self.home_fixes_val.pack(anchor="w", pady=(4, 2))
        self.home_fixes_sub = tk.Label(c2, text="Checking live Windows state...", bg=SURFACE_CONTAINER,
                                       fg=TEXT_MUTED, font=(self.f_ui, 8), anchor="w", wraplength=200, justify="left")
        self.home_fixes_sub.pack(anchor="w", pady=(0, 8))
        PrimaryButton(c2, "Manage Fixes →", lambda: self._switch_page("fixes"), variant="ghost", padx=9, pady=4).pack(anchor="w")

        # Card 3: Live Boost
        c3 = self._card(ov, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=13, pady=11)
        c3.grid(row=0, column=2, sticky="nsew", padx=3)
        tk.Label(c3, text="LIVE BOOST", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 8, "bold")).pack(anchor="w")
        self.home_boost_val = tk.Label(c3, text="Standby", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                                       font=(self.f_ui, 13, "bold"), anchor="w")
        self.home_boost_val.pack(anchor="w", pady=(4, 2))
        self.home_boost_sub = tk.Label(c3, text="Ready to boost GameLoop / MuMu", bg=SURFACE_CONTAINER,
                                       fg=TEXT_MUTED, font=(self.f_ui, 8), anchor="w", wraplength=200, justify="left")
        self.home_boost_sub.pack(anchor="w", pady=(0, 8))
        self.home_boost_btn = PrimaryButton(c3, "Start Live Boost", self.toggle_live, variant="primary", padx=9, pady=4)
        self.home_boost_btn.pack(anchor="w")

        # Card 4: PresentMon FPS
        c4 = self._card(ov, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=13, pady=11)
        c4.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        tk.Label(c4, text="PRESENTMON FPS", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 8, "bold")).pack(anchor="w")
        self.home_pm_val = tk.Label(c4, text="Bundled · Ready" if self.pm_path else "Not Found",
                                    bg=SURFACE_CONTAINER, fg=INFO if self.pm_path else WARNING,
                                    font=(self.f_ui, 13, "bold"), anchor="w")
        self.home_pm_val.pack(anchor="w", pady=(4, 2))
        self.home_pm_sub = tk.Label(c4, text=f"Intel PresentMon {BUNDLED_PM_VERSION} inside exe",
                                    bg=SURFACE_CONTAINER, fg=TEXT_MUTED, font=(self.f_ui, 8),
                                    anchor="w", wraplength=200, justify="left")
        self.home_pm_sub.pack(anchor="w", pady=(0, 8))
        self.home_pm_btn = PrimaryButton(c4, "Start FPS Monitor", self.toggle_pm, variant="teal", padx=9, pady=4)
        self.home_pm_btn.pack(anchor="w")

        # Row 2: Interactive Quick Controls Card (WORKING CHECKBOXES + LIVE STATUS INDICATORS!)
        qcard = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE, padx=16, pady=13)
        qcard.grid(row=6, column=0, sticky="ew", pady=(0, 12))
        qcard.grid_columnconfigure(0, weight=1)
        qcard.grid_columnconfigure(1, weight=1)

        qhdr = tk.Frame(qcard, bg=SURFACE_CONTAINER)
        qhdr.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 10))
        tk.Label(qhdr, text="Quick Controls  —  Working Checkboxes & Live Status",
                 bg=SURFACE_CONTAINER, fg=ON_SURFACE, font=(self.f_ui, 11, "bold")).pack(side="left")
        StatusBadge(qhdr, text="CLICK ANY CHECKBOX TO APPLY & VERIFY", tone="violet", font_size=7).pack(side="right")

        # Left column: System Fix quick checkboxes (synced with live Windows state!)
        ql = self._card(qcard, bg=SURFACE_CONTAINER_HIGH, border=OUTLINE_VARIANT, padx=12, pady=10)
        ql.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        tk.Label(ql, text="SYSTEM & EMULATOR FIXES (REVERSIBLE)", bg=SURFACE_CONTAINER_HIGH,
                 fg=ACCENT_LAVENDER, font=(self.f_ui, 8, "bold")).pack(anchor="w", pady=(0, 8))

        home_fix_items = [
            ("power",    "High Performance Power Plan"),
            ("fso",      "Disable Fullscreen Optimizations"),
            ("gpu_pref", "Force High-Performance GPU"),
            ("gamedvr",  "Disable Game Bar Background Capture"),
        ]
        for fkey, flabel in home_fix_items:
            cb = SmoothCheckBox(
                ql,
                text=flabel,
                checked=False,
                command=lambda val, k=fkey: self._on_home_fix_toggle(k, val),
                bg=SURFACE_CONTAINER_HIGH,
                font_size=9,
                show_status=True,
                initial_status="CHECKING...",
                initial_tone="muted",
            )
            cb.pack(fill="x", pady=4)
            self.home_fix_cbs[fkey] = cb

        # Right column: Live runtime toggles (Live Boost, PresentMon, Auto-Start!)
        qr = self._card(qcard, bg=SURFACE_CONTAINER_HIGH, border=OUTLINE_VARIANT, padx=12, pady=10)
        qr.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        tk.Label(qr, text="LIVE OPTIMIZER & BUNDLED PRESENTMON", bg=SURFACE_CONTAINER_HIGH,
                 fg=ON_SECONDARY_CONTAINER, font=(self.f_ui, 8, "bold")).pack(anchor="w", pady=(0, 8))

        self.home_cb_boost = SmoothCheckBox(
            qr,
            text="Live Boost (High Priority + No EcoQoS)",
            checked=False,
            command=self._on_home_boost_toggle,
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="OFF",
            initial_tone="muted",
        )
        self.home_cb_boost.pack(fill="x", pady=4)

        self.home_cb_pm = SmoothCheckBox(
            qr,
            text="PresentMon Live FPS & Frame-Time Monitor",
            checked=False,
            command=self._on_home_pm_toggle,
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="BUNDLED · READY" if self.pm_path else "NOT FOUND",
            initial_tone="ok" if self.pm_path else "warn",
        )
        self.home_cb_pm.pack(fill="x", pady=4)

        self.home_cb_auto = SmoothCheckBox(
            qr,
            text="Auto-Start Live Boost with Emulator",
            checked=bool(self.cfg.get("auto_boost", False)),
            command=self._on_auto_boost_toggle,
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="WORKING · ARMED" if self.cfg.get("auto_boost", False) else "OFF",
            initial_tone="ok" if self.cfg.get("auto_boost", False) else "muted",
        )
        self.home_cb_auto.pack(fill="x", pady=4)

        self.home_cb_lower = SmoothCheckBox(
            qr,
            text="Lower Competing Background Apps (>8% CPU)",
            checked=bool(self.cfg.get("lower", False)),
            command=self._on_lower_bg_toggle,
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="ARMED · READY" if self.cfg.get("lower", False) else "OFF",
            initial_tone="violet" if self.cfg.get("lower", False) else "muted",
        )
        self.home_cb_lower.pack(fill="x", pady=4)

        # Row 3: Live Telemetry & System Snapshot Strip
        snap = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=14, pady=10)
        snap.grid(row=7, column=0, sticky="ew", pady=(0, 4))
        sh = tk.Frame(snap, bg=SURFACE_CONTAINER)
        sh.pack(fill="x")
        tk.Label(sh, text="LIVE STATUS SNAPSHOT", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                 font=(self.f_ui, 8, "bold")).pack(side="left")
        self.home_snap_txt = tk.Label(
            sh,
            text="System CPU: --%   ·   RAM: --%   ·   Engine: none   ·   PresentMon: Ready (Bundled)   ·   Fixes Working: 0/6",
            bg=SURFACE_CONTAINER,
            fg=ON_SURFACE,
            font=(self.f_mono, 9),
        )
        self.home_snap_txt.pack(side="right")

    def _draw_home_health_bar(self):
        c = self.home_health_bar
        w = c.winfo_width()
        if w < 20:
            return
        c.delete("all")
        col = SUCCESS if self._health_score >= 80 else (WARNING if self._health_score >= 55 else ERROR)
        c.create_rectangle(0, 0, w, 7, fill=BG_INPUT, outline="")
        fw = int(w * (self._health_score / 100.0))
        if fw > 2:
            c.create_rectangle(0, 0, fw, 7, fill=col, outline="")

    # ========================================================================= PAGE 2: DIAGNOSE
    def _on_stage_cfg(self, e):
        try:
            self._stage.on_resize(e.width, e.height)
            self.home_stage.coords(self._hero_win, e.width // 2, max(200, e.height // 2 - 8))
            self.home_stage.coords(self._stage_sub, 24, e.height - 12)
        except Exception:
            pass

    def _theme_meta(self):
        th = THEME_BY_ID[self.theme_id]
        return th, ("VIDEO LOOP" if th["kind"] == "video" else "STATIC PNG")

    def _refresh_theme_ui(self):
        th, kind = self._theme_meta()
        try:
            self.home_theme_btn.config(text=f"🎬  Theme Selection  ·  {th['name']}  ›")
            self.home_stage.itemconfigure(self._stage_sub, text=f"THEME · {th['name'].upper()}  ·  {kind}")
        except Exception:
            pass
        for tid, (card, btn) in self.theme_cards.items():
            active = (tid == self.theme_id)
            try:
                card.config(highlightbackground=PRIMARY if active else OUTLINE_VARIANT,
                            highlightcolor=PRIMARY if active else OUTLINE_VARIANT,
                            highlightthickness=2 if active else 1)
                btn.config(text="✔  Active" if active else "Select this theme")
            except Exception:
                pass
        if hasattr(self, "theme_now_lbl"):
            self.theme_now_lbl.config(text=f"Active: {th['name']}  ({kind.lower()})")

    def _apply_theme(self, tid):
        th = THEME_BY_ID.get(tid)
        if not th:
            return
        self.theme_id = tid
        if self._stage is not None:
            self._stage.set_theme(th)
        self._refresh_theme_ui()
        self._save_cfg()
        self.log(f"Theme set to {th['name']}")

    def _on_dim_change(self, value):
        try:
            self.theme_dim = max(0.0, min(0.85, int(float(value)) / 100.0))
        except (TypeError, ValueError):
            return
        if self._stage is not None:
            self._stage.set_dim(self.theme_dim)

    def _build_themes_page(self, p):
        p.grid_columnconfigure(0, weight=1)
        hdr = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE, padx=18, pady=14)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        tk.Label(hdr, text="Theme Selection", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                 font=(self.f_ui, 18, "bold")).pack(anchor="w")
        tk.Label(hdr, text="9 themes: 1 static PNG + 8 looping videos. The selected theme plays full-bleed on the "
                           "Homepage, dimmed so text stays readable. Click a card to apply it instantly.",
                 bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9),
                 wraplength=820, justify="left").pack(anchor="w", pady=(4, 10))
        row = tk.Frame(hdr, bg=SURFACE_CONTAINER)
        row.pack(anchor="w", fill="x")
        self.theme_now_lbl = tk.Label(row, text="", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                                      font=(self.f_ui, 10, "bold"))
        self.theme_now_lbl.pack(side="left")
        tk.Label(row, text="   Dimming", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 9)).pack(side="left", padx=(24, 6))
        scale = tk.Scale(row, from_=0, to=85, orient="horizontal", length=240, showvalue=True,
                         bg=SURFACE_CONTAINER, fg=ON_SURFACE, troughcolor=SURFACE_CONTAINER_HIGH,
                         highlightthickness=0, bd=0, activebackground=PRIMARY, command=self._on_dim_change)
        scale.set(int(round(self.theme_dim * 100)))
        scale.pack(side="left")

        grid = tk.Frame(p, bg=SURFACE)
        grid.grid(row=1, column=0, sticky="ew")
        for c in range(3):
            grid.grid_columnconfigure(c, weight=1, uniform="themes")
        for i, th in enumerate(THEMES):
            r, c = divmod(i, 3)
            card = self._card(grid, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=10, pady=10)
            card.grid(row=r, column=c, sticky="nsew", padx=6, pady=6)
            pv = None
            try:
                pv = tk.PhotoImage(file=str(asset(th["preview"])))
            except Exception:
                pv = None
            self._theme_previews[th["id"]] = pv
            img_lbl = tk.Label(card, image=pv, text="" if pv else th["name"], bg=SURFACE_CONTAINER_HIGH,
                               fg=ON_SURFACE, cursor="hand2", compound="center")
            img_lbl.pack(fill="x")
            name = tk.Label(card, text=f"{i + 1}. {th['name']}", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                            font=(self.f_ui, 11, "bold"), anchor="w", cursor="hand2")
            name.pack(anchor="w", fill="x", pady=(8, 0))
            kind = "PNG  ·  static image" if th["kind"] == "png" else "VIDEO  ·  looping background"
            tk.Label(card, text=kind, bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                     font=(self.f_ui, 8, "bold"), anchor="w").pack(anchor="w", fill="x")
            btn = PrimaryButton(card, "Select this theme", lambda t=th["id"]: self._apply_theme(t),
                                variant="ghost", padx=12, pady=6)
            btn.pack(anchor="w", pady=(8, 0))
            for w in (img_lbl, name):
                w.bind("<Button-1>", lambda _e, t=th["id"]: self._apply_theme(t))
            self.theme_cards[th["id"]] = (card, btn)
        self._refresh_theme_ui()

    def _build_diag_page(self, p):
        for c in range(4):
            p.grid_columnconfigure(c, weight=1, uniform="diag_top")
        p.grid_rowconfigure(2, weight=1)

        hdr = tk.Frame(p, bg=SURFACE)
        hdr.grid(row=0, column=0, columnspan=4, sticky="ew", pady=(0, 10))
        hleft = tk.Frame(hdr, bg=SURFACE)
        hleft.pack(side="left")
        tk.Label(hleft, text="Diagnose", bg=SURFACE, fg=ON_SURFACE, font=(self.f_ui, 17, "bold")).pack(anchor="w")
        tk.Label(hleft, text="Inspect Windows settings, virtualization, GPUs, power plan & GameLoop / MuMu executables.",
                 bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9)).pack(anchor="w")

        acts = tk.Frame(hdr, bg=SURFACE)
        acts.pack(side="right")
        PrimaryButton(acts, "Run Diagnosis", self.run_diagnosis, variant="primary").pack(side="left", padx=(0, 8))
        PrimaryButton(acts, "Export Report", self.export_report, variant="ghost").pack(side="left")

        # Row 1: 4 summary cards
        row1 = tk.Frame(p, bg=SURFACE)
        row1.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(0, 10))
        for i in range(4):
            row1.grid_columnconfigure(i, weight=1, uniform="diag_m")

        c_bad, self.diag_bad_val, self.diag_bad_sub = self._metric_tile(row1, "Critical Issues", ERROR)
        c_bad.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        self.diag_bad_val.config(text="0")
        self.diag_bad_sub.config(text="Need immediate attention")

        c_warn, self.diag_warn_val, self.diag_warn_sub = self._metric_tile(row1, "Warnings", WARNING)
        c_warn.grid(row=0, column=1, sticky="nsew", padx=3)
        self.diag_warn_val.config(text="0")
        self.diag_warn_sub.config(text="Recommended tweaks")

        c_ok, self.diag_ok_val, self.diag_ok_sub = self._metric_tile(row1, "Passed Checks", SUCCESS)
        c_ok.grid(row=0, column=2, sticky="nsew", padx=3)
        self.diag_ok_val.config(text="0")
        self.diag_ok_sub.config(text="Healthy settings")

        c_hlth = self._card(row1, bg=SURFACE_CONTAINER, border=OUTLINE, padx=13, pady=10)
        c_hlth.grid(row=0, column=3, sticky="nsew", padx=(6, 0))
        tk.Label(c_hlth, text="HEALTH SCORE", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                 font=(self.f_ui, 8, "bold")).pack(anchor="w")
        self.health_val = tk.Label(c_hlth, text="--%", bg=SURFACE_CONTAINER, fg=SUCCESS,
                                   font=(self.f_mono, 19, "bold"))
        self.health_val.pack(anchor="w", pady=(2, 2))
        self.health_sub = tk.Label(c_hlth, text="Scanning...", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                                   font=(self.f_ui, 8))
        self.health_sub.pack(anchor="w")
        self.health_bar = tk.Canvas(c_hlth, height=6, bg=BG_INPUT, highlightthickness=0, bd=0)
        self.health_bar.pack(fill="x", pady=(6, 0))

        # Row 2: Filter pills + Findings list + Detail card
        flt_bar = tk.Frame(p, bg=SURFACE)
        flt_bar.grid(row=2, column=0, columnspan=4, sticky="new", pady=(0, 8))
        self._diag_flt_btns = {}
        for fk, fl in (("all", "All Checks"), ("issues", "Issues Only"), ("ok", "Passed Only")):
            btn = PrimaryButton(flt_bar, fl, lambda k=fk: self._set_diag_filter(k),
                                variant="primary" if fk == "all" else "ghost", padx=11, pady=5)
            btn.pack(side="left", padx=(0, 6))
            self._diag_flt_btns[fk] = btn
        self.diag_status = tk.Label(flt_bar, text="Ready", bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9))
        self.diag_status.pack(side="right")

        body = tk.Frame(p, bg=SURFACE)
        body.grid(row=3, column=0, columnspan=4, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

        tbox = self._card(body, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=1, pady=1)
        tbox.grid(row=0, column=0, sticky="nsew")
        tbox.grid_rowconfigure(0, weight=1)
        tbox.grid_columnconfigure(0, weight=1)

        cols = ("sev", "title", "detail")
        self.tree = ttk.Treeview(tbox, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("sev", text="Status")
        self.tree.heading("title", text="Check")
        self.tree.heading("detail", text="Details & Recommended Action")
        self.tree.column("sev", width=86, minwidth=74, anchor="center", stretch=False)
        self.tree.column("title", width=220, minwidth=150, anchor="w", stretch=False)
        self.tree.column("detail", width=640, minwidth=240, anchor="w", stretch=True)
        for s, col in SEV_COLORS.items():
            self.tree.tag_configure(s, foreground=col)
        sb = ttk.Scrollbar(tbox, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._on_diag_select)
        self.tree.bind("<Double-1>", lambda _e: self._fix_selected())

        det = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=14, pady=9)
        det.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        det.grid_columnconfigure(0, weight=1)
        self.diag_detail = tk.Label(
            det,
            text="Click any check for details. Double-click any row with an available fix to apply it immediately (backed up & reversible).",
            bg=SURFACE_CONTAINER,
            fg=ON_SURFACE_VARIANT,
            font=(self.f_ui, 9),
            anchor="w",
            justify="left",
            wraplength=780,
        )
        self.diag_detail.grid(row=0, column=0, sticky="ew")
        self.btn_diag_fix = PrimaryButton(det, "Apply Highlighted Fix", self._fix_selected, variant="primary", padx=12, pady=5)
        self.btn_diag_fix.grid(row=0, column=1, sticky="e", padx=(10, 0))

    def _set_diag_filter(self, key):
        self.diag_filter = key
        for fk, btn in self._diag_flt_btns.items():
            btn.config(variant="primary" if fk == key else "ghost")
        self._populate_diag_tree()

    def _populate_diag_tree(self):
        self.tree.delete(*self.tree.get_children())
        for i, f in enumerate(self.findings):
            sev = f["sev"]
            if self.diag_filter == "issues" and sev not in ("WARN", "BAD"):
                continue
            if self.diag_filter == "ok" and sev != "OK":
                continue
            applied_tag = ""
            fx = f.get("fix")
            if fx and fx in FIXES:
                st = self.fix_status_map.get(fx)
                if st and st[0]:
                    applied_tag = "   [● APPLIED & WORKING]"
                else:
                    applied_tag = "   [double-click to fix]"
            d = f["detail"] + applied_tag
            short_d = d if len(d) <= 135 else d[:132] + "..."
            self.tree.insert("", "end", iid=str(i), values=(sev, f["title"], short_d), tags=(sev,))

    def _on_diag_select(self, _e=None):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.findings):
            f = self.findings[idx]
            fx = f.get("fix")
            if fx and fx in FIXES:
                st = self.fix_status_map.get(fx)
                st_txt = f"  (Status: {st[1]})" if st else ""
                self.diag_detail.config(text=f"{f['title']}: {f['detail']}{st_txt}")
                self.btn_diag_fix.config(text=f"Apply Fix: {FIXES[fx][0][:22]}", state="normal")
            else:
                self.diag_detail.config(text=f"{f['title']}: {f['detail']}")
                self.btn_diag_fix.config(text="No Quick Fix Needed", state="disabled")

    def _draw_health_bar(self):
        c = self.health_bar
        w = c.winfo_width()
        if w < 20:
            return
        c.delete("all")
        col = SUCCESS if self._health_score >= 80 else (WARNING if self._health_score >= 55 else ERROR)
        c.create_rectangle(0, 0, w, 6, fill=BG_INPUT, outline="")
        fw = int(w * (self._health_score / 100.0))
        if fw > 2:
            c.create_rectangle(0, 0, fw, 6, fill=col, outline="")
        self._draw_home_health_bar()

    # ========================================================================= PAGE 3: FPS & FRAME TIME (BUNDLED PRESENTMON)
    def _build_fps_page(self, p):
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(3, weight=1)

        hdr = tk.Frame(p, bg=SURFACE)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        hleft = tk.Frame(hdr, bg=SURFACE)
        hleft.pack(side="left")
        tk.Label(hleft, text="FPS & Frame Time", bg=SURFACE, fg=ON_SURFACE, font=(self.f_ui, 17, "bold")).pack(anchor="w")
        tk.Label(hleft, text=f"Intel PresentMon {BUNDLED_PM_VERSION} is BUNDLED inside RenderSmooth.exe — works immediately with zero download.",
                 bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9)).pack(anchor="w")

        # Control card with interactive working checkbox + target dropdown
        ctrl = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE, padx=14, pady=10)
        ctrl.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctrl.grid_columnconfigure(1, weight=1)

        self.pm_cb = SmoothCheckBox(
            ctrl,
            text="PresentMon FPS & Frame-Time Capture",
            checked=False,
            command=self._on_pm_cb_toggle,
            bg=SURFACE_CONTAINER,
            font_size=9,
            show_status=True,
            initial_status="BUNDLED · READY" if self.pm_path else "NOT FOUND",
            initial_tone="ok" if self.pm_path else "warn",
        )
        self.pm_cb.grid(row=0, column=0, padx=(0, 14), sticky="w")

        trow = tk.Frame(ctrl, bg=SURFACE_CONTAINER)
        trow.grid(row=0, column=1, sticky="e")
        tk.Label(trow, text="Target:", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9, "bold")).pack(side="left", padx=(0, 6))
        self.pm_target_var = tk.StringVar(value="Auto (emulators, fallback to active app)")
        self.pm_target_cb = ttk.Combobox(
            trow,
            textvariable=self.pm_target_var,
            state="readonly",
            width=35,
            values=("Auto (emulators, fallback to active app)", "Auto (GameLoop / MuMu engines only)", "All visible presents"),
        )
        self.pm_target_cb.pack(side="left", padx=(0, 6))
        PrimaryButton(trow, "Refresh", self._refresh_target_procs, variant="ghost", padx=9, pady=5).pack(side="left", padx=(0, 8))
        self.btn_pm_toggle = PrimaryButton(trow, "Start Monitor", self.toggle_pm, variant="primary", padx=12, pady=5)
        self.btn_pm_toggle.pack(side="left", padx=(0, 8))
        PrimaryButton(trow, "Export CSV", self.export_pm_csv, variant="teal", padx=11, pady=5).pack(side="left")

        self.pm_status_line = tk.Label(
            ctrl,
            text=self._pm_path_text(),
            bg=SURFACE_CONTAINER,
            fg=ON_SUCCESS_CONTAINER if self.pm_path else WARNING,
            font=(self.f_ui, 8),
            anchor="w",
        )
        self.pm_status_line.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.pm_presenters_lbl = tk.Label(
            ctrl,
            text="Detected presenters: none yet",
            bg=SURFACE_CONTAINER,
            fg=TEXT_MUTED,
            font=(self.f_mono, 8),
            anchor="w",
        )
        self.pm_presenters_lbl.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(2, 0))

        # 6 Live Metric Tiles
        tiles = tk.Frame(p, bg=SURFACE)
        tiles.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        for c in range(3):
            tiles.grid_columnconfigure(c, weight=1, uniform="pm_tiles")

        t1, self.pm_fps_val, self.pm_fps_sub = self._metric_tile(tiles, "Live FPS", INFO)
        t1.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        self.pm_fps_val.config(text="-- FPS")
        self.pm_fps_sub.config(text="Avg: -- FPS")

        t2, self.pm_low1_val, self.pm_low1_sub = self._metric_tile(tiles, "1% Low FPS", WARNING)
        t2.grid(row=0, column=1, sticky="nsew", padx=3, pady=(0, 6))
        self.pm_low1_val.config(text="-- FPS")
        self.pm_low1_sub.config(text="0.1% Low: -- FPS")

        t3, self.pm_avgms_val, self.pm_avgms_sub = self._metric_tile(tiles, "Avg Frame Time", ON_SURFACE)
        t3.grid(row=0, column=2, sticky="nsew", padx=(6, 0), pady=(0, 6))
        self.pm_avgms_val.config(text="-- ms")
        self.pm_avgms_sub.config(text="Min -- / Max -- ms")

        t4, self.pm_p99_val, self.pm_p99_sub = self._metric_tile(tiles, "P99 Frame Time", MAGENTA)
        t4.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.pm_p99_val.config(text="-- ms")
        self.pm_p99_sub.config(text="P95: -- ms")

        t5, self.pm_jitter_val, self.pm_jitter_sub = self._metric_tile(tiles, "Frame Jitter", SUCCESS)
        t5.grid(row=1, column=1, sticky="nsew", padx=3)
        self.pm_jitter_val.config(text="-- ms")
        self.pm_jitter_sub.config(text="Smoothness: --/100")

        t6, self.pm_stut_val, self.pm_stut_sub = self._metric_tile(tiles, "Stutters / Drops", ERROR)
        t6.grid(row=1, column=2, sticky="nsew", padx=(6, 0))
        self.pm_stut_val.config(text="0")
        self.pm_stut_sub.config(text="0.0% · 0 frames")

        # Dual Live Graphs
        graphs = tk.Frame(p, bg=SURFACE)
        graphs.grid(row=3, column=0, sticky="nsew", pady=(0, 8))
        graphs.grid_rowconfigure(0, weight=1)
        graphs.grid_columnconfigure(0, weight=3)
        graphs.grid_columnconfigure(1, weight=2)

        ft_card = self._card(graphs, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=12, pady=8)
        ft_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ft_card.grid_rowconfigure(1, weight=1)
        ft_card.grid_columnconfigure(0, weight=1)
        ft_hdr = tk.Frame(ft_card, bg=SURFACE_CONTAINER)
        ft_hdr.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(ft_hdr, text="Live Frame Time (ms)", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                 font=(self.f_ui, 10, "bold")).pack(side="left")
        self.pm_mode_badge = tk.Label(ft_hdr, text="Present Mode: --  |  GPU Busy: --",
                                      bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER, font=(self.f_ui, 8))
        self.pm_mode_badge.pack(side="right")

        self.ft_canvas = tk.Canvas(ft_card, bg=BG_INPUT, highlightthickness=1,
                                   highlightbackground=OUTLINE_VARIANT, height=190)
        self.ft_canvas.grid(row=1, column=0, sticky="nsew")
        self.ft_canvas.bind("<Configure>", lambda _e: self._draw_fps_charts())

        right_g = tk.Frame(graphs, bg=SURFACE)
        right_g.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        right_g.grid_rowconfigure(1, weight=3)
        right_g.grid_rowconfigure(3, weight=2)
        right_g.grid_columnconfigure(0, weight=1)

        fps_card = self._card(right_g, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=10, pady=8)
        fps_card.grid(row=0, column=0, rowspan=2, sticky="nsew", pady=(0, 6))
        fps_card.grid_rowconfigure(1, weight=1)
        fps_card.grid_columnconfigure(0, weight=1)
        fh = tk.Frame(fps_card, bg=SURFACE_CONTAINER)
        fh.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(fh, text="FPS Trend", bg=SURFACE_CONTAINER, fg=ON_SURFACE, font=(self.f_ui, 9, "bold")).pack(side="left")
        self.pm_target_lbl = tk.Label(fh, text="Ready (Bundled)", bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT,
                                      font=(self.f_ui, 8))
        self.pm_target_lbl.pack(side="right")
        self.fps_canvas = tk.Canvas(fps_card, bg=BG_INPUT, highlightthickness=1,
                                    highlightbackground=OUTLINE_VARIANT, height=105)
        self.fps_canvas.grid(row=1, column=0, sticky="nsew")
        self.fps_canvas.bind("<Configure>", lambda _e: self._draw_fps_charts())

        hist_card = self._card(right_g, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=10, pady=6)
        hist_card.grid(row=2, column=0, rowspan=2, sticky="nsew")
        hist_card.grid_rowconfigure(1, weight=1)
        hist_card.grid_columnconfigure(0, weight=1)
        tk.Label(hist_card, text="Frame-Time Distribution (ms)", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                 font=(self.f_ui, 9, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 2))
        self.hist_canvas = tk.Canvas(hist_card, bg=BG_INPUT, highlightthickness=1,
                                     highlightbackground=OUTLINE_VARIANT, height=78)
        self.hist_canvas.grid(row=1, column=0, sticky="nsew")
        self.hist_canvas.bind("<Configure>", lambda _e: self._draw_fps_charts())

        # Bundled PresentMon Info Bar
        setup = self._card(p, bg=SURFACE_CONTAINER_LOW, border=SECONDARY, padx=14, pady=8)
        setup.grid(row=4, column=0, sticky="ew")
        setup.grid_columnconfigure(0, weight=1)
        self.pm_help_lbl = tk.Label(
            setup,
            text=(
                f"BUILT-IN READY · Official Intel PresentMon {BUNDLED_PM_VERSION} x64 is shipped directly inside RenderSmooth.exe. "
                "Read-only ETW tracing — NO DLL injection, NO render hooks, NO memory access."
            ),
            bg=SURFACE_CONTAINER_LOW,
            fg=ON_SECONDARY_CONTAINER,
            font=(self.f_ui, 8),
            anchor="w",
            justify="left",
            wraplength=680,
        )
        self.pm_help_lbl.grid(row=0, column=0, sticky="ew")
        btns_s = tk.Frame(setup, bg=SURFACE_CONTAINER_LOW)
        btns_s.grid(row=0, column=1, sticky="e", padx=(10, 0))
        PrimaryButton(btns_s, "Restore Bundled Copy", self._reset_to_bundled_pm, variant="ghost", padx=9, pady=4).pack(side="left", padx=3)
        PrimaryButton(btns_s, "Use Custom Exe...", self.browse_presentmon, variant="ghost", padx=9, pady=4).pack(side="left", padx=3)

    def _pm_path_text(self):
        if self.pm_path:
            tag = f"BUNDLED Intel PresentMon {BUNDLED_PM_VERSION}" if self.pm_is_bundled else str(self.pm_path)
            return f"Ready: {tag}  ({self.pm_path})"
        return "PresentMon binary missing — click 'Restore Bundled Copy' or 'Use Custom Exe...' (run as Admin for ETW)."

    # ========================================================================= PAGE 4: FIXES (WORKING CHECKBOXES + LIVE STATUS)
    def _build_fixes_page(self, p):
        p.grid_columnconfigure(0, weight=1)

        hdr = tk.Frame(p, bg=SURFACE)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hleft = tk.Frame(hdr, bg=SURFACE)
        hleft.pack(side="left")
        tk.Label(hleft, text="Fixes & Working Status", bg=SURFACE, fg=ON_SURFACE, font=(self.f_ui, 17, "bold")).pack(anchor="w")
        tk.Label(hleft, text="Click any checkbox to apply or undo immediately — green badges confirm verified live Windows state.",
                 bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9)).pack(anchor="w")

        hright = tk.Frame(hdr, bg=SURFACE)
        hright.pack(side="right")
        PrimaryButton(hright, "Refresh Live Status", self._sync_fix_status_async, variant="ghost", padx=10, pady=5).pack(side="left", padx=(0, 6))
        PrimaryButton(hright, "Apply Selected", lambda: self.apply_selected(undo=False), variant="primary", padx=11, pady=5).pack(side="left", padx=(0, 6))
        PrimaryButton(hright, "Undo Selected", lambda: self.apply_selected(undo=True), variant="teal", padx=10, pady=5).pack(side="left")

        # Live Working Status Summary Banner
        sum_card = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE, padx=14, pady=10)
        sum_card.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        sum_card.grid_columnconfigure(0, weight=1)
        sr = tk.Frame(sum_card, bg=SURFACE_CONTAINER)
        sr.grid(row=0, column=0, sticky="ew")
        self.fix_summary_lbl = tk.Label(
            sr,
            text="Applied & Working on Windows: checking...",
            bg=SURFACE_CONTAINER,
            fg=SUCCESS,
            font=(self.f_ui, 10, "bold"),
        )
        self.fix_summary_lbl.pack(side="left")
        self.backup_path_lbl = tk.Label(
            sr,
            text=f"Backups: {BACKUP}",
            bg=SURFACE_CONTAINER,
            fg=TEXT_MUTED,
            font=(self.f_mono, 8),
        )
        self.backup_path_lbl.pack(side="right")
        self.fix_prog_canvas = tk.Canvas(sum_card, height=7, bg=BG_INPUT, highlightthickness=0, bd=0)
        self.fix_prog_canvas.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        # Interactive Fix Cards (each has SmoothCheckBox + description + live working badge + Apply/Undo buttons)
        self.fix_cbs = {}
        self.fix_cards = {}
        self.fix_sublabels = {}
        cards_wrap = tk.Frame(p, bg=SURFACE)
        cards_wrap.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        cards_wrap.grid_columnconfigure(0, weight=1)

        for idx, (key, (label, desc, _fn, _bkey, per_exe)) in enumerate(FIXES.items()):
            card = self._card(cards_wrap, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=14, pady=10)
            card.grid(row=idx, column=0, sticky="ew", pady=(0, 6))
            card.grid_columnconfigure(0, weight=1)
            self.fix_cards[key] = card

            top_r = tk.Frame(card, bg=SURFACE_CONTAINER)
            top_r.grid(row=0, column=0, sticky="ew")

            cb = SmoothCheckBox(
                top_r,
                text=label,
                checked=False,
                command=lambda val, k=key: self._on_fix_checkbox_toggle(k, val),
                bg=SURFACE_CONTAINER,
                font_size=9,
                show_status=True,
                initial_status="CHECKING...",
                initial_tone="muted",
            )
            cb.pack(side="left", fill="x", expand=True)
            self.fix_cbs[key] = cb

            tag_txt = "PER-APP EXE" if per_exe else "WINDOWS SYSTEM"
            StatusBadge(top_r, text=tag_txt, tone="muted", font_size=7).pack(side="left", padx=(10, 8))

            btn_box = tk.Frame(card, bg=SURFACE_CONTAINER)
            btn_box.grid(row=0, column=1, sticky="e", padx=(10, 0))
            if key == "cache":
                PrimaryButton(btn_box, "Clear Now", lambda k=key: self._run_fixes([k], False), variant="teal", padx=10, pady=4).pack(side="left")
            else:
                PrimaryButton(btn_box, "Apply", lambda k=key: self._on_row_fix_action(k, False), variant="primary", padx=10, pady=4).pack(side="left", padx=(0, 5))
                PrimaryButton(btn_box, "Undo", lambda k=key: self._on_row_fix_action(k, True), variant="ghost", padx=10, pady=4).pack(side="left")

            sub = tk.Label(
                card,
                text=desc,
                bg=SURFACE_CONTAINER,
                fg=ON_SURFACE_VARIANT,
                font=(self.f_ui, 8),
                anchor="w",
                justify="left",
                wraplength=820,
            )
            sub.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
            self.fix_sublabels[key] = sub

        # Target Emulator Executables Card
        ecard = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=14, pady=10)
        ecard.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        ecard.grid_columnconfigure(0, weight=1)

        ehdr = tk.Frame(ecard, bg=SURFACE_CONTAINER)
        ehdr.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        tk.Label(ehdr, text="Target Emulator Executables (per-app GPU & Fullscreen Optimizations fixes):",
                 bg=SURFACE_CONTAINER, fg=ON_SURFACE, font=(self.f_ui, 9, "bold")).pack(side="left")
        self.exe_count_lbl = tk.Label(ehdr, text="0 executable(s)", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                                      font=(self.f_ui, 8, "bold"))
        self.exe_count_lbl.pack(side="right")

        lwrap = tk.Frame(ecard, bg=SURFACE_CONTAINER)
        lwrap.grid(row=1, column=0, sticky="ew")
        lwrap.grid_columnconfigure(0, weight=1)
        self.exebox = self._styled_listbox(lwrap, height=6)
        esb = ttk.Scrollbar(lwrap, orient="vertical", command=self.exebox.yview)
        self.exebox.configure(yscrollcommand=esb.set)
        self.exebox.grid(row=0, column=0, sticky="ew")
        esb.grid(row=0, column=1, sticky="ns")

        # Bottom Actions Bar
        act = tk.Frame(p, bg=SURFACE)
        act.grid(row=4, column=0, sticky="ew")
        PrimaryButton(act, "Add Exe...", self.add_exe, variant="ghost").pack(side="left", padx=(0, 6))
        PrimaryButton(act, "Scan Installed Emulators", self.run_diagnosis, variant="teal").pack(side="left", padx=(0, 6))
        PrimaryButton(act, "Remove Selected Exe", self.remove_selected_exe, variant="ghost").pack(side="left", padx=(0, 6))
        PrimaryButton(act, "Open Backup Folder", self._open_backup_folder, variant="ghost").pack(side="right")

    def _draw_fix_progress_bar(self, applied_count, total_count):
        c = self.fix_prog_canvas
        w = c.winfo_width()
        if w < 20:
            return
        c.delete("all")
        c.create_rectangle(0, 0, w, 7, fill=BG_INPUT, outline="")
        if total_count > 0 and applied_count > 0:
            fw = int(w * min(1.0, applied_count / float(total_count)))
            if fw > 2:
                c.create_rectangle(0, 0, fw, 7, fill=SUCCESS, outline="")

    # ========================================================================= PAGE 5: LIVE BOOST (WORKING CHECKBOXES)
    def _build_live_page(self, p):
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(4, weight=1)

        hdr = tk.Frame(p, bg=SURFACE)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        hleft = tk.Frame(hdr, bg=SURFACE)
        hleft.pack(side="left")
        tk.Label(hleft, text="Live Boost", bg=SURFACE, fg=ON_SURFACE, font=(self.f_ui, 17, "bold")).pack(anchor="w")
        tk.Label(hleft, text="Keeps GameLoop & MuMu engines scheduled smoothly in real time — priorities restored automatically on stop.",
                 bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9)).pack(anchor="w")

        # Row 1: Hero Control Card + Working Option Checkboxes
        ctrl = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE, padx=14, pady=12)
        ctrl.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ctrl.grid_columnconfigure(0, weight=5)
        ctrl.grid_columnconfigure(1, weight=6)

        bl = tk.Frame(ctrl, bg=SURFACE_CONTAINER)
        bl.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        brow = tk.Frame(bl, bg=SURFACE_CONTAINER)
        brow.pack(anchor="w", fill="x")
        tk.Label(brow, text="Engine Scheduler", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                 font=(self.f_ui, 12, "bold")).pack(side="left")
        self.live_badge = StatusBadge(brow, text="○ STANDBY", tone="muted", font_size=8)
        self.live_badge.pack(side="left", padx=(10, 0))

        self.live_detail = tk.Label(
            bl,
            text="Not running. Engine priorities are untouched. Click 'Start Live Boost' to activate.",
            bg=SURFACE_CONTAINER,
            fg=ON_SURFACE_VARIANT,
            font=(self.f_ui, 9),
            anchor="w",
            justify="left",
            wraplength=400,
        )
        self.live_detail.pack(anchor="w", pady=(6, 10))

        bbtns = tk.Frame(bl, bg=SURFACE_CONTAINER)
        bbtns.pack(anchor="w")
        self.btn_live = PrimaryButton(bbtns, "Start Live Boost", self.toggle_live, variant="primary", padx=16, pady=7)
        self.btn_live.pack(side="left", padx=(0, 8))
        PrimaryButton(bbtns, "Scan Processes", self.scan_procs, variant="ghost", padx=11, pady=7).pack(side="left")

        # Right side of control card: WORKING CHECKBOXES with live status badges!
        br = self._card(ctrl, bg=SURFACE_CONTAINER_HIGH, border=OUTLINE_VARIANT, padx=12, pady=10)
        br.grid(row=0, column=1, sticky="nsew")

        tk.Label(br, text="EMULATOR TARGETS & ACTIVE OPTIONS (CLICK TO TOGGLE)", bg=SURFACE_CONTAINER_HIGH,
                 fg=ACCENT_LAVENDER, font=(self.f_ui, 8, "bold")).pack(anchor="w", pady=(0, 6))

        saved = set(self.cfg.get("profiles", list(PROFILES)))
        self.prof_cbs = {}
        emu_row = tk.Frame(br, bg=SURFACE_CONTAINER_HIGH)
        emu_row.pack(fill="x", pady=(0, 6))
        for prof in PROFILES:
            cb = SmoothCheckBox(
                emu_row,
                text=prof,
                checked=(prof in saved),
                command=lambda _v: self._on_live_opt_changed(),
                bg=SURFACE_CONTAINER_HIGH,
                font_size=9,
                show_status=True,
                initial_status="ENABLED" if prof in saved else "OFF",
                initial_tone="violet" if prof in saved else "muted",
            )
            cb.pack(side="left", padx=(0, 14))
            self.prof_cbs[prof] = cb

        self.opt_boost_cb = SmoothCheckBox(
            br,
            text="Engine boost: High priority + opt out of Windows EcoQoS throttling",
            checked=bool(self.cfg.get("boost", True)),
            command=lambda _v: self._on_live_opt_changed(),
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="ARMED · READY" if self.cfg.get("boost", True) else "OFF",
            initial_tone="violet" if self.cfg.get("boost", True) else "muted",
        )
        self.opt_boost_cb.pack(fill="x", pady=3)

        self.opt_lower_cb = SmoothCheckBox(
            br,
            text="Lower competing background apps (>8% CPU) — restored on stop, never closes",
            checked=bool(self.cfg.get("lower", False)),
            command=lambda v: self._on_lower_bg_toggle(v),
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="ARMED · READY" if self.cfg.get("lower", False) else "OFF",
            initial_tone="violet" if self.cfg.get("lower", False) else "muted",
        )
        self.opt_lower_cb.pack(fill="x", pady=3)

        self.opt_auto_cb = SmoothCheckBox(
            br,
            text="Auto-start Live Boost automatically when a selected emulator is running",
            checked=bool(self.cfg.get("auto_boost", False)),
            command=lambda v: self._on_auto_boost_toggle(v),
            bg=SURFACE_CONTAINER_HIGH,
            font_size=9,
            show_status=True,
            initial_status="WORKING · ARMED" if self.cfg.get("auto_boost", False) else "OFF",
            initial_tone="ok" if self.cfg.get("auto_boost", False) else "muted",
        )
        self.opt_auto_cb.pack(fill="x", pady=3)

        erow = tk.Frame(br, bg=SURFACE_CONTAINER_HIGH)
        erow.pack(fill="x", pady=(6, 0))
        tk.Label(erow, text="Extra process names:", bg=SURFACE_CONTAINER_HIGH, fg=ON_SURFACE_VARIANT,
                 font=(self.f_ui, 8)).pack(side="left")
        self.extra_var = tk.StringVar(value=self.cfg.get("extra", ""))
        ent = ttk.Entry(erow, textvariable=self.extra_var, width=32)
        ent.pack(side="left", padx=6, fill="x", expand=True)
        ent.bind("<FocusOut>", lambda _e: self._save_cfg())

        # Row 2: 5 Live Boost Metric Tiles
        mt = tk.Frame(p, bg=SURFACE)
        mt.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        for c in range(5):
            mt.grid_columnconfigure(c, weight=1, uniform="live_m")

        m1, self.lv_syscpu_v, self.lv_syscpu_s = self._metric_tile(mt, "System CPU", ON_SURFACE)
        m1.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.lv_syscpu_v.config(text="0.0%")
        self.lv_syscpu_s.config(text="All cores")

        m2, self.lv_ram_v, self.lv_ram_s = self._metric_tile(mt, "System RAM", INFO)
        m2.grid(row=0, column=1, sticky="nsew", padx=3)
        self.lv_ram_v.config(text="0.0%")
        self.lv_ram_s.config(text="-- / -- GB")

        m3, self.lv_eng_v, self.lv_eng_s = self._metric_tile(mt, "Engine Load", SUCCESS)
        m3.grid(row=0, column=2, sticky="nsew", padx=3)
        self.lv_eng_v.config(text="0.0%")
        self.lv_eng_s.config(text="0 MB · none")

        m4, self.lv_stall_v, self.lv_stall_s = self._metric_tile(mt, "Stalls (60s)", WARNING)
        m4.grid(row=0, column=3, sticky="nsew", padx=3)
        self.lv_stall_v.config(text="0")
        self.lv_stall_s.config(text="worst 0 ms")

        m5, self.lv_cnt_v, self.lv_cnt_s = self._metric_tile(mt, "Active Tweaks", ACCENT_LAVENDER)
        m5.grid(row=0, column=4, sticky="nsew", padx=(5, 0))
        self.lv_cnt_v.config(text="0 / 0")
        self.lv_cnt_s.config(text="boosted / lowered")

        # Row 3: Mirrored PresentMon Live Strip + CPU Graph
        mid = tk.Frame(p, bg=SURFACE)
        mid.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        mid.grid_columnconfigure(0, weight=1)

        pm_strip = self._card(mid, bg=SURFACE_CONTAINER_LOW, border=SECONDARY, padx=12, pady=7)
        pm_strip.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tk.Label(pm_strip, text="PRESENTMON LIVE TELEMETRY:", bg=SURFACE_CONTAINER_LOW, fg=ON_SECONDARY_CONTAINER,
                 font=(self.f_ui, 8, "bold")).pack(side="left")
        self.lv_pm_readout = tk.Label(
            pm_strip,
            text="Bundled PresentMon ready — check 'PresentMon Live FPS & Frame-Time Monitor' on Home or start in FPS & Frame Time.",
            bg=SURFACE_CONTAINER_LOW,
            fg=ON_SURFACE_VARIANT,
            font=(self.f_mono, 8),
        )
        self.lv_pm_readout.pack(side="left", padx=10)
        PrimaryButton(pm_strip, "Open FPS Panel", lambda: self._switch_page("fps"), variant="teal", padx=10, pady=3).pack(side="right")

        gcard = self._card(mid, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=12, pady=8)
        gcard.grid(row=1, column=0, sticky="ew")
        gh = tk.Frame(gcard, bg=SURFACE_CONTAINER)
        gh.pack(fill="x", pady=(0, 4))
        tk.Label(gh, text="CPU Usage History (last 90 s)", bg=SURFACE_CONTAINER, fg=ON_SURFACE,
                 font=(self.f_ui, 9, "bold")).pack(side="left")
        tk.Label(gh, text="● System CPU (lavender-white)    ● Emulator Engine CPU (violet)",
                 bg=SURFACE_CONTAINER, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 8)).pack(side="right")
        self.canvas = tk.Canvas(gcard, height=105, bg=BG_INPUT, highlightthickness=1,
                                highlightbackground=OUTLINE_VARIANT)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._draw_live_chart())

        # Row 4: Active Emulator Engine Processes Table
        ecard = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=12, pady=8)
        ecard.grid(row=4, column=0, sticky="nsew")
        ecard.grid_rowconfigure(1, weight=1)
        ecard.grid_columnconfigure(0, weight=1)
        tk.Label(
            ecard,
            text="Detected Emulator Engine Processes (Anti-cheat & protected processes are always excluded)",
            bg=SURFACE_CONTAINER,
            fg=ON_SURFACE_VARIANT,
            font=(self.f_ui, 8, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))

        ecols = ("pid", "name", "profile", "prio", "ecoqos", "cpu", "ram")
        self.eng_tree = ttk.Treeview(ecard, columns=ecols, show="headings", selectmode="browse", height=5)
        for col, title, w, anc in (
            ("pid", "PID", 68, "center"),
            ("name", "Process", 190, "w"),
            ("profile", "Emulator", 110, "center"),
            ("prio", "Priority", 95, "center"),
            ("ecoqos", "EcoQoS", 115, "center"),
            ("cpu", "CPU %", 80, "e"),
            ("ram", "RAM (MB)", 90, "e"),
        ):
            self.eng_tree.heading(col, text=title)
            self.eng_tree.column(col, width=w, anchor=anc, stretch=(col in ("name", "ecoqos")))
        esb = ttk.Scrollbar(ecard, orient="vertical", command=self.eng_tree.yview)
        self.eng_tree.configure(yscrollcommand=esb.set)
        self.eng_tree.grid(row=1, column=0, sticky="nsew")
        esb.grid(row=1, column=1, sticky="ns")

    # ========================================================================= PAGE 6: ACTIVITY LOG
    def _build_log_page(self, p):
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(2, weight=1)

        hdr = tk.Frame(p, bg=SURFACE)
        hdr.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        hleft = tk.Frame(hdr, bg=SURFACE)
        hleft.pack(side="left")
        tk.Label(hleft, text="Activity Log", bg=SURFACE, fg=ON_SURFACE, font=(self.f_ui, 17, "bold")).pack(anchor="w")
        tk.Label(hleft, text="Real-time stream of diagnostics, applied fixes, Live Boost actions, and bundled PresentMon events.",
                 bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9)).pack(anchor="w")

        bar = tk.Frame(p, bg=SURFACE)
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        PrimaryButton(bar, "Copy Log", self.copy_log, variant="ghost").pack(side="left", padx=(0, 6))
        PrimaryButton(bar, "Save Log...", self.save_log, variant="teal").pack(side="left", padx=(0, 6))
        PrimaryButton(bar, "Clear Log", self.clear_log, variant="danger").pack(side="left")
        self.log_count_lbl = tk.Label(bar, text="0 events", bg=SURFACE, fg=ON_SURFACE_VARIANT, font=(self.f_ui, 9))
        self.log_count_lbl.pack(side="right")

        box = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=2, pady=2)
        box.grid(row=2, column=0, sticky="nsew")
        box.grid_rowconfigure(0, weight=1)
        box.grid_columnconfigure(0, weight=1)

        self.logbox = tk.Text(
            box,
            bg=BG_INPUT,
            fg=ON_SURFACE,
            insertbackground=ON_SURFACE,
            selectbackground=PRIMARY_CONTAINER,
            selectforeground=ON_PRIMARY_CONTAINER,
            relief="flat",
            wrap="word",
            font=(self.f_mono, 9),
            padx=12,
            pady=10,
            state="disabled",
        )
        self.logbox.tag_configure("ts", foreground=TEXT_MUTED)
        self.logbox.tag_configure("ok", foreground=SUCCESS)
        self.logbox.tag_configure("undo", foreground=ON_SECONDARY_CONTAINER)
        self.logbox.tag_configure("warn", foreground=WARNING)
        self.logbox.tag_configure("err", foreground=ERROR)
        self.logbox.tag_configure("pm", foreground=ACCENT_LAVENDER)
        lsb = ttk.Scrollbar(box, orient="vertical", command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=lsb.set)
        self.logbox.grid(row=0, column=0, sticky="nsew")
        lsb.grid(row=0, column=1, sticky="ns")
        self._log_lines = 0

    # ========================================================================= PAGE 7: SETTINGS & SAFETY
    def _build_settings_page(self, p):
        p.grid_columnconfigure(0, weight=1)
        self._page_heading(p, "Settings & Safety", "Preferences, backups, undo controls, and Render Smooth 3.0 hard safety guarantees.")

        c1 = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=16, pady=14)
        c1.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        c1.grid_columnconfigure(0, weight=1)

        tk.Label(c1, text="PREFERENCES (SAVED LOCALLY)", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                 font=(self.f_ui, 8, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 8))

        self.set_cb_auto = SmoothCheckBox(
            c1,
            text="Start Live Boost automatically when an emulator engine is running",
            checked=bool(self.cfg.get("auto_boost", False)),
            command=self._on_auto_boost_toggle,
            bg=SURFACE_CONTAINER,
            font_size=9,
            show_status=True,
            initial_status="WORKING · ARMED" if self.cfg.get("auto_boost", False) else "OFF",
            initial_tone="ok" if self.cfg.get("auto_boost", False) else "muted",
        )
        self.set_cb_auto.grid(row=1, column=0, sticky="ew", pady=4)

        self.set_cb_lower = SmoothCheckBox(
            c1,
            text="Allow Live Boost to lower competing background apps (>8% CPU)",
            checked=bool(self.cfg.get("lower", False)),
            command=self._on_lower_bg_toggle,
            bg=SURFACE_CONTAINER,
            font_size=9,
            show_status=True,
            initial_status="ARMED · READY" if self.cfg.get("lower", False) else "OFF",
            initial_tone="violet" if self.cfg.get("lower", False) else "muted",
        )
        self.set_cb_lower.grid(row=2, column=0, sticky="ew", pady=4)

        tk.Frame(c1, height=1, bg=OUTLINE_VARIANT).grid(row=3, column=0, sticky="ew", pady=12)
        btns = tk.Frame(c1, bg=SURFACE_CONTAINER)
        btns.grid(row=4, column=0, sticky="ew")
        PrimaryButton(btns, "Open Backup Folder", self._open_backup_folder, variant="ghost").pack(side="left", padx=(0, 8))
        PrimaryButton(btns, "Undo Every Applied Fix", self._undo_all_fixes, variant="danger").pack(side="left", padx=(0, 8))
        PrimaryButton(btns, "Restore Bundled PresentMon", self._reset_to_bundled_pm, variant="teal").pack(side="left", padx=(0, 8))
        if IS_WIN and not is_admin():
            PrimaryButton(btns, "Restart as Administrator", self._admin, variant="primary").pack(side="left")

        # Hard Safety Rules Card
        c2 = self._card(p, bg=SURFACE_CONTAINER_LOW, border=SECONDARY, padx=16, pady=14)
        c2.grid(row=2, column=0, sticky="ew", pady=(0, 12))
        tk.Label(c2, text="HARD SAFETY GUARANTEES", bg=SURFACE_CONTAINER_LOW, fg=ON_SECONDARY_CONTAINER,
                 font=(self.f_ui, 9, "bold")).pack(anchor="w", pady=(0, 6))
        rules = (
            "• NO DLL injection  ·  NO render hooks  ·  NO reading or writing emulator memory or files\n"
            "• NEVER touches anti-cheat or protected processes (TenProtect, ACE, Vanguard, EasyAntiCheat, BattlEye, Defender, OBS, PresentMon)\n"
            "• Every Windows registry/power/boot setting change is backed up in %APPDATA%\\RenderSmooth\\backup.json and 100% reversible\n"
            "• Intel PresentMon 2.3.1 x64 is bundled directly inside RenderSmooth.exe and uses read-only Windows ETW tracing only"
        )
        tk.Label(c2, text=rules, bg=SURFACE_CONTAINER_LOW, fg=ON_SURFACE, font=(self.f_ui, 9),
                 justify="left", anchor="w", wraplength=860).pack(anchor="w")

        # About & Branding Card
        c3 = self._card(p, bg=SURFACE_CONTAINER, border=OUTLINE_VARIANT, padx=16, pady=12)
        c3.grid(row=3, column=0, sticky="ew")
        tk.Label(c3, text=f"{APP} {VERSION}  ·  Designed & built by {DEV} ({HANDLE_TAG})",
                 bg=SURFACE_CONTAINER, fg=ON_SURFACE, font=(self.f_ui, 10, "bold")).pack(anchor="w")
        tk.Label(c3, text=f"Data folder: {DATA_DIR}   |   Backup file: {BACKUP}",
                 bg=SURFACE_CONTAINER, fg=TEXT_MUTED, font=(self.f_mono, 8)).pack(anchor="w", pady=(4, 0))
        lnk = tk.Label(c3, text=f"Telegram Support: {TELEGRAM_URL}", bg=SURFACE_CONTAINER, fg=ACCENT_LAVENDER,
                       font=(self.f_ui, 9, "bold"), cursor="hand2")
        lnk.pack(anchor="w", pady=(4, 0))
        lnk.bind("<Button-1>", lambda _e: webbrowser.open(TELEGRAM_URL))

    # ========================================================================= ACTIONS & LIVE STATUS SYNC
    def _admin(self):
        self._save_cfg()
        self._cleanup_all()
        relaunch_as_admin()
        self.destroy()

    def _open_backup_folder(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        open_path_in_shell(DATA_DIR)

    def _all_target_exes(self):
        seen = set()
        out = []
        for e in list(self.detected_exes) + list(self.custom_exes):
            el = e.lower()
            if el not in seen:
                seen.add(el)
                out.append(e)
        return out

    def _save_cfg(self):
        profs = [p for p, cb in self.prof_cbs.items() if cb.get()] if hasattr(self, "prof_cbs") else list(PROFILES)
        boost_v = self.opt_boost_cb.get() if hasattr(self, "opt_boost_cb") else bool(self.cfg.get("boost", True))
        lower_v = self.opt_lower_cb.get() if hasattr(self, "opt_lower_cb") else bool(self.cfg.get("lower", False))
        auto_v = self.opt_auto_cb.get() if hasattr(self, "opt_auto_cb") else bool(self.cfg.get("auto_boost", False))
        extra_v = self.extra_var.get() if hasattr(self, "extra_var") else self.cfg.get("extra", "")
        save_config({
            "profiles": profs,
            "boost": boost_v,
            "lower": lower_v,
            "auto_boost": auto_v,
            "extra": extra_v,
            "custom_exes": list(self.custom_exes),
            "presentmon_path": str(self.pm_path) if (self.pm_path and not self.pm_is_bundled) else "",
            "last_cache_clear": self.last_cache_note,
            "theme_id": self.theme_id,
            "theme_dim": round(self.theme_dim, 2),
        })

    def _close(self):
        self._closing = True
        self._save_cfg()
        self._cleanup_all()
        self.destroy()

    def log(self, m):
        self._log_lines += 1
        low = str(m).lower()
        tag = "pm" if "[presentmon]" in low else (
            "err" if ("error" in low or "failed" in low) else (
                "warn" if ("warn" in low or "limited" in low or "admin" in low) else (
                    "undo" if ("undo" in low or "restored" in low) else (
                        "ok" if ("fix" in low or "boosted" in low or "started" in low or "working" in low or "applied" in low or "bundled" in low) else ""
                    )
                )
            )
        )
        self.logbox.config(state="normal")
        self.logbox.insert("end", f"[{datetime.datetime.now():%H:%M:%S}] ", "ts")
        if tag:
            self.logbox.insert("end", f"{m}\n", tag)
        else:
            self.logbox.insert("end", f"{m}\n")
        if self._log_lines > 2500:
            self.logbox.delete("1.0", "200.0")
            self._log_lines = 2301
        self.logbox.see("end")
        self.logbox.config(state="disabled")
        self.log_count_lbl.config(text=f"{self._log_lines} events")
        self.nav_items["log"].set_badge(str(self._log_lines) if self._log_lines < 1000 else "999+", "muted")

    def copy_log(self):
        txt = self.logbox.get("1.0", "end").strip()
        self.clipboard_clear()
        self.clipboard_append(txt)
        self.log("Activity log copied to clipboard.")

    def save_log(self):
        p = filedialog.asksaveasfilename(
            defaultextension=".txt",
            initialfile=f"render_smooth_log_{datetime.datetime.now():%Y%m%d_%H%M%S}.txt",
        )
        if not p:
            return
        Path(p).write_text(self.logbox.get("1.0", "end"), encoding="utf-8")
        self.log(f"Log saved to {p}")

    def clear_log(self):
        self.logbox.config(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.config(state="disabled")
        self._log_lines = 0
        self.log_count_lbl.config(text="0 events")
        self.nav_items["log"].set_badge("", "muted")

    # ---- Live Windows fix status verification
    def _sync_fix_status_async(self):
        exes = self._all_target_exes()
        cache_note = self.last_cache_note

        def work():
            res = check_all_fixes_status(exes, cache_note)
            self.q.put(("fix_status", res))

        threading.Thread(target=work, daemon=True).start()

    def _apply_fix_status_ui(self, status_map):
        self.fix_status_map = status_map
        applied_cnt = 0
        for key, (is_app, badge_txt, tone) in status_map.items():
            if is_app:
                applied_cnt += 1
            # Update Fixes page checkbox + card border
            if key in self.fix_cbs and key not in self._busy_fixes:
                self.fix_cbs[key].set(is_app, notify=False)
                self.fix_cbs[key].set_status(f"● {badge_txt}" if is_app else f"○ {badge_txt}", tone)
            if key in self.fix_cards:
                bd = "#0F766E" if is_app else OUTLINE_VARIANT
                self.fix_cards[key].config(highlightbackground=bd, highlightcolor=bd)
            # Update Home quick-controls checkbox
            if key in self.home_fix_cbs and key not in self._busy_fixes:
                self.home_fix_cbs[key].set(is_app, notify=False)
                self.home_fix_cbs[key].set_status(f"● {badge_txt}" if is_app else f"○ {badge_txt}", tone)

        total = len(FIXES)
        self.fix_summary_lbl.config(
            text=f"Applied & Working on Windows: {applied_cnt} of {total}",
            fg=SUCCESS if applied_cnt > 0 else ON_SURFACE_VARIANT,
        )
        self.home_fixes_val.config(text=f"{applied_cnt} / {total} Working", fg=SUCCESS if applied_cnt > 0 else WARNING)
        active_names = [k.replace("_", " ").title() for k, v in status_map.items() if v[0]]
        self.home_fixes_sub.config(
            text=("Active: " + ", ".join(active_names[:3])) if active_names else "No fixes applied yet — click any checkbox below."
        )
        self.nav_items["fixes"].set_badge(f"{applied_cnt} ON" if applied_cnt else "", "ok" if applied_cnt else "muted")
        self._draw_fix_progress_bar(applied_cnt, total)
        self._update_home_snapshot()

    # ---- Interactive Checkbox Handlers (Fixes + Home)
    def _on_home_fix_toggle(self, key, want_on):
        self._on_fix_checkbox_toggle(key, want_on)

    def _on_fix_checkbox_toggle(self, key, want_on):
        if key in self._busy_fixes:
            return
        per_exe = FIXES[key][4]
        if per_exe and want_on and not self._all_target_exes():
            # Re-scan once in case emulator started since launch
            emus = find_emulators()
            self.detected_exes = [e for v in emus.values() for e in v]
            self._refresh_exe_listbox()
        if per_exe and want_on and not self._all_target_exes():
            ans = messagebox.askyesno(
                APP,
                "No GameLoop or MuMu executable was auto-detected on this PC yet.\n\n"
                "Would you like to browse and select an emulator .exe now so this fix can be applied?",
            )
            if ans:
                self.add_exe()
            if not self._all_target_exes():
                # Revert checkbox & clearly show why it isn't active yet
                for store in (self.fix_cbs, self.home_fix_cbs):
                    if key in store:
                        store[key].set(False, notify=False)
                        store[key].set_status("⚠ ADD EXE FIRST", "warn")
                self.log(f"FIX '{FIXES[key][0]}' skipped: no emulator executable selected yet.")
                return

        self._run_fixes([key], undo=(not want_on))

    def _on_row_fix_action(self, key, undo):
        if not undo and FIXES[key][4] and not self._all_target_exes():
            self._on_fix_checkbox_toggle(key, True)
            return
        self._run_fixes([key], undo)

    def _run_fixes(self, keys, undo):
        if not keys:
            self.log("No fixes selected.")
            return
        if not undo and "hyperv" in keys and not messagebox.askyesno(
            APP,
            "Turning off the hypervisor breaks WSL2, Docker Desktop and Windows Sandbox until you undo it, "
            "and needs a Windows restart. Continue?",
        ):
            keys = [k for k in keys if k != "hyperv"]
            if "hyperv" in self.fix_cbs:
                st = self.fix_status_map.get("hyperv", (False, "NOT APPLIED", "muted"))
                self.fix_cbs["hyperv"].set(st[0], notify=False)
                self.fix_cbs["hyperv"].set_status(st[1], st[2])
        if not keys:
            return

        exes = self._all_target_exes()
        action = "Undoing" if undo else "Applying"
        self.foot_status.config(text=f"{action} {len(keys)} fix(es)...", fg=ACCENT_LAVENDER)
        for k in keys:
            self._busy_fixes.add(k)
            msg = "⚡ UNDOING..." if undo else "⚡ APPLYING..."
            for store in (self.fix_cbs, self.home_fix_cbs):
                if k in store:
                    store[k].set_status(msg, "violet")

        def work():
            for k in keys:
                label, _desc, fn, _bkey, _pe = FIXES[k]
                try:
                    res = fn(exes, undo=undo)
                except Exception as e:
                    res = f"error: {e}"
                if k == "cache" and not undo and "error" not in res.lower():
                    self.q.put(("cache_cleared", datetime.datetime.now().strftime("%H:%M")))
                self.q.put(("fix_one_done", k, undo, f"{'UNDO' if undo else 'FIX'} · {label}: {res}", res))
            self.q.put(("fixes_done",))

        threading.Thread(target=work, daemon=True).start()

    def apply_selected(self, undo=False):
        keys = [k for k, cb in self.fix_cbs.items() if cb.get()]
        if not keys:
            # Also support Undo All if user clicks Undo Selected while none checked? Better tell clearly.
            self.log("No fix checkboxes are checked. Check one or more fixes first.")
            return
        self._run_fixes(keys, undo)

    def _undo_all_fixes(self):
        if not messagebox.askyesno(APP, "Undo every reversible fix applied by Render Smooth?"):
            return
        reversible = [k for k, v in FIXES.items() if v[3] is not None]
        self._run_fixes(reversible, undo=True)

    # ---- Diagnosis actions
    def run_diagnosis(self):
        self.diag_status.config(text="Scanning Windows & emulators...")
        self.foot_status.config(text="Running diagnostics...", fg=ACCENT_LAVENDER)
        c_exes = list(self.custom_exes)
        pm_p = str(self.pm_path) if self.pm_path else ""

        def work():
            res = diagnose(c_exes, pm_p)
            self.q.put(("diag", res[0], res[1]))
            st = check_all_fixes_status(list(c_exes) + [e for v in res[1].values() for e in v], self.last_cache_note)
            self.q.put(("fix_status", st))

        threading.Thread(target=work, daemon=True).start()

    def _fix_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.findings):
            fx = self.findings[idx].get("fix")
            if fx and fx in FIXES:
                self._run_fixes([fx], False)

    def add_exe(self):
        p = filedialog.askopenfilename(title="Select an emulator executable", filetypes=[("Executables", "*.exe")])
        if p:
            p = os.path.normpath(p)
            if is_protected(Path(p).name):
                messagebox.showwarning(APP, "Protected / anti-cheat executables cannot be added.")
                return
            if p.lower() not in {e.lower() for e in self._all_target_exes()}:
                self.custom_exes.append(p)
                self._save_cfg()
                self._refresh_exe_listbox()
                self.log(f"Added executable: {p}")
                self.run_diagnosis()

    def remove_selected_exe(self):
        sel = self.exebox.curselection()
        if not sel:
            return
        line = self.exebox.get(sel[0])
        for e in list(self.custom_exes):
            if e in line:
                self.custom_exes.remove(e)
                self._save_cfg()
                self._refresh_exe_listbox()
                self.log(f"Removed custom executable: {e}")
                self.run_diagnosis()
                return
        messagebox.showinfo(APP, "Auto-detected emulator executables refresh on each scan; only custom-added executables can be removed manually.")

    def _refresh_exe_listbox(self):
        self.exebox.delete(0, "end")
        all_e = self._all_target_exes()
        for e in self.detected_exes:
            c = classify(Path(e).name)
            tag = f"[{c[0]}]" if c else "[Detected]"
            self.exebox.insert("end", f"  {tag:14s} {e}")
        for e in self.custom_exes:
            if e.lower() not in {d.lower() for d in self.detected_exes}:
                self.exebox.insert("end", f"  {'[Custom]':14s} {e}")
        self.exe_count_lbl.config(text=f"{len(all_e)} executable(s)")

    def export_report(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="render_smooth_report.txt")
        if not p:
            return
        lines = [
            f"{APP} {VERSION} report  —  {datetime.datetime.now():%Y-%m-%d %H:%M}",
            f"Author: {DEV} ({HANDLE_TAG})",
            "",
            "--- DIAGNOSIS ---",
        ]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        if self.pm_last_stats:
            s = self.pm_last_stats
            lines += [
                "",
                "--- BUNDLED PRESENTMON FPS & FRAME TIME ---",
                f"Target: {s.get('active_target', '--')}",
                f"FPS: {s.get('fps', 0):.1f} (Avg {s.get('avg_fps', 0):.1f} | 1% Low {s.get('low1_fps', 0):.1f} | 0.1% Low {s.get('low01_fps', 0):.1f})",
                f"Frame Time: Avg {s.get('avg_ms', 0):.2f} ms | P95 {s.get('p95_ms', 0):.2f} ms | P99 {s.get('p99_ms', 0):.2f} ms | Jitter {s.get('jitter_ms', 0):.2f} ms",
                f"Stutters: {s.get('stutters', 0)} ({s.get('stutter_pct', 0):.2f}%) | Smoothness: {s.get('smooth_score', 0)}/100",
                f"Present Mode: {s.get('present_mode') or '--'}",
            ]
        lines += ["", "--- ACTIVITY LOG ---", self.logbox.get("1.0", "end")]
        Path(p).write_text("\n".join(lines), encoding="utf-8")
        self.log(f"Report saved to {p}")

    # ---- Live Boost & Option Checkbox Handlers
    def _on_live_opt_changed(self):
        self._save_cfg()
        running = bool(self.booster and self.booster.is_alive())
        if running and self.booster:
            profs = [p for p, cb in self.prof_cbs.items() if cb.get()]
            self.booster.update_opts(profiles=profs, boost=self.opt_boost_cb.get())
        self._refresh_live_checkbox_statuses()
        self.log(
            f"Live Boost options updated: profiles={', '.join(p for p, c in self.prof_cbs.items() if c.get()) or 'none'}, "
            f"engine_boost={'ON' if self.opt_boost_cb.get() else 'OFF'}"
        )

    def _on_lower_bg_toggle(self, val):
        val = bool(val)
        if hasattr(self, "home_cb_lower") and self.home_cb_lower.get() != val:
            self.home_cb_lower.set(val, notify=False)
        if hasattr(self, "opt_lower_cb") and self.opt_lower_cb.get() != val:
            self.opt_lower_cb.set(val, notify=False)
        if hasattr(self, "set_cb_lower") and self.set_cb_lower.get() != val:
            self.set_cb_lower.set(val, notify=False)
        if self.booster and self.booster.is_alive():
            self.booster.update_opts(lower=val)
        self._save_cfg()
        self._refresh_live_checkbox_statuses()
        self.log(f"Lower competing background apps {'ENABLED' if val else 'DISABLED'}.")

    def _on_auto_boost_toggle(self, val):
        val = bool(val)
        for attr in ("home_cb_auto", "opt_auto_cb", "set_cb_auto"):
            cb = getattr(self, attr, None)
            if cb is not None and cb.get() != val:
                cb.set(val, notify=False)
        self._save_cfg()
        self._refresh_live_checkbox_statuses()
        self.log(f"Auto-start Live Boost {'WORKING · ARMED' if val else 'OFF'}.")

    def _on_home_boost_toggle(self, val):
        running = bool(self.booster and self.booster.is_alive())
        if val and not running:
            self.toggle_live()
        elif not val and running:
            self.toggle_live()

    def _refresh_live_checkbox_statuses(self, counts=None, running=None):
        if running is None:
            running = bool(self.booster and self.booster.is_alive())
        st = self._last_live_stats
        cnts = counts if counts is not None else st.get("counts", {})
        boosted_n = st.get("boosted", 0)
        lowered_n = st.get("lowered", 0)

        for prof, cb in self.prof_cbs.items():
            n_run = cnts.get(prof, 0)
            if not cb.get():
                cb.set_status("○ OFF", "muted")
            elif n_run > 0:
                cb.set_status(f"● WORKING ({n_run} running)", "ok")
            elif running:
                cb.set_status("● ACTIVE · WATCHING", "ok")
            else:
                cb.set_status("● ENABLED (ready)", "violet")

        # Engine boost checkbox
        if self.opt_boost_cb.get():
            if running:
                if self.opt_boost_cb.get() and boosted_n > 0:
                    self.opt_boost_cb.set_status(f"● WORKING ({boosted_n} boosted)", "ok")
                else:
                    self.opt_boost_cb.set_status("● WORKING · ACTIVE", "ok")
            else:
                self.opt_boost_cb.set_status("● ENABLED · READY", "violet")
        else:
            self.opt_boost_cb.set_status("○ OFF", "muted")

        # Lower background apps checkbox (synced across Home, Live Boost, Settings)
        lower_on = self.opt_lower_cb.get()
        if lower_on:
            if running:
                txt = f"● WORKING ({lowered_n} lowered)" if lowered_n > 0 else "● WORKING · ACTIVE"
                tone = "ok"
            else:
                txt, tone = "● ARMED · READY", "violet"
        else:
            txt, tone = "○ OFF", "muted"
        for attr in ("opt_lower_cb", "home_cb_lower", "set_cb_lower"):
            cb = getattr(self, attr, None)
            if cb is not None:
                cb.set(lower_on, notify=False)
                cb.set_status(txt, tone)

        # Auto-start checkbox (synced across Home, Live Boost, Settings)
        auto_on = self.opt_auto_cb.get()
        atxt, atone = ("● WORKING · ARMED", "ok") if auto_on else ("○ OFF", "muted")
        for attr in ("opt_auto_cb", "home_cb_auto", "set_cb_auto"):
            cb = getattr(self, attr, None)
            if cb is not None:
                cb.set(auto_on, notify=False)
                cb.set_status(atxt, atone)

        # Home Live Boost toggle checkbox
        self.home_cb_boost.set(running, notify=False)
        if running:
            btxt = f"● WORKING ({boosted_n} boosted)" if boosted_n > 0 else "● WORKING · ACTIVE"
            self.home_cb_boost.set_status(btxt, "ok")
        else:
            self.home_cb_boost.set_status("○ OFF", "muted")

    def scan_procs(self):
        self.log("Scanning running processes for emulator engines...")
        extra = {n.strip().lower() for n in self.extra_var.get().split(",") if n.strip()}

        def work():
            known, cand = [], []
            if psutil:
                for proc in psutil.process_iter(["pid", "name", "memory_info"]):
                    try:
                        n = (proc.info["name"] or "").lower()
                        if not n or is_protected(n):
                            continue
                        c = classify(n, extra)
                        rss = proc.info["memory_info"].rss / (1024 ** 2) if proc.info["memory_info"] else 0
                        if c:
                            known.append(f"{n} [pid {proc.info['pid']} · {c[0]}/{c[1]}]")
                        elif re.search(r"(mumu|nemu|emulator|vmm|headless|aow|nx)", n) or rss > 1500:
                            cand.append(f"{n} [pid {proc.info['pid']} · {rss:,.0f} MB]")
                    except Exception:
                        pass
            self.q.put(("scan_done", sorted(set(known)), sorted(set(cand))))

        threading.Thread(target=work, daemon=True).start()

    def _maybe_auto_boost(self):
        if self._auto_boost_tried:
            return
        if not (self.booster and self.booster.is_alive()):
            eng_finding = next((f["detail"] for f in self.findings if f["title"] == "Engine processes running"), "")
            if eng_finding and not eng_finding.startswith("none"):
                self._auto_boost_tried = True
                self.toggle_live(auto=True)

    def toggle_live(self, auto=False):
        if self.booster and self.booster.is_alive():
            if auto:
                return
            self.booster.stop_ev.set()
            self.btn_live.config(text="Stopping...", variant="danger")
            self.home_boost_btn.config(text="Stopping...", variant="danger")
            self.live_badge.set_status("⚡ STOPPING...", "warn")
            return
        self._save_cfg()
        profs = [p for p, cb in self.prof_cbs.items() if cb.get()]
        if not profs and not self.extra_var.get().strip():
            self.log("Live Boost: no emulator selected (enable GameLoop, MuMu Player, or add extra process names).")
        self.booster = Booster(self.q, {
            "profiles": profs,
            "boost": self.opt_boost_cb.get(),
            "lower": self.opt_lower_cb.get(),
            "extra": self.extra_var.get().split(","),
        })
        self.booster.start()
        self.btn_live.config(text="Stop Live Boost", variant="danger")
        self.home_boost_btn.config(text="Stop Live Boost", variant="danger")
        self.live_badge.set_status("● WORKING · ACTIVE", "ok")
        self.live_detail.config(text="Live Boost is WORKING — monitoring emulator engines & priorities.")
        self.home_boost_val.config(text="● WORKING · ACTIVE", fg=SUCCESS)
        self.home_boost_sub.config(text=f"Active for {', '.join(profs) or 'custom'}")
        self.nav_items["live"].set_badge("● ON", "ok")
        self.foot_status.config(text="Live Boost active", fg=SUCCESS)
        self._refresh_live_checkbox_statuses()
        self._update_home_snapshot()
        if auto:
            self.log("Auto-started Live Boost because an emulator engine was detected running.")

    def _set_booster_idle(self):
        self.btn_live.config(text="Start Live Boost", variant="primary")
        self.home_boost_btn.config(text="Start Live Boost", variant="primary")
        self.live_badge.set_status("○ STANDBY", "muted")
        self.live_detail.config(text="Not running. Engine priorities restored to original Windows values.")
        self.home_boost_val.config(text="Standby", fg=ACCENT_LAVENDER)
        self.home_boost_sub.config(text="Ready to boost GameLoop / MuMu")
        self.nav_items["live"].set_badge("", "muted")
        self.foot_status.config(text="Live Boost stopped", fg=ON_SURFACE_VARIANT)
        self._refresh_live_checkbox_statuses()
        self._update_home_snapshot()

    # ---- Bundled PresentMon FPS & Frame-Time Actions
    def _reset_to_bundled_pm(self):
        p, is_b = find_presentmon("")
        if p:
            self.pm_path = p
            self.pm_is_bundled = is_b
            self._save_cfg()
            self._update_pm_idle_ui()
            self.log(f"[PresentMon] Restored bundled Intel PresentMon at {self.pm_path}")
        else:
            self.log("[PresentMon] Bundled PresentMon.exe was not found in assets/ or executable.")

    def _refresh_target_procs(self):
        extra = {n.strip().lower() for n in self.extra_var.get().split(",") if n.strip()}
        items = [
            "Auto (emulators, fallback to active app)",
            "Auto (GameLoop / MuMu engines only)",
            "All visible presents",
        ]
        if psutil:
            for proc in psutil.process_iter(["pid", "name"]):
                try:
                    n = (proc.info["name"] or "").lower()
                    if not n or is_protected(n):
                        continue
                    c = classify(n, extra)
                    if c and c[1] == "engine":
                        items.append(f"{n} (PID {proc.info['pid']}) [{c[0]}]")
                except Exception:
                    pass
        cur = self.pm_target_var.get()
        seen = set()
        uniq = []
        for it in items:
            if it not in seen:
                seen.add(it)
                uniq.append(it)
        self.pm_target_cb.config(values=uniq)
        if cur in seen:
            self.pm_target_var.set(cur)

    def _parse_target_choice(self, text):
        if text == "All visible presents":
            return "all", "All visible presents"
        if text == "Auto (GameLoop / MuMu engines only)":
            return "auto", "GameLoop / MuMu engines only"
        if text == "Auto (emulators, fallback to active app)":
            return "auto_fallback", "Auto (GameLoop / MuMu + desktop fallback)"
        m = re.match(r"^(.+?)\s+\(PID\s+(\d+)\)", text)
        if m:
            return f"pid:{m.group(2)}", text
        return "name:" + text.strip(), text

    def browse_presentmon(self):
        p = filedialog.askopenfilename(
            title="Select custom PresentMon.exe",
            filetypes=[("PresentMon Executable", "*.exe"), ("All Files", "*.*")],
        )
        if p:
            self.pm_path = Path(os.path.normpath(p))
            self.pm_is_bundled = False
            self._save_cfg()
            self._update_pm_idle_ui()
            self.log(f"[PresentMon] Using custom path: {self.pm_path}")

    def _on_home_pm_toggle(self, val):
        running = bool(self.pm_monitor and self.pm_monitor.is_alive())
        if val and not running:
            self.toggle_pm()
        elif not val and running:
            self.toggle_pm()

    def _on_pm_cb_toggle(self, val):
        running = bool(self.pm_monitor and self.pm_monitor.is_alive())
        if val and not running:
            self.toggle_pm()
        elif not val and running:
            self.toggle_pm()

    def toggle_pm(self):
        if self.pm_monitor and self.pm_monitor.is_alive():
            self.btn_pm_toggle.config(text="Stopping...", variant="danger")
            self.home_pm_btn.config(text="Stopping...", variant="danger")
            threading.Thread(target=self.pm_monitor.stop, daemon=True).start()
            return
        if not self.pm_path or not Path(self.pm_path).exists():
            self.pm_path, self.pm_is_bundled = find_presentmon("")
        if not self.pm_path or not Path(self.pm_path).exists():
            for cb in (self.pm_cb, self.home_cb_pm):
                cb.set(False, notify=False)
                cb.set_status("⚠ NOT FOUND", "warn")
            messagebox.showinfo(
                APP,
                "PresentMon.exe was not found in the executable or assets folder.\n\n"
                "Click 'Restore Bundled Copy' or 'Use Custom Exe...' on the FPS & Frame Time page.",
            )
            return
        self._refresh_target_procs()
        tmode, tlabel = self._parse_target_choice(self.pm_target_var.get())
        self.pm_ft_hist.clear()
        self.pm_fps_hist.clear()
        self.pm_csv_rows.clear()
        self.pm_monitor = PresentMonMonitor(self.q, {
            "exe_path": str(self.pm_path),
            "target_mode": tmode,
            "target_label": tlabel,
            "profiles": [p for p, cb in self.prof_cbs.items() if cb.get()],
            "extra": {n.strip().lower() for n in self.extra_var.get().split(",") if n.strip()},
        })
        self.pm_monitor.start()
        self.btn_pm_toggle.config(text="Stop Monitor", variant="danger")
        self.home_pm_btn.config(text="Stop Monitor", variant="danger")
        self.pm_cb.set(True, notify=False)
        self.pm_cb.set_status("⚡ STARTING ETW...", "violet")
        self.home_cb_pm.set(True, notify=False)
        self.home_cb_pm.set_status("⚡ STARTING ETW...", "violet")
        self.home_pm_val.config(text="⚡ Starting ETW...", fg=ACCENT_LAVENDER)

    def _update_pm_idle_ui(self):
        lbl = "● BUNDLED · READY" if (self.pm_path and self.pm_is_bundled) else ("● READY" if self.pm_path else "⚠ NOT FOUND")
        tone = "ok" if self.pm_path else "warn"
        self.btn_pm_toggle.config(text="Start Monitor", variant="primary")
        self.home_pm_btn.config(text="Start FPS Monitor", variant="teal")
        self.pm_cb.set(False, notify=False)
        self.pm_cb.set_status(lbl, tone)
        self.home_cb_pm.set(False, notify=False)
        self.home_cb_pm.set_status(lbl, tone)
        self.pm_status_line.config(text=self._pm_path_text(), fg=ON_SUCCESS_CONTAINER if self.pm_path else WARNING)
        self.home_pm_val.config(text="Bundled · Ready" if self.pm_is_bundled else "Ready", fg=INFO)
        self.home_pm_sub.config(text=f"Intel PresentMon {BUNDLED_PM_VERSION} inside exe" if self.pm_is_bundled else str(self.pm_path))
        self.sb_pm_title.config(text="● PresentMon Bundled" if self.pm_is_bundled else "● PresentMon Ready",
                                fg=ON_SUCCESS_CONTAINER if self.pm_path else WARNING)
        self.sb_pm_sub.config(text=f"Intel {BUNDLED_PM_VERSION} built-in · ready" if self.pm_is_bundled else str(self.pm_path))
        self.nav_items["fps"].set_badge("READY" if self.pm_path else "!", "teal" if self.pm_path else "warn")
        self._update_home_snapshot()

    def export_pm_csv(self):
        p = filedialog.asksaveasfilename(
            defaultextension=".csv",
            initialfile=f"render_smooth_frametimes_{datetime.datetime.now():%Y%m%d_%H%M%S}.csv",
        )
        if not p:
            return
        lines = [
            f"# {APP} {VERSION} PresentMon Frame-Time Capture — {datetime.datetime.now():%Y-%m-%d %H:%M:%S}",
        ]
        if self.pm_last_stats:
            s = self.pm_last_stats
            lines.append(
                f"# Summary: FPS={s.get('fps', 0):.1f} Avg={s.get('avg_fps', 0):.1f} "
                f"1%Low={s.get('low1_fps', 0):.1f} AvgFT={s.get('avg_ms', 0):.2f}ms "
                f"P99={s.get('p99_ms', 0):.2f}ms Jitter={s.get('jitter_ms', 0):.2f}ms "
                f"Stutters={s.get('stutters', 0)} Smoothness={s.get('smooth_score', 0)}/100"
            )
        lines.append("frame_index,frame_time_ms,is_stutter")
        if self.pm_csv_rows:
            lines += list(self.pm_csv_rows)
        else:
            for i, (ft, st) in enumerate(self.pm_ft_hist):
                lines.append(f"{i + 1},{ft:.3f},{int(st)}")
        Path(p).write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.log(f"[PresentMon] Frame-time CSV saved to {p}")

    # ========================================================================= QUEUE PUMP
    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                kind = msg[0]
                if kind == "log":
                    self.log(msg[1])
                elif kind == "diag":
                    self._on_diag_result(msg[1], msg[2])
                elif kind == "fix_status":
                    self._apply_fix_status_ui(msg[1])
                elif kind == "cache_cleared":
                    self.last_cache_note = msg[1]
                    self._save_cfg()
                elif kind == "fix_one_done":
                    _, k, undo, log_line, raw_res = msg
                    self._busy_fixes.discard(k)
                    self.log(log_line)
                    if "error" in raw_res.lower() or "failed" in raw_res.lower() or "needs" in raw_res.lower():
                        tone = "warn" if "needs" in raw_res.lower() else "err"
                        short = raw_res[:32].upper()
                        for store in (self.fix_cbs, self.home_fix_cbs):
                            if k in store:
                                store[k].set_status(f"⚠ {short}", tone)
                elif kind == "fixes_done":
                    self.foot_status.config(text="Fixes updated · Verified", fg=SUCCESS)
                    self.run_diagnosis()
                elif kind == "scan_done":
                    known, cand = msg[1], msg[2]
                    self.log("Recognised emulator processes: " + (", ".join(known) or "none"))
                    self.log("Possible unrecognised emulator processes (add to Extra names if yours): " + (", ".join(cand) or "none"))
                elif kind == "stats":
                    self._on_live_stats(msg[1])
                elif kind == "booster_stopped":
                    self._set_booster_idle()
                elif kind == "pm_status":
                    self._on_pm_status(msg[1], msg[2])
                elif kind == "pm_stats":
                    self._on_pm_stats(msg[1])
                elif kind == "pm_idle":
                    self._on_pm_idle(msg[1])
                elif kind == "pm_error":
                    self._on_pm_error(msg[1])
        except queue.Empty:
            pass

        if self.booster and not self.booster.is_alive() and self.btn_live.cget("text") == "Stop Live Boost":
            self._set_booster_idle()
        if self.pm_monitor and not self.pm_monitor.is_alive() and self.btn_pm_toggle.cget("text") == "Stop Monitor":
            self._update_pm_idle_ui()
        self.after(90, self._poll)

    def _on_diag_result(self, findings, emus):
        self.findings = findings
        self.detected_exes = [e for v in emus.values() for e in v]
        self._populate_diag_tree()
        self._refresh_exe_listbox()

        bad = sum(1 for f in findings if f["sev"] == "BAD")
        warn = sum(1 for f in findings if f["sev"] == "WARN")
        ok = sum(1 for f in findings if f["sev"] == "OK")
        checks = max(1, ok + warn + bad)
        score = max(5, min(100, int(round(100.0 * (ok + 0.45 * warn) / checks))))
        self._health_score = score
        col = SUCCESS if score >= 80 else (WARNING if score >= 55 else ERROR)

        self.diag_bad_val.config(text=str(bad))
        self.diag_warn_val.config(text=str(warn))
        self.diag_ok_val.config(text=str(ok))
        self.health_val.config(text=f"{score}%", fg=col)
        self.home_health_val.config(text=f"{score}%", fg=col)
        self._draw_health_bar()

        issues = bad + warn
        if issues:
            sub_txt = f"{issues} item(s) need attention"
            self.health_sub.config(text=f"{issues} issue(s) ({bad} critical)", fg=col)
            self.home_health_sub.config(text=f"{issues} item(s) need attention", fg=col)
            self.diag_status.config(text=sub_txt, fg=col)
            self.home_diag_val.config(text=f"{issues} Issue{'s' if issues != 1 else ''}", fg=col)
        else:
            self.health_sub.config(text="All checks passed", fg=SUCCESS)
            self.home_health_sub.config(text="All checks passed", fg=SUCCESS)
            self.diag_status.config(text="All checks passed", fg=SUCCESS)
            self.home_diag_val.config(text="All Clear", fg=SUCCESS)

        found_profs = [p for p, v in emus.items() if v]
        emu_txt = " + ".join(found_profs) if found_profs else "None detected yet"
        mumu_info = ""
        if emus.get("MuMu Player"):
            mumu_info = "MuMu: " + ("MuMuVMM" if "MuMuVMM" in mumu_core_label(emus["MuMu Player"]) else "Nemu")
        self.home_diag_sub.config(
            text=f"{ok} passed · {len(self.detected_exes)} exe(s)" + (f" · {mumu_info}" if mumu_info else f" · {emu_txt}")
        )
        self.nav_items["diagnose"].set_badge(str(issues) if issues else "✓", "warn" if issues else "ok")
        self._update_admin_sidebar()
        self._update_home_snapshot()
        if self.cfg.get("auto_boost", False):
            self.after(300, self._maybe_auto_boost)

    def _on_live_stats(self, s):
        self._last_live_stats = s
        self.hist_total.append(s["total"])
        self.hist_eng.append(s["eng_cpu"])
        self.lv_syscpu_v.config(text=f"{s['total']:.1f}%")
        self.lv_ram_v.config(text=f"{s['ram']:.1f}%")
        self.lv_ram_s.config(text=f"{s.get('ram_used_gb', 0):.1f} / {s.get('ram_total_gb', 0):.1f} GB")
        per = "  ".join(f"{k}: {v}" for k, v in s["counts"].items()) or "none running"
        self.lv_eng_v.config(text=f"{s['eng_cpu']:.1f}%", fg=SUCCESS if s["counts"] else ON_SURFACE_VARIANT)
        self.lv_eng_s.config(text=f"{s['eng_mem'] / (1024 ** 2):,.0f} MB · {per}")
        self.lv_stall_v.config(text=str(s["hitches"]), fg=WARNING if s["hitches"] > 3 else SUCCESS)
        self.lv_stall_s.config(text=f"worst overshoot {s['worst']:.0f} ms")
        self.lv_cnt_v.config(text=f"{s['boosted']} / {s['lowered']}")
        self.lv_cnt_s.config(text="boosted / lowered")
        if self.booster and self.booster.is_alive():
            self.live_detail.config(
                text=f"WORKING · Boosted {s['boosted']} engine process(es) · {s['eng_cpu']:.1f}% engine CPU · {s['lowered']} background lowered · {s['hitches']} stall(s)/min."
            )
            self.home_boost_sub.config(text=f"{s['boosted']} boosted · {s['eng_cpu']:.1f}% engine CPU")

        self.eng_tree.delete(*self.eng_tree.get_children())
        for row in s.get("engines", []):
            self.eng_tree.insert(
                "", "end",
                values=(
                    row["pid"], row["name"], row["profile"], row["priority"],
                    row["ecoqos"], f"{row['cpu']:.1f}%", f"{row['ram_mb']:,.0f}",
                ),
            )
        self._refresh_live_checkbox_statuses(s.get("counts", {}), running=True)
        self._update_home_snapshot()
        if self.nav_items["live"].active:
            self._draw_live_chart()

    def _on_pm_status(self, state, text):
        if state == "running":
            self.pm_cb.set(True, notify=False)
            self.pm_cb.set_status("● WORKING · CAPTURING", "ok")
            self.home_cb_pm.set(True, notify=False)
            self.home_cb_pm.set_status("● WORKING · CAPTURING", "ok")
            self.pm_status_line.config(text=text, fg=SUCCESS)
            self.pm_target_lbl.config(text="Listening for frames...")
            self.home_pm_val.config(text="● WORKING · LIVE", fg=SUCCESS)
            self.home_pm_sub.config(text="Capturing Windows ETW frame times")
            self.sb_pm_title.config(text="● PresentMon Working", fg=ON_SUCCESS_CONTAINER)
            self.nav_items["fps"].set_badge("● LIVE", "ok")
        elif state == "stopped":
            self._update_pm_idle_ui()
            self.pm_presenters_lbl.config(text="Detected presenters: none yet", fg=TEXT_MUTED)
        else:
            self.pm_status_line.config(text=text, fg=ACCENT_LAVENDER)

    def _on_pm_error(self, err_msg):
        self.btn_pm_toggle.config(text="Start Monitor", variant="primary")
        self.home_pm_btn.config(text="Start FPS Monitor", variant="teal")
        self.pm_cb.set(False, notify=False)
        self.pm_cb.set_status("⚠ ERROR (see log)", "err")
        self.home_cb_pm.set(False, notify=False)
        self.home_cb_pm.set_status("⚠ ERROR", "err")
        self.pm_status_line.config(text=err_msg, fg=ERROR)
        self.home_pm_val.config(text="⚠ Monitor Error", fg=ERROR)
        self.home_pm_sub.config(text="Run as Administrator for ETW capture")
        self.nav_items["fps"].set_badge("!", "err")
        self.log(f"[PresentMon] ERROR: {err_msg}")
        if IS_WIN and not is_admin() and ("admin" in err_msg.lower() or "privilege" in err_msg.lower() or "access" in err_msg.lower()):
            if messagebox.askyesno(
                APP,
                "PresentMon is bundled and ready, but Windows requires Administrator privileges to start the ETW frame-time trace.\n\n"
                "Restart Render Smooth as Administrator now?",
            ):
                self._admin()

    def _format_presenters(self, proc_list):
        if not proc_list:
            return "Detected presenters: none yet (launch a game or select 'All visible presents')"
        parts = []
        for d in proc_list[:4]:
            avg_ft = d["sum_ft"] / max(1, d["count"])
            fps = (1000.0 / avg_ft) if avg_ft > 0.1 else 0.0
            tag = f" [{d['profile']}]" if d.get("profile") else ""
            parts.append(f"{d['app']} (PID {d['pid']}{tag}: {fps:.0f} FPS)")
        return "Presenting now:  " + "  ·  ".join(parts)

    def _on_pm_idle(self, info):
        self.pm_target_lbl.config(text=info.get("active_target", "Waiting for frames..."))
        self.pm_presenters_lbl.config(text=self._format_presenters(info.get("proc_list", [])), fg=ON_SURFACE_VARIANT)
        self.pm_cb.set_status("● WORKING · WAITING", "info")
        self.home_cb_pm.set_status("● WORKING · WAITING", "info")
        if self.pm_last_stats is None:
            self.pm_fps_sub.config(text=f"Elapsed {info.get('elapsed_s', 0)} s · {info.get('total_seen', 0)} raw presents")

    def _on_pm_stats(self, s):
        self.pm_last_stats = s
        for ft in s.get("ft_hist", [])[-12:]:
            self.pm_ft_hist.append(ft)
        self.pm_fps_hist.append(s["fps"])
        base_idx = len(self.pm_csv_rows) + 1
        for k, (ft, is_st) in enumerate(s.get("ft_hist", [])[-12:], start=base_idx):
            self.pm_csv_rows.append(f"{k},{ft:.3f},{int(is_st)}")

        self.pm_fps_val.config(text=f"{s['fps']:.1f} FPS", fg=INFO)
        self.pm_fps_sub.config(text=f"Avg: {s['avg_fps']:.1f} FPS")

        low_col = SUCCESS if s["low1_fps"] >= 55 else (WARNING if s["low1_fps"] >= 30 else ERROR)
        self.pm_low1_val.config(text=f"{s['low1_fps']:.1f} FPS", fg=low_col)
        self.pm_low1_sub.config(text=f"0.1% Low: {s['low01_fps']:.1f} FPS")

        self.pm_avgms_val.config(text=f"{s['avg_ms']:.2f} ms")
        self.pm_avgms_sub.config(text=f"Min {s['min_ms']:.1f} / Max {s['max_ms']:.1f} ms")

        self.pm_p99_val.config(text=f"{s['p99_ms']:.2f} ms")
        self.pm_p99_sub.config(text=f"P95: {s['p95_ms']:.2f} ms")

        sc_col = SUCCESS if s["smooth_score"] >= 80 else (WARNING if s["smooth_score"] >= 60 else ERROR)
        self.pm_jitter_val.config(text=f"{s['jitter_ms']:.2f} ms", fg=sc_col)
        self.pm_jitter_sub.config(text=f"Smoothness: {s['smooth_score']}/100")

        st_col = SUCCESS if s["stutters"] == 0 else (WARNING if s["stutter_pct"] < 3.0 else ERROR)
        self.pm_stut_val.config(text=str(s["stutters"]), fg=st_col)
        self.pm_stut_sub.config(text=f"{s['stutter_pct']:.2f}% · {s['frames']} frames")

        gpu_txt = f"{s['gpu_busy_ms']:.2f} ms" if s.get("gpu_busy_ms") is not None else "--"
        mode_txt = s.get("present_mode") or "--"
        self.pm_mode_badge.config(text=f"Present Mode: {mode_txt}  |  GPU Busy: {gpu_txt}")
        self.pm_target_lbl.config(text=f"{s.get('active_target', '--')}  ({s.get('total_seen', 0):,} frames)")
        self.pm_presenters_lbl.config(text=self._format_presenters(s.get("proc_list", [])), fg=ACCENT_LAVENDER)

        live_badge = f"● WORKING ({s['fps']:.1f} FPS)"
        self.pm_cb.set(True, notify=False)
        self.pm_cb.set_status(live_badge, "ok")
        self.home_cb_pm.set(True, notify=False)
        self.home_cb_pm.set_status(live_badge, "ok")
        self.home_pm_val.config(text=f"{s['fps']:.1f} FPS", fg=INFO)
        self.home_pm_sub.config(text=f"{s['avg_ms']:.1f} ms · 1% Low {s['low1_fps']:.1f} · Smooth {s['smooth_score']}/100")

        self.lv_pm_readout.config(
            text=(
                f"FPS {s['fps']:.1f}  ·  1% Low {s['low1_fps']:.1f}  ·  "
                f"Frame {s['avg_ms']:.2f} ms (P99 {s['p99_ms']:.2f} ms)  ·  "
                f"Jitter {s['jitter_ms']:.2f} ms  ·  Stutters {s['stutters']}  ·  Smooth {s['smooth_score']}/100"
            ),
            fg=ON_SECONDARY_CONTAINER,
        )
        self._update_home_snapshot()
        if self.nav_items["fps"].active:
            self._draw_fps_charts()

    def _update_home_snapshot(self):
        st = self._last_live_stats
        applied_n = sum(1 for v in self.fix_status_map.values() if v[0])
        total_f = len(FIXES)
        boost_txt = "ACTIVE" if (self.booster and self.booster.is_alive()) else "Standby"
        if self.pm_monitor and self.pm_monitor.is_alive() and self.pm_last_stats:
            pm_txt = f"{self.pm_last_stats['fps']:.1f} FPS ({self.pm_last_stats['avg_ms']:.1f} ms)"
        elif self.pm_path:
            pm_txt = f"Bundled Ready ({BUNDLED_PM_VERSION})"
        else:
            pm_txt = "Not found"
        self.home_snap_txt.config(
            text=f"CPU: {st['total']:.1f}%   ·   RAM: {st['ram']:.1f}%   ·   Boost: {boost_txt}   ·   PresentMon: {pm_txt}   ·   Fixes Working: {applied_n}/{total_f}"
        )

    # ========================================================================= CANVAS CHARTS
    def _draw_live_chart(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 60 or h < 30:
            return
        pad_l, pad_r, pad_t, pad_b = 34, 10, 8, 16
        gw = max(10, w - pad_l - pad_r)
        gh = max(10, h - pad_t - pad_b)
        for pct in (0, 25, 50, 75, 100):
            y = pad_t + gh * (1.0 - pct / 100.0)
            c.create_line(pad_l, y, pad_l + gw, y, fill=GRAPH_GRID)
            c.create_text(pad_l - 5, y, text=f"{pct}%", anchor="e", fill=TEXT_MUTED, font=(self.f_mono, 7))

        for hist, col in ((self.hist_total, "#E9DDFF"), (self.hist_eng, PRIMARY_GLOW)):
            n = len(hist)
            if n < 2:
                continue
            pts = []
            for i, v in enumerate(hist):
                x = pad_l + i * gw / float(n - 1)
                y = pad_t + gh * (1.0 - min(100.0, max(0.0, v)) / 100.0)
                pts += [x, y]
            c.create_line(*pts, fill=col, width=2, smooth=True)

    def _draw_fps_charts(self):
        self._draw_ft_graph()
        self._draw_fps_trend()
        self._draw_ft_histogram()

    def _draw_ft_graph(self):
        c = self.ft_canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 80 or h < 60:
            return
        pad_l, pad_r, pad_t, pad_b = 44, 12, 10, 18
        gw = max(10, w - pad_l - pad_r)
        gh = max(10, h - pad_t - pad_b)

        data = list(self.pm_ft_hist)
        peak = max((ft for ft, _ in data), default=33.33)
        y_max = max(33.33, min(100.0, math.ceil(peak * 1.2 / 10.0) * 10.0))

        for ms_val, lbl, col in (
            (8.33, "120 FPS · 8.3ms", "#35255A"),
            (16.67, "60 FPS · 16.7ms", "#134E4A"),
            (33.33, "30 FPS · 33.3ms", "#4C1D3D"),
        ):
            if ms_val <= y_max:
                y = pad_t + gh * (1.0 - ms_val / y_max)
                c.create_line(pad_l, y, pad_l + gw, y, fill=col, dash=(4, 3))
                c.create_text(pad_l - 4, y, text=f"{ms_val:.1f}", anchor="e", fill=TEXT_MUTED, font=(self.f_mono, 7))
                c.create_text(pad_l + gw - 4, y - 2, text=lbl, anchor="se", fill=TEXT_MUTED, font=(self.f_mono, 7))

        if not data:
            c.create_text(
                pad_l + gw / 2,
                pad_t + gh / 2,
                text="Bundled PresentMon ready — click the checkbox or 'Start Monitor' to plot real-time frame times",
                fill=ON_SURFACE_VARIANT,
                font=(self.f_ui, 9),
            )
            return

        n = len(data)
        coords = []
        base_y = pad_t + gh
        for i, (ft, is_stut) in enumerate(data):
            x = pad_l + i * gw / float(max(1, n - 1))
            y = pad_t + gh * (1.0 - min(y_max, ft) / y_max)
            coords.append((x, y, ft, is_stut))

        poly = [coords[0][0], base_y]
        for x, y, _, _ in coords:
            poly += [x, y]
        poly += [coords[-1][0], base_y]
        c.create_polygon(*poly, fill="#21103B", outline="")

        line_pts = []
        for x, y, _, _ in coords:
            line_pts += [x, y]
        c.create_line(*line_pts, fill=ACCENT_LAVENDER, width=2)
        for x, y, ft, is_stut in coords:
            if is_stut:
                c.create_oval(x - 3, y - 3, x + 3, y + 3, fill=ERROR, outline="#ffffff")
        c.create_text(pad_l + 6, pad_t + 6, text=f"{coords[-1][2]:.2f} ms", anchor="nw",
                      fill=ACCENT_LAVENDER, font=(self.f_mono, 9, "bold"))

    def _draw_fps_trend(self):
        c = self.fps_canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 60 or h < 40:
            return
        pad_l, pad_r, pad_t, pad_b = 34, 10, 8, 14
        gw = max(10, w - pad_l - pad_r)
        gh = max(10, h - pad_t - pad_b)

        data = list(self.pm_fps_hist)
        y_max = max(60.0, min(360.0, math.ceil(max(data, default=60.0) * 1.25 / 30.0) * 30.0))

        for frac in (0.0, 0.5, 1.0):
            val = y_max * frac
            y = pad_t + gh * (1.0 - frac)
            c.create_line(pad_l, y, pad_l + gw, y, fill=GRAPH_GRID)
            c.create_text(pad_l - 4, y, text=f"{val:.0f}", anchor="e", fill=TEXT_MUTED, font=(self.f_mono, 7))

        if not data:
            c.create_text(pad_l + gw / 2, pad_t + gh / 2, text="FPS trend will plot here",
                          fill=TEXT_MUTED, font=(self.f_ui, 8))
            return

        n = len(data)
        pts = []
        for i, v in enumerate(data):
            x = pad_l + i * gw / float(max(1, n - 1))
            y = pad_t + gh * (1.0 - min(y_max, v) / y_max)
            pts += [x, y]
        if len(pts) >= 4:
            c.create_line(*pts, fill=INFO, width=2)

    def _draw_ft_histogram(self):
        c = self.hist_canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        if w < 60 or h < 30:
            return
        s = self.pm_last_stats
        if not s or not s.get("hist_bins"):
            c.create_text(w / 2, h / 2, text="Frame-time histogram", fill=TEXT_MUTED, font=(self.f_ui, 8))
            return
        bins = s["hist_bins"]
        labels = s["hist_labels"]
        total = max(1, sum(bins))
        pad_b, pad_t = 15, 6
        gh = max(8, h - pad_t - pad_b)
        n = len(bins)
        slot = w / float(n)
        bar_w = max(4, int(slot - 4))
        for i, (cnt, lbl) in enumerate(zip(bins, labels)):
            frac = cnt / float(total)
            bh = int(gh * (frac ** 0.75)) if cnt else 1
            x0 = int(i * slot + 2)
            x1 = x0 + bar_w
            col = SUCCESS if i <= 4 else (PRIMARY_GLOW if i <= 6 else (WARNING if i <= 7 else ERROR))
            c.create_rectangle(x0, pad_t + gh - bh, x1, pad_t + gh, fill=col, outline="")
            c.create_text((x0 + x1) / 2, h - 7, text=lbl, fill=TEXT_MUTED, font=(self.f_mono, 6))

    def _draw(self):
        self._draw_live_chart()


def _enable_windows_dpi_awareness():
    if not IS_WIN:
        return
    try:
        u32 = ctypes.windll.user32
        try:
            u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            return
        except Exception:
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
            return
        except Exception:
            pass
        u32.SetProcessDPIAware()
    except Exception:
        pass


def _crash_log(text):
    """Append a startup/runtime crash to %APPDATA%\\RenderSmooth\\crash.log and return its path."""
    path = DATA_DIR / "crash.log"
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(f"\n[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {APP} {VERSION}\n{text}\n")
    except OSError:
        pass
    return path


def _show_fatal(text, path):
    try:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(APP, f"{APP} could not start.\n\n{text[-700:]}\n\nFull details: {path}")
        r.destroy()
    except Exception:
        pass


def _set_windows_app_identity():
    """Give the process its own AppUserModelID so the taskbar uses Render Smooth's icon."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AlphaN.RenderSmooth.3")
    except Exception:
        pass


def main():
    try:
        _enable_windows_dpi_awareness()
        _set_windows_app_identity()
        if psutil is None:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror(APP, "The 'psutil' package is missing.\nRun:  pip install psutil")
            return
        App().mainloop()
    except SystemExit:
        raise
    except BaseException:
        details = traceback.format_exc()
        path = _crash_log(details)
        _show_fatal(details, path)
        raise


if __name__ == "__main__":
    main()
