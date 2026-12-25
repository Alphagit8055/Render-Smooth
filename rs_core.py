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
VERSION = "3.1.7"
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
# 9 Homepage themes: all looping videos (the default is main.mp4). Video frames are packed by the
# build step into assets' themes.pak (JPEG frames, 20 fps) and decoded in-process with
# Pillow -- no native video DLL, no external player window, no injection.
THEMES = [
    {"id": "main", "bg": "#1D0C37", "name": "Render Smooth Main", "kind": "video", "src": "hd/main_hd.mp4",
     "preview": "theme_previews/theme_1_main.png", "pak": None},
    {"id": "shadow", "bg": "#151624", "name": "Shadow Protocol", "kind": "video", "src": "hd/video_hd.mp4",
     "preview": "theme_previews/theme_2_shadow_protocol.png", "pak": "shadow"},
    {"id": "six_eyes", "bg": "#3A3231", "name": "Six Eyes Limitless", "kind": "video", "src": "hd/video_2_hd.mp4",
     "preview": "theme_previews/theme_3_six_eyes.png", "pak": "six_eyes"},
    {"id": "venom", "bg": "#17161D", "name": "Venom Eclipse", "kind": "video", "src": "hd/video_3_hd.mp4",
     "preview": "theme_previews/theme_4_venom_eclipse.png", "pak": "venom"},
    {"id": "crimson", "bg": "#2D1D1F", "name": "Crimson Ronin", "kind": "video", "src": "hd/video_4_hd.mp4",
     "preview": "theme_previews/theme_5_crimson_ronin.png", "pak": "crimson"},
    {"id": "violet", "bg": "#261F30", "name": "Violet Eclipse Blade", "kind": "video", "src": "hd/video_5_hd.mp4",
     "preview": "theme_previews/theme_6_violet_blade.png", "pak": "violet"},
    {"id": "golden", "bg": "#282521", "name": "Golden Dragon Archer", "kind": "video", "src": "hd/video_6_hd.mp4",
     "preview": "theme_previews/theme_7_golden_archer.png", "pak": "golden"},
    {"id": "void", "bg": "#3B3840", "name": "Void Sovereign", "kind": "video", "src": "hd/video_7_hd.mp4",
     "preview": "theme_previews/theme_8_void_sovereign.png", "pak": "void"},
    {"id": "ember", "bg": "#2D0D14", "name": "Ember Crown", "kind": "video", "src": "hd/video_8_hd.mp4",
     "preview": "theme_previews/theme_9_ember_crown.png", "pak": "ember"},
]
THEME_BY_ID = {t["id"]: t for t in THEMES}
DEFAULT_THEME = "main"
DEFAULT_THEME_DIM = 0.55
DEFAULT_GLASS_PX = 14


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



# ---- backend extracted from rendersmooth.py (no tkinter) ----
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




# --------------------------------------------------------------------------- process start-up helpers (no tkinter)
def _enable_windows_dpi_awareness():
    """Sharp rendering on high-DPI screens (per-monitor v2 when available)."""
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


def _set_windows_app_identity():
    """Give the process its own AppUserModelID so the taskbar uses Render Smooth's icon."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("AlphaN.RenderSmooth.3")
    except Exception:
        pass
