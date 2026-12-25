"""
Render Smooth  v3.0  (by Alpha N · @Alpha0NemesiSS)
Windows desktop tool that diagnoses and fixes the settings that break GameLoop
and MuMu Player rendering, runs a reversible Live Boost while you play, and
includes a PresentMon-based live FPS and frame-time telemetry panel.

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
Run as administrator for the hypervisor, power-plan, and PresentMon ETW features.
Logo & Banner: loaded automatically from assets/logo.png, assets/logo.ico,
and assets/header banner.png (plus pre-sized variants if present).
"""
from __future__ import annotations

import atexit
import csv
import ctypes
import datetime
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
import urllib.error
import urllib.request
import webbrowser
import zipfile
from collections import deque
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox, ttk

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
PRESENTMON_API = "https://api.github.com/repos/GameTechDev/PresentMon/releases/latest"

APPDATA = Path(os.environ.get("APPDATA", str(Path.home())))
DATA_DIR = APPDATA / "RenderSmooth"
BACKUP = DATA_DIR / "backup.json"
CONFIG = DATA_DIR / "config.json"
TOOLS_DIR = DATA_DIR / "tools"
OLD_BACKUP = APPDATA / "GLRenderSmoother" / "backup.json"  # legacy migration path
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"

# --------------------------------------------------------------------------- visual theme
BG_DEEP     = "#08050e"
BG_BAR      = "#0c0715"
BG_CARD     = "#110b1c"
BG_ELEVATED = "#191129"
BG_INPUT    = "#0d0816"
BG_HOVER    = "#221536"
BG_ACTIVE   = "#2d1947"
BORDER      = "#2c1e40"
BORDER_HI   = "#7c3aed"
ACCENT      = "#a855f7"
ACCENT_HI   = "#c084fc"
ACCENT_SOFT = "#e9d5ff"
ACCENT_CYAN = "#38bdf8"
ACCENT_PINK = "#e879f9"
TEXT_MAIN   = "#f5f0ff"
TEXT_DIM    = "#a99ec0"
TEXT_MUTED  = "#736688"
COL_OK      = "#34d399"
COL_INFO    = "#a78bfa"
COL_WARN    = "#fbbf24"
COL_BAD     = "#fb7185"
GRAPH_GRID  = "#1e1430"

SEV_COLORS = {
    "OK": COL_OK,
    "INFO": COL_INFO,
    "WARN": COL_WARN,
    "BAD": COL_BAD,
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
        "dir_globs": ["TxGameAssistant", "Tencent/TxGameAssistant", "GameLoop"],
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
    "vgc", "vgtray", "vanguard", "faceit", "nprotect", "npgg", "xigncode", "punkbuster",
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
        candidates.append(Path(meipass) / "assets" / name)
    src_dir = Path(__file__).resolve().parent
    candidates.append(src_dir / "assets" / name)
    candidates.append(src_dir.parent / "assets" / name)
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "assets" / name)
    candidates.append(Path.cwd() / "assets" / name)
    for p in candidates:
        if p.exists():
            return p
    return candidates[0]


# --------------------------------------------------------------------------- helpers
def run(cmd, timeout=25):
    try:
        p = subprocess.run(
            cmd,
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
        # 20 = DWMWA_USE_IMMERSIVE_DARK_MODE (Win10 20H1+ & Win11); 19 on older Win10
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
    b = load_backup()
    return set(b.keys())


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
        bases = {os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")}
        bases |= {f"{c}:\\" for c in "CDEFG"}
        bases |= {f"{c}:\\Program Files" for c in "CDEFG"}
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


# --------------------------------------------------------------------------- PresentMon discovery & download
def find_presentmon(custom_path=""):
    """Locate Intel PresentMon executable (read-only ETW capture tool)."""
    candidates = []
    if custom_path:
        candidates.append(Path(custom_path))
    if TOOLS_DIR.is_dir():
        preferred = [
            TOOLS_DIR / "PresentMon.exe",
            TOOLS_DIR / "PresentMon-x64.exe",
            TOOLS_DIR / "PresentMon64.exe",
        ]
        for p in preferred:
            if p.is_file():
                return p
        for p in sorted(TOOLS_DIR.glob("PresentMon*.exe")):
            if p.is_file():
                return p
    for name in ("PresentMon.exe", "PresentMon-x64.exe", "PresentMon64.exe", "presentmon.exe"):
        candidates.append(asset(name))
        candidates.append(Path(__file__).resolve().parent / name)
        if getattr(sys, "frozen", False):
            candidates.append(Path(sys.executable).resolve().parent / name)
    for p in candidates:
        try:
            if p and p.is_file():
                return p
        except OSError:
            pass
    which = shutil.which("PresentMon.exe") or shutil.which("PresentMon")
    if which:
        return Path(which)
    return None


def probe_presentmon_flags(exe_path):
    """Inspect PresentMon --help once to determine supported CLI flags (1.x & 2.x safe)."""
    caps = {
        "output_stdout": True,
        "no_console_stats": True,
        "no_csv": False,
        "session_name": False,
        "stop_existing_session": False,
        "process_name": True,
        "process_id": True,
        "exclude": False,
        "version_hint": "",
    }
    rc, out = run([str(exe_path), "--help"], timeout=8)
    low = out.lower()
    if "--output_stdout" in low:
        caps["output_stdout"] = True
    if "--no_console_stats" in low:
        caps["no_console_stats"] = True
    if "--no_csv" in low:
        caps["no_csv"] = True
    if "--session_name" in low:
        caps["session_name"] = True
    if "--stop_existing_session" in low:
        caps["stop_existing_session"] = True
    if "--process_name" in low:
        caps["process_name"] = True
    if "--process_id" in low:
        caps["process_id"] = True
    if "--exclude" in low:
        caps["exclude"] = True
    m = re.search(r"presentmon[^\n\r]{0,50}(\d+\.\d+(?:\.\d+)?)", out, re.I)
    if m:
        caps["version_hint"] = f"PresentMon {m.group(1)}"
    return caps


def download_presentmon_worker(q):
    """Download the official Intel PresentMon x64 binary into %APPDATA%\\RenderSmooth\\tools\\."""
    def progress(pct, msg):
        q.put(("pm_dl_progress", pct, msg))

    try:
        progress(5, "Checking official Intel PresentMon release on GitHub...")
        req = urllib.request.Request(
            PRESENTMON_API,
            headers={"User-Agent": f"RenderSmooth/{VERSION}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            info = json.loads(resp.read().decode("utf-8", errors="replace"))
        tag = info.get("tag_name", "latest")
        assets_list = info.get("assets", [])
        exe_asset = None
        zip_asset = None
        for a in assets_list:
            nm = (a.get("name") or "").lower()
            if nm.endswith(".exe") and "x64" in nm:
                exe_asset = a
                break
            if nm.endswith(".exe") and "presentmon" in nm and "arm64" not in nm and "x86" not in nm:
                exe_asset = a
            elif nm.endswith(".zip") and "presentmon" in nm and "symbol" not in nm and "x64" in nm:
                zip_asset = a
        chosen = exe_asset or zip_asset
        if not chosen or not chosen.get("browser_download_url"):
            q.put(("pm_dl_done", False, "Could not locate a Windows x64 PresentMon binary in the latest release."))
            return

        dl_url = chosen["browser_download_url"]
        total_bytes = int(chosen.get("size") or 0)
        size_mb = total_bytes / (1024 * 1024) if total_bytes else 0
        progress(15, f"Downloading {chosen['name']} ({size_mb:.2f} MB)...")

        dl_req = urllib.request.Request(dl_url, headers={"User-Agent": f"RenderSmooth/{VERSION}"})
        buf = bytearray()
        with urllib.request.urlopen(dl_req, timeout=45) as resp:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                buf.extend(chunk)
                if total_bytes > 0:
                    pct = 15 + int(75 * min(1.0, len(buf) / total_bytes))
                    progress(pct, f"Downloading {chosen['name']} ({len(buf) / (1024 * 1024):.2f} / {size_mb:.2f} MB)...")

        progress(93, "Validating and saving PresentMon.exe...")
        TOOLS_DIR.mkdir(parents=True, exist_ok=True)
        dest = TOOLS_DIR / "PresentMon.exe"
        if chosen["name"].lower().endswith(".exe"):
            if len(buf) < 50000 or bytes(buf[:2]) != b"MZ":
                q.put(("pm_dl_done", False, "Downloaded file did not look like a valid Windows executable."))
                return
            dest.write_bytes(buf)
        else:
            import io
            with zipfile.ZipFile(io.BytesIO(buf)) as zf:
                member = next((m for m in zf.namelist() if m.lower().endswith("presentmon.exe")), None)
                if not member:
                    q.put(("pm_dl_done", False, "PresentMon.exe was not found inside downloaded archive."))
                    return
                data = zf.read(member)
                if len(data) < 50000 or data[:2] != b"MZ":
                    q.put(("pm_dl_done", False, "Extracted PresentMon binary failed validation."))
                    return
                dest.write_bytes(data)
        progress(100, f"Installed official PresentMon {tag}")
        q.put(("pm_dl_done", True, str(dest)))
    except Exception as e:
        q.put(("pm_dl_done", False, f"Download failed: {e}"))


def _percentile(sorted_vals, pct):
    """Return percentile value from a pre-sorted non-empty list."""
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

    # Instantaneous FPS from last 1.0s of received frame timestamps
    now = time.perf_counter()
    inst_cnt = sum(1 for t in recent_timestamps if now - t <= 1.0)
    fps_live = float(inst_cnt) if inst_cnt >= 3 else avg_fps

    stutter_thresh = max(33.33, med_ms * 1.75) if med_ms > 0 else 33.33
    stutters = sum(
        1 for ft, drp in zip(ft_window, dropped_flags)
        if drp or ft > stutter_thresh
    )
    stutter_pct = (100.0 * stutters / n) if n else 0.0

    # Smoothness score (0-100): rewards tight 1% low vs avg and low jitter/stutter rate
    consistency = min(1.0, (low1_fps / avg_fps)) if avg_fps > 1 else 0.0
    jitter_pen = min(30.0, (jitter_ms / max(1.0, avg_ms)) * 45.0)
    stutter_pen = min(35.0, stutter_pct * 4.5)
    smooth_score = int(round(max(0.0, min(100.0, consistency * 75.0 + 25.0 - jitter_pen - stutter_pen))))

    # 10-bucket frame-time histogram (ms)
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

    # Aggregate present mode (most common recent) and GPU busy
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
        self.frames = deque(maxlen=6000)  # (recv_ts, app, pid, swap, ft_ms, dropped, pmode, gpu_busy)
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
        if caps.get("no_csv"):
            cmd.append("--no_csv")
        if caps.get("session_name"):
            cmd += ["--session_name", "RenderSmooth"]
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
                    if line.lower().startswith("application,") or line.lower().startswith("application\t"):
                        header_idx = parse_presentmon_header(line)
                        continue
                    # Ignore non-CSV diagnostic lines unless they look like errors
                    if any(w in line.lower() for w in ("error", "admin", "privilege", "access", "etw")):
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
                cmd += ["--session_name", "RenderSmooth"]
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
            return [], {}, ("Waiting for game / emulator frames...", 0, "")

        # Build per-(pid, app) summary for process list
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

        # Filter frames based on target_mode
        if tmode == "auto":
            filtered = []
            for rec in recent:
                c = classify(rec[1], extra)
                if c and c[1] == "engine" and (c[0] == "Custom" or not profiles or c[0] in profiles):
                    filtered.append(rec)
            if not filtered:
                return [], proc_list, ("No GameLoop / MuMu engine presents yet (start your game)", 0, "")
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

        # Pick dominant (pid, swapchain) to avoid mixing hidden/overlay swapchains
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
        self.log(f"Starting ETW capture: {self.opts['exe_path']} (target: {self.target_label})")
        self.q.put(("pm_status", "starting", "Starting PresentMon ETW session..."))
        try:
            cflags = 0x08000000 if IS_WIN else 0
            self.proc = subprocess.Popen(
                cmd,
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

        self.q.put(("pm_status", "running", f"Capturing via PresentMon ETW ({self.caps.get('version_hint') or 'PresentMon'})"))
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
            # Use last 600 frames (up to ~10s) for accurate 1% Low & P99
            win = dom_frames[-600:]
            ft_vals = [f[4] for f in win]
            ts_vals = [f[0] for f in dom_frames[-180:]]
            drp_vals = [f[5] for f in win]
            modes = [f[6] for f in win[-60:]]
            gpu_vals = [f[7] for f in win[-60:] if f[7] is not None]

            metrics = compute_frame_metrics(ft_vals, ts_vals, drp_vals, modes, gpu_vals)
            if metrics:
                # Append recent frame-time tail to sparkline (take up to 10 latest new frames)
                tail = ft_vals[-12:]
                med = metrics["med_ms"]
                thr = metrics["stutter_thresh"]
                for ft in tail:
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
        self.log("ETW capture stopped.")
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
                "slower, and often show black screens, hangs or 'virtualization not enabled' errors (MuMu documents "
                "this conflict too).",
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
            "It runs on the hypervisor and can hurt emulator speed. Manual: Windows Security > Device security > "
            "Core isolation. Turning it off lowers protection, so it is your call.",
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
    # Deduplicate preserving order
    seen_e = set()
    dedup_exes = []
    for e in all_exes:
        el = e.lower()
        if el not in seen_e:
            seen_e.add(el)
            dedup_exes.append(e)

    for prof, exes in emus.items():
        if not exes:
            add("INFO", prof, "not found (start it once, or use 'Add exe...' on the Fixes tab)")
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
            "Use the FPS & Frame Time tab to compare DirectX vs Vulkan frame pacing live.",
        )

    pm = find_presentmon(presentmon_path)
    if pm:
        add("OK", "PresentMon telemetry", f"Detected at {pm} (read-only ETW FPS & frame-time capture ready).")
    else:
        add("INFO", "PresentMon telemetry", "Not found yet — open 'FPS & Frame Time' to locate or download official Intel PresentMon.")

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


# --------------------------------------------------------------------------- fixes (each reversible)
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
        # Preserve unrelated semicolon tokens while forcing GpuPreference=2;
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
        if rc:  # plan hidden on modern-standby PCs: duplicate from template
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
    "gpu_pref": ("Force emulators onto the high-performance GPU", fix_gpu_pref, "gpu_pref"),
    "fso": ("Disable fullscreen optimizations for emulator exes", fix_fso, "fso"),
    "power": ("Switch to the High performance power plan", fix_power, "power"),
    "gamedvr": ("Disable Windows Game Bar background capture (reduces micro-stutters)", fix_gamedvr, "gamedvr"),
    "hyperv": ("Turn off Windows hypervisor at boot (needs admin + restart)", fix_hyperv, "hyperv"),
    "cache": ("Clear Windows GPU driver shader caches (fixes shader glitches)", fix_cache, None),
}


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
        h = k32.OpenProcess(0x0200, False, int(pid))  # PROCESS_SET_INFORMATION
        if not h:
            return False
        try:
            st = PTS(1, 1, 0)  # version 1, control EXECUTION_SPEED, state 0 = not throttled
            ok = k32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))  # 4 = ProcessPowerThrottling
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
        self.hitches = deque(maxlen=5000)  # (timestamp, overshoot_ms)
        self.cores = (psutil.cpu_count() if psutil else 1) or 1
        self.profiles = set(opts["profiles"])
        self.extra = {n.strip().lower() for n in opts.get("extra", []) if n.strip()}

    def log(self, m):
        self.q.put(("log", m))

    def _jitter(self):
        # Scheduler-latency probe: a 16 ms sleep that overshoots a lot means the system stalled.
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
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        # Prune exited processes cleanly so active counts remain accurate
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


class PillNavBar(tk.Frame):
    """Sleek custom dark pill tab bar with neon violet active bar & status dots."""

    def __init__(self, parent, items, on_select):
        super().__init__(parent, bg=BG_DEEP)
        self.on_select = on_select
        self.active_key = None
        self.tabs = {}
        for key, label in items:
            holder = tk.Frame(self, bg=BG_DEEP, cursor="hand2", padx=2)
            holder.pack(side="left", padx=(0, 6))
            pill = tk.Frame(holder, bg=BG_BAR, padx=14, pady=7, cursor="hand2",
                            highlightthickness=1, highlightbackground=BORDER)
            pill.pack(fill="x")
            dot = tk.Label(pill, text="", bg=BG_BAR, fg=COL_OK, font=("Segoe UI", 8, "bold"), cursor="hand2")
            lbl = tk.Label(pill, text=label, bg=BG_BAR, fg=TEXT_DIM,
                           font=("Segoe UI", 10, "bold"), cursor="hand2")
            dot.pack(side="left", padx=(0, 4) if key in ("fps", "live") else (0, 0))
            lbl.pack(side="left")
            bar = tk.Frame(holder, height=3, bg=BG_DEEP)
            bar.pack(fill="x", pady=(3, 0))

            rec = {"holder": holder, "pill": pill, "lbl": lbl, "dot": dot, "bar": bar, "hover": False, "badge": ""}
            self.tabs[key] = rec

            for w in (holder, pill, lbl, dot, bar):
                w.bind("<Button-1>", lambda _e, k=key: self.select(k))
                w.bind("<Enter>", lambda _e, k=key: self._hover(k, True))
                w.bind("<Leave>", lambda _e, k=key: self._hover(k, False))

    def _hover(self, key, state):
        rec = self.tabs[key]
        rec["hover"] = state
        self._render_tab(key)

    def set_badge(self, key, text="", color=COL_OK):
        if key not in self.tabs:
            return
        rec = self.tabs[key]
        rec["badge"] = text
        rec["dot"].config(text=text, fg=color)
        if text:
            rec["dot"].pack_configure(padx=(0, 5))
        self._render_tab(key)

    def select(self, key, notify=True):
        self.active_key = key
        for k in self.tabs:
            self._render_tab(k)
        if notify and self.on_select:
            self.on_select(key)

    def _render_tab(self, key):
        rec = self.tabs[key]
        active = (key == self.active_key)
        if active:
            bg = BG_ACTIVE
            bd = BORDER_HI
            fg = TEXT_MAIN
            bar_col = ACCENT
        elif rec["hover"]:
            bg = BG_HOVER
            bd = _blend_hex(BORDER, ACCENT, 0.45)
            fg = ACCENT_SOFT
            bar_col = BG_DEEP
        else:
            bg = BG_BAR
            bd = BORDER
            fg = TEXT_DIM
            bar_col = BG_DEEP
        rec["pill"].config(bg=bg, highlightbackground=bd)
        rec["lbl"].config(bg=bg, fg=fg)
        rec["dot"].config(bg=bg)
        rec["bar"].config(bg=bar_col)


# --------------------------------------------------------------------------- main application
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP} {VERSION}  ·  GameLoop & MuMu Player  ·  by {DEV}")
        self.geometry("1100x760")
        self.minsize(940, 650)
        self.configure(bg=BG_DEEP)

        self.q = queue.Queue()
        self.cfg = load_config()
        self.findings = []
        self.detected_exes = []
        self.custom_exes = list(self.cfg.get("custom_exes", []))
        self.booster = None
        self.pm_monitor = None
        self.pm_path = find_presentmon(self.cfg.get("presentmon_path", ""))
        self.pm_downloading = False
        self.pm_last_stats = None
        self.pm_csv_rows = deque(maxlen=5000)
        self.diag_filter = "all"
        self._auto_boost_tried = False
        self._closing = False
        self._banner_job = None

        # Rolling graph buffers
        self.hist_total = deque([0.0] * 90, maxlen=90)
        self.hist_eng = deque([0.0] * 90, maxlen=90)
        self.pm_ft_hist = deque(maxlen=120)   # (ms, is_stutter)
        self.pm_fps_hist = deque(maxlen=90)

        # Image references (prevent GC)
        self._window_icon = None
        self._header_logo_img = None
        self._header_left_img = None
        self._header_right_img = None
        self._banner_strip_photo = None
        self._banner_card_photo = None

        self._setup_fonts()
        self._setup_styles()
        self._set_icon()
        self._build_ui()
        self._apply_dark_titlebar()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._bind_exit_handlers()
        self.after(90, self._poll)
        self.after(150, self._refresh_target_procs)
        self.run_diagnosis()

    def _setup_fonts(self):
        avail = set(tkfont.families())
        self.f_ui = "Segoe UI" if "Segoe UI" in avail else "TkDefaultFont"
        self.f_mono = "Consolas" if "Consolas" in avail else ("DejaVu Sans Mono" if "DejaVu Sans Mono" in avail else "Courier")

    def _setup_styles(self):
        self.option_add("*TCombobox*Listbox.background", BG_ELEVATED)
        self.option_add("*TCombobox*Listbox.foreground", TEXT_MAIN)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")
        self.option_add("*TCombobox*Listbox.font", f"{{{self.f_ui}}} 10")

        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except Exception:
            pass

        st.configure(".", background=BG_DEEP, foreground=TEXT_MAIN, font=(self.f_ui, 10))
        st.configure("TFrame", background=BG_DEEP)
        st.configure("Card.TFrame", background=BG_CARD)
        st.configure("Bar.TFrame", background=BG_BAR)
        st.configure("TLabel", background=BG_DEEP, foreground=TEXT_MAIN)
        st.configure("Card.TLabel", background=BG_CARD, foreground=TEXT_MAIN)
        st.configure("Dim.TLabel", background=BG_CARD, foreground=TEXT_DIM)
        st.configure("Muted.TLabel", background=BG_CARD, foreground=TEXT_MUTED)
        st.configure("Bar.TLabel", background=BG_BAR, foreground=TEXT_DIM)

        st.configure(
            "TButton",
            background=BG_ELEVATED,
            foreground=TEXT_MAIN,
            bordercolor=BORDER,
            lightcolor=BG_ELEVATED,
            darkcolor=BG_ELEVATED,
            focuscolor=ACCENT,
            padding=(12, 6),
            font=(self.f_ui, 9, "bold"),
            relief="flat",
        )
        st.map(
            "TButton",
            background=[("active", BG_HOVER), ("pressed", BG_ACTIVE), ("disabled", BG_BAR)],
            foreground=[("disabled", TEXT_MUTED)],
            bordercolor=[("active", ACCENT)],
        )

        st.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#ffffff",
            bordercolor=ACCENT,
            lightcolor=ACCENT,
            darkcolor=ACCENT,
            padding=(14, 7),
            font=(self.f_ui, 9, "bold"),
            relief="flat",
        )
        st.map(
            "Accent.TButton",
            background=[("active", ACCENT_HI), ("pressed", BORDER_HI), ("disabled", BG_ELEVATED)],
            foreground=[("disabled", TEXT_MUTED)],
        )

        st.configure(
            "Cyan.TButton",
            background="#13283d",
            foreground=ACCENT_CYAN,
            bordercolor="#1f4e78",
            lightcolor="#13283d",
            darkcolor="#13283d",
            padding=(12, 6),
            font=(self.f_ui, 9, "bold"),
            relief="flat",
        )
        st.map("Cyan.TButton", background=[("active", "#1b3b59")], bordercolor=[("active", ACCENT_CYAN)])

        st.configure(
            "Danger.TButton",
            background="#2b1322",
            foreground=COL_BAD,
            bordercolor="#5c223b",
            lightcolor="#2b1322",
            darkcolor="#2b1322",
            padding=(12, 6),
            font=(self.f_ui, 9, "bold"),
            relief="flat",
        )
        st.map("Danger.TButton", background=[("active", "#421a2f")], bordercolor=[("active", COL_BAD)])

        st.configure(
            "TCheckbutton",
            background=BG_CARD,
            foreground=TEXT_MAIN,
            indicatorcolor=BG_INPUT,
            indicatorforeground="#ffffff",
            upperbordercolor=BORDER_HI,
            lowerbordercolor=BORDER_HI,
            padding=(4, 3),
            font=(self.f_ui, 9),
        )
        st.map(
            "TCheckbutton",
            background=[("active", BG_CARD)],
            foreground=[("active", ACCENT_SOFT)],
            indicatorcolor=[("selected", ACCENT), ("!selected", BG_INPUT)],
        )
        st.configure(
            "Deep.TCheckbutton",
            background=BG_DEEP,
            foreground=TEXT_MAIN,
            indicatorcolor=BG_INPUT,
            indicatorforeground="#ffffff",
            upperbordercolor=BORDER_HI,
            lowerbordercolor=BORDER_HI,
            padding=(3, 2),
            font=(self.f_ui, 9),
        )
        st.map(
            "Deep.TCheckbutton",
            background=[("active", BG_DEEP)],
            foreground=[("active", ACCENT_SOFT)],
            indicatorcolor=[("selected", ACCENT), ("!selected", BG_INPUT)],
        )

        st.configure(
            "TEntry",
            fieldbackground=BG_INPUT,
            foreground=TEXT_MAIN,
            insertcolor=TEXT_MAIN,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=5,
        )
        st.map("TEntry", bordercolor=[("focus", ACCENT)], fieldbackground=[("focus", BG_INPUT)])

        st.configure(
            "TCombobox",
            fieldbackground=BG_INPUT,
            background=BG_ELEVATED,
            foreground=TEXT_MAIN,
            arrowcolor=ACCENT_SOFT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            padding=4,
        )
        st.map(
            "TCombobox",
            fieldbackground=[("readonly", BG_INPUT)],
            foreground=[("readonly", TEXT_MAIN)],
            bordercolor=[("focus", ACCENT)],
            background=[("active", BG_HOVER)],
        )

        st.configure(
            "Treeview",
            background=BG_CARD,
            fieldbackground=BG_CARD,
            foreground=TEXT_MAIN,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            rowheight=30,
            font=(self.f_ui, 9),
        )
        st.map(
            "Treeview",
            background=[("selected", BG_ACTIVE)],
            foreground=[("selected", TEXT_MAIN)],
        )
        st.configure(
            "Treeview.Heading",
            background=BG_ELEVATED,
            foreground=ACCENT_SOFT,
            bordercolor=BORDER,
            lightcolor=BG_ELEVATED,
            darkcolor=BG_ELEVATED,
            padding=(8, 6),
            font=(self.f_ui, 9, "bold"),
            relief="flat",
        )
        st.map("Treeview.Heading", background=[("active", BG_HOVER)])

        st.configure(
            "Vertical.TScrollbar",
            background="#2a1a40",
            troughcolor=BG_INPUT,
            bordercolor=BG_INPUT,
            arrowcolor=TEXT_DIM,
            relief="flat",
        )
        st.map("Vertical.TScrollbar", background=[("active", ACCENT), ("pressed", ACCENT_HI)])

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

    # ---- exit safety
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

    # ---- helper builders
    def _card(self, parent, bg=BG_CARD, border=BORDER, padx=12, pady=10):
        return tk.Frame(
            parent,
            bg=bg,
            padx=padx,
            pady=pady,
            highlightthickness=1,
            highlightbackground=border,
        )

    def _metric_tile(self, parent, title, accent=ACCENT_CYAN):
        box = tk.Frame(parent, bg=BG_CARD, padx=12, pady=9,
                       highlightthickness=1, highlightbackground=BORDER)
        lbl_t = tk.Label(box, text=title.upper(), bg=BG_CARD, fg=TEXT_MUTED,
                         font=(self.f_ui, 8, "bold"), anchor="w")
        lbl_t.pack(fill="x")
        lbl_v = tk.Label(box, text="--", bg=BG_CARD, fg=accent,
                         font=(self.f_mono, 19, "bold"), anchor="w")
        lbl_v.pack(fill="x", pady=(2, 0))
        lbl_s = tk.Label(box, text="", bg=BG_CARD, fg=TEXT_DIM,
                         font=(self.f_ui, 8), anchor="w")
        lbl_s.pack(fill="x", pady=(1, 0))
        return box, lbl_v, lbl_s

    def _styled_listbox(self, parent, **kw):
        lb = tk.Listbox(
            parent,
            bg=BG_INPUT,
            fg=TEXT_MAIN,
            selectbackground=BG_ACTIVE,
            selectforeground=TEXT_MAIN,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            relief="flat",
            activestyle="none",
            font=(self.f_mono, 9),
            **kw,
        )
        return lb

    def _build_ui(self):
        self._build_header()
        nav_wrap = tk.Frame(self, bg=BG_DEEP)
        nav_wrap.pack(fill="x", padx=14, pady=(8, 6))
        self.nav_bar = PillNavBar(
            nav_wrap,
            [
                ("diagnose", "Diagnose"),
                ("fps", "FPS & Frame Time"),
                ("fixes", "Fixes"),
                ("live", "Live Boost"),
                ("log", "Activity Log"),
            ],
            self._switch_tab,
        )
        self.nav_bar.pack(side="left")

        self.tab_container = tk.Frame(self, bg=BG_DEEP)
        self.tab_container.pack(fill="both", expand=True, padx=14, pady=(0, 6))
        self.tab_container.grid_rowconfigure(0, weight=1)
        self.tab_container.grid_columnconfigure(0, weight=1)

        self.tabs = {}
        for key in ("diagnose", "fps", "fixes", "live", "log"):
            f = tk.Frame(self.tab_container, bg=BG_DEEP)
            self.tabs[key] = f

        self._build_diag_tab()
        self._build_fps_tab()
        self._build_fixes_tab()
        self._build_live_tab()
        self._build_log_tab()
        self._build_footer()

        self._switch_tab("diagnose")

    # ---- brand header banner
    def _build_header(self):
        self.header_canvas = tk.Canvas(self, height=110, bg="#080413", highlightthickness=0, bd=0)
        self.header_canvas.pack(fill="x", side="top")
        self.header_canvas.bind("<Configure>", self._on_header_resize)

        # Overlay widgets placed inside header_canvas
        self.hdr_info = tk.Frame(self.header_canvas, bg="#080413")
        self.hdr_title_row = tk.Frame(self.hdr_info, bg="#080413")
        self.hdr_title_row.pack(anchor="w")
        tk.Label(
            self.hdr_title_row,
            text="RENDER SMOOTH",
            bg="#080413",
            fg="#ffffff",
            font=(self.f_ui, 17, "bold"),
        ).pack(side="left")
        ver_pill = tk.Label(
            self.hdr_title_row,
            text=f"  v{VERSION}  ",
            bg=ACCENT,
            fg="#ffffff",
            font=(self.f_ui, 8, "bold"),
            padx=6,
            pady=1,
        )
        ver_pill.pack(side="left", padx=(10, 0))
        tk.Label(
            self.hdr_info,
            text="GameLoop & MuMu Player Optimizer  ·  Live Boost  ·  PresentMon Frame-Time Panel",
            bg="#080413",
            fg="#c9b8e6",
            font=(self.f_ui, 9),
        ).pack(anchor="w", pady=(3, 0))

        self.hdr_right = tk.Frame(self.header_canvas, bg="#080413")
        self.admin_pill = tk.Label(
            self.hdr_right,
            text="",
            bg="#160d26",
            fg=COL_OK,
            font=(self.f_ui, 8, "bold"),
            padx=10,
            pady=4,
            highlightthickness=1,
            highlightbackground="#332152",
        )
        self.admin_pill.pack(side="left", padx=(0, 8))
        self.btn_admin = ttk.Button(
            self.hdr_right,
            text="Restart as Admin",
            style="Accent.TButton",
            command=self._admin,
        )
        self._update_admin_pill()
        self._header_items = []
        self.after(60, self._draw_header_banner)

    def _update_admin_pill(self):
        if not IS_WIN:
            self.admin_pill.config(text="NON-WINDOWS PREVIEW", fg=COL_WARN)
            self.btn_admin.pack_forget()
        elif is_admin():
            self.admin_pill.config(text="ADMINISTRATOR", fg=COL_OK)
            self.btn_admin.pack_forget()
        else:
            self.admin_pill.config(text="LIMITED MODE", fg=COL_WARN)
            if not self.btn_admin.winfo_ismapped():
                self.btn_admin.pack(side="left")

    def _on_header_resize(self, _e=None):
        if self._banner_job:
            try:
                self.after_cancel(self._banner_job)
            except Exception:
                pass
        self._banner_job = self.after(120, self._draw_header_banner)

    def _draw_header_banner(self):
        self._banner_job = None
        c = self.header_canvas
        w = c.winfo_width()
        h = 110
        if w < 200:
            return
        c.delete("all")

        # Start with seamless obsidian background
        c.create_rectangle(0, 0, w, h, fill="#080413", outline="")
        c.create_line(0, h - 2, w, h - 2, fill="#7c3aed", width=2)

        left_p = asset("header_left.png")
        right_p = asset("header_right.png")
        strip_p = asset("header_banner_strip.png")
        orig_banner = asset("header banner.png")
        drawn_left = False
        try:
            if left_p.exists() and right_p.exists() and w >= 740:
                if self._header_left_img is None:
                    self._header_left_img = tk.PhotoImage(file=str(left_p))
                if self._header_right_img is None:
                    self._header_right_img = tk.PhotoImage(file=str(right_p))
                c.create_image(0, 0, anchor="nw", image=self._header_left_img)
                c.create_image(w, 0, anchor="ne", image=self._header_right_img)
                drawn_left = True
            elif strip_p.exists():
                if self._banner_strip_photo is None:
                    self._banner_strip_photo = tk.PhotoImage(file=str(strip_p))
                c.create_image(0, 0, anchor="nw", image=self._banner_strip_photo)
                drawn_left = True
            elif orig_banner.exists():
                if self._banner_strip_photo is None:
                    src = tk.PhotoImage(file=str(orig_banner))
                    step = max(1, src.height() // h)
                    self._banner_strip_photo = src.subsample(step, step)
                c.create_image(w, 0, anchor="ne", image=self._banner_strip_photo)
            else:
                logo_p = asset("logo_64.png")
                if logo_p.exists():
                    if self._header_logo_img is None:
                        self._header_logo_img = tk.PhotoImage(file=str(logo_p))
                    c.create_image(38, h // 2, anchor="w", image=self._header_logo_img)
                    drawn_left = True
        except Exception:
            drawn_left = False

        text_x = 128 if drawn_left else 24
        lbl_bg = "#080413"
        self.hdr_info.config(bg=lbl_bg)
        self.hdr_title_row.config(bg=lbl_bg)
        for child in self.hdr_title_row.winfo_children():
            if child.cget("text") != f"  v{VERSION}  ":
                child.config(bg=lbl_bg)
        for child in self.hdr_info.winfo_children():
            if isinstance(child, tk.Label):
                child.config(bg=lbl_bg)
        self.hdr_right.config(bg=lbl_bg)
        self.admin_pill.config(bg="#140b24")

        c.create_window(text_x, h // 2, anchor="w", window=self.hdr_info)
        c.create_window(w - 18, h // 2, anchor="e", window=self.hdr_right)

    def _switch_tab(self, key):
        if key not in self.tabs:
            return
        self.nav_bar.select(key, notify=False)
        for k, frame in self.tabs.items():
            if k == key:
                frame.grid(row=0, column=0, sticky="nsew")
            else:
                frame.grid_remove()
        if key == "diagnose":
            self.after(40, self._draw_health_bar)
        elif key == "fps":
            self.after(40, self._draw_fps_charts)
        elif key == "live":
            self.after(40, self._draw_live_chart)

    # ========================================================================= TAB 1: DIAGNOSE
    def _build_diag_tab(self):
        p = self.tabs["diagnose"]
        for c in range(4):
            p.grid_columnconfigure(c, weight=1, uniform="diag_top")
        p.grid_rowconfigure(2, weight=1)

        # Row 0: 4 summary metric tiles
        self.card_health = self._card(p)
        self.card_health.grid(row=0, column=0, sticky="nsew", padx=(0, 8), pady=(0, 8))
        tk.Label(self.card_health, text="RENDER HEALTH", bg=BG_CARD, fg=TEXT_MUTED,
                 font=(self.f_ui, 8, "bold")).pack(anchor="w")
        self.health_val = tk.Label(self.card_health, text="--%", bg=BG_CARD, fg=ACCENT_SOFT,
                                   font=(self.f_mono, 20, "bold"))
        self.health_val.pack(anchor="w", pady=(2, 2))
        self.health_sub = tk.Label(self.card_health, text="Scanning system...", bg=BG_CARD, fg=TEXT_DIM,
                                   font=(self.f_ui, 8))
        self.health_sub.pack(anchor="w")
        self.health_bar = tk.Canvas(self.card_health, height=6, bg=BG_INPUT, highlightthickness=0, bd=0)
        self.health_bar.pack(fill="x", pady=(6, 0))

        self.card_emu, self.diag_emu_val, self.diag_emu_sub = self._metric_tile(p, "Emulators Detected", ACCENT_HI)
        self.card_emu.grid(row=0, column=1, sticky="nsew", padx=4, pady=(0, 8))
        self.diag_emu_val.config(text="...")
        self.diag_emu_sub.config(text="GameLoop & MuMu Player")

        self.card_boost_sum, self.diag_boost_val, self.diag_boost_sub = self._metric_tile(p, "Live Boost", COL_OK)
        self.card_boost_sum.grid(row=0, column=2, sticky="nsew", padx=4, pady=(0, 8))
        self.diag_boost_val.config(text="Standby")
        self.diag_boost_sub.config(text="Ready when you play")

        self.card_pm_sum, self.diag_pm_val, self.diag_pm_sub = self._metric_tile(p, "PresentMon FPS", ACCENT_CYAN)
        self.card_pm_sum.grid(row=0, column=3, sticky="nsew", padx=(8, 0), pady=(0, 8))
        self.diag_pm_val.config(text="Ready" if self.pm_path else "Setup")
        self.diag_pm_sub.config(text="Open FPS tab to monitor")

        # Row 1: Action bar
        bar = tk.Frame(p, bg=BG_DEEP)
        bar.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(2, 8))
        ttk.Button(bar, text="Run Diagnosis", style="Accent.TButton", command=self.run_diagnosis).pack(side="left")
        ttk.Button(bar, text="Export Report", command=self.export_report).pack(side="left", padx=8)

        # Filter pills
        flt = tk.Frame(bar, bg=BG_DEEP)
        flt.pack(side="left", padx=8)
        self._diag_flt_btns = {}
        for fk, fl in (("all", "All"), ("issues", "Issues"), ("ok", "Passed")):
            b = tk.Button(
                flt,
                text=fl,
                command=lambda k=fk: self._set_diag_filter(k),
                bg=BG_ACTIVE if fk == "all" else BG_ELEVATED,
                fg=TEXT_MAIN if fk == "all" else TEXT_DIM,
                activebackground=BG_HOVER,
                activeforeground=TEXT_MAIN,
                relief="flat",
                bd=0,
                padx=11,
                pady=4,
                cursor="hand2",
                highlightthickness=1,
                highlightbackground=BORDER_HI if fk == "all" else BORDER,
                font=(self.f_ui, 9, "bold"),
            )
            b.pack(side="left", padx=3)
            self._diag_flt_btns[fk] = b

        self.diag_status = tk.Label(bar, text="Ready", bg=BG_DEEP, fg=TEXT_DIM, font=(self.f_ui, 9))
        self.diag_status.pack(side="right")

        # Row 2: Findings Treeview + optional brand card column
        body = tk.Frame(p, bg=BG_DEEP)
        body.grid(row=2, column=0, columnspan=4, sticky="nsew")
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1)

        tbox = self._card(body, padx=1, pady=1)
        tbox.grid(row=0, column=0, sticky="nsew")
        tbox.grid_rowconfigure(0, weight=1)
        tbox.grid_columnconfigure(0, weight=1)

        cols = ("sev", "title", "detail")
        self.tree = ttk.Treeview(tbox, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("sev", text="Status")
        self.tree.heading("title", text="Check")
        self.tree.heading("detail", text="Details & Recommended Action")
        self.tree.column("sev", width=88, minwidth=74, anchor="center", stretch=False)
        self.tree.column("title", width=225, minwidth=150, anchor="w", stretch=False)
        self.tree.column("detail", width=620, minwidth=240, anchor="w", stretch=True)
        for s, col in SEV_COLORS.items():
            self.tree.tag_configure(s, foreground=col)
        sb = ttk.Scrollbar(tbox, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sb.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self._on_diag_select)
        self.tree.bind("<Double-1>", lambda _e: self._fix_selected())

        # Row 3: Detail preview strip + quick banner strip
        det = self._card(p, padx=12, pady=8)
        det.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        self.diag_detail = tk.Label(
            det,
            text="Click a row to read full details. Double-click any finding marked [fix: ...] to apply it (backed up & reversible).",
            bg=BG_CARD,
            fg=TEXT_DIM,
            font=(self.f_ui, 9),
            anchor="w",
            justify="left",
            wraplength=980,
        )
        self.diag_detail.pack(fill="x")

    def _set_diag_filter(self, key):
        self.diag_filter = key
        for fk, btn in self._diag_flt_btns.items():
            active = (fk == key)
            btn.config(
                bg=BG_ACTIVE if active else BG_ELEVATED,
                fg=TEXT_MAIN if active else TEXT_DIM,
                highlightbackground=BORDER_HI if active else BORDER,
            )
        self._populate_diag_tree()

    def _populate_diag_tree(self):
        self.tree.delete(*self.tree.get_children())
        for i, f in enumerate(self.findings):
            sev = f["sev"]
            if self.diag_filter == "issues" and sev not in ("WARN", "BAD"):
                continue
            if self.diag_filter == "ok" and sev != "OK":
                continue
            d = f["detail"] + (f"   [fix: {FIXES[f['fix']][0]}]" if f.get("fix") and f["fix"] in FIXES else "")
            short_d = d if len(d) <= 135 else d[:132] + "..."
            self.tree.insert("", "end", iid=str(i), values=(sev, f["title"], short_d), tags=(sev,))

    def _on_diag_select(self, _e=None):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.findings):
            f = self.findings[idx]
            extra_txt = f"  →  Double-click to apply fix: {FIXES[f['fix']][0]}" if f.get("fix") in FIXES else ""
            self.diag_detail.config(text=f"{f['title']}: {f['detail']}{extra_txt}")

    def _draw_health_bar(self):
        c = self.health_bar
        w = c.winfo_width()
        h = 6
        if w < 20:
            return
        c.delete("all")
        score = getattr(self, "_health_score", 0)
        col = COL_OK if score >= 80 else (COL_WARN if score >= 55 else COL_BAD)
        c.create_rectangle(0, 0, w, h, fill=BG_INPUT, outline="")
        fw = int(w * (score / 100.0))
        if fw > 2:
            c.create_rectangle(0, 0, fw, h, fill=col, outline="")

    # ========================================================================= TAB 2: FPS & FRAME TIME (PresentMon)
    def _build_fps_tab(self):
        p = self.tabs["fps"]
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(2, weight=1)

        # Row 0: PresentMon Control Card
        ctrl = self._card(p, padx=12, pady=10)
        ctrl.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ctrl.grid_columnconfigure(4, weight=1)

        self.pm_pill = tk.Label(
            ctrl,
            text="PRESENTMON READY" if self.pm_path else "PRESENTMON NOT FOUND",
            bg="#12243a" if self.pm_path else "#2b2112",
            fg=ACCENT_CYAN if self.pm_path else COL_WARN,
            font=(self.f_ui, 8, "bold"),
            padx=10,
            pady=5,
            highlightthickness=1,
            highlightbackground="#23466b" if self.pm_path else "#5c4519",
        )
        self.pm_pill.grid(row=0, column=0, padx=(0, 10), sticky="w")

        tk.Label(ctrl, text="Target:", bg=BG_CARD, fg=TEXT_DIM, font=(self.f_ui, 9, "bold")).grid(
            row=0, column=1, padx=(0, 6)
        )
        self.pm_target_var = tk.StringVar(value="Auto (detected emulator engines)")
        self.pm_target_cb = ttk.Combobox(
            ctrl,
            textvariable=self.pm_target_var,
            state="readonly",
            width=36,
            values=("Auto (detected emulator engines)", "All visible presents"),
        )
        self.pm_target_cb.grid(row=0, column=2, padx=(0, 6), sticky="w")
        ttk.Button(ctrl, text="Refresh", command=self._refresh_target_procs).grid(row=0, column=3, padx=(0, 10))

        self.btn_pm_toggle = ttk.Button(
            ctrl, text="Start FPS Monitor", style="Accent.TButton", command=self.toggle_pm
        )
        self.btn_pm_toggle.grid(row=0, column=4, sticky="w")
        self.btn_pm_export = ttk.Button(ctrl, text="Export CSV", command=self.export_pm_csv)
        self.btn_pm_export.grid(row=0, column=5, sticky="e")

        self.pm_status_line = tk.Label(
            ctrl,
            text=self._pm_path_text(),
            bg=BG_CARD,
            fg=TEXT_DIM,
            font=(self.f_ui, 8),
            anchor="w",
        )
        self.pm_status_line.grid(row=1, column=0, columnspan=6, sticky="ew", pady=(6, 0))
        self.pm_presenters_lbl = tk.Label(
            ctrl,
            text="Detected presenters: none yet",
            bg=BG_CARD,
            fg=TEXT_MUTED,
            font=(self.f_mono, 8),
            anchor="w",
        )
        self.pm_presenters_lbl.grid(row=2, column=0, columnspan=6, sticky="ew", pady=(2, 0))

        # Row 1: 6 Live Telemetry Metric Tiles (2x3 grid)
        tiles = tk.Frame(p, bg=BG_DEEP)
        tiles.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        for c in range(3):
            tiles.grid_columnconfigure(c, weight=1, uniform="pm_tiles")

        t1, self.pm_fps_val, self.pm_fps_sub = self._metric_tile(tiles, "Live FPS", ACCENT_CYAN)
        t1.grid(row=0, column=0, sticky="nsew", padx=(0, 6), pady=(0, 6))
        self.pm_fps_val.config(text="-- FPS")
        self.pm_fps_sub.config(text="Avg: -- FPS")

        t2, self.pm_low1_val, self.pm_low1_sub = self._metric_tile(tiles, "1% Low FPS", COL_WARN)
        t2.grid(row=0, column=1, sticky="nsew", padx=3, pady=(0, 6))
        self.pm_low1_val.config(text="-- FPS")
        self.pm_low1_sub.config(text="0.1% Low: -- FPS")

        t3, self.pm_avgms_val, self.pm_avgms_sub = self._metric_tile(tiles, "Avg Frame Time", ACCENT_SOFT)
        t3.grid(row=0, column=2, sticky="nsew", padx=(6, 0), pady=(0, 6))
        self.pm_avgms_val.config(text="-- ms")
        self.pm_avgms_sub.config(text="Min -- / Max -- ms")

        t4, self.pm_p99_val, self.pm_p99_sub = self._metric_tile(tiles, "P99 Frame Time", ACCENT_PINK)
        t4.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        self.pm_p99_val.config(text="-- ms")
        self.pm_p99_sub.config(text="P95: -- ms")

        t5, self.pm_jitter_val, self.pm_jitter_sub = self._metric_tile(tiles, "Frame Jitter", COL_OK)
        t5.grid(row=1, column=1, sticky="nsew", padx=3)
        self.pm_jitter_val.config(text="-- ms")
        self.pm_jitter_sub.config(text="Smoothness: --/100")

        t6, self.pm_stut_val, self.pm_stut_sub = self._metric_tile(tiles, "Stutters / Drops", COL_BAD)
        t6.grid(row=1, column=2, sticky="nsew", padx=(6, 0))
        self.pm_stut_val.config(text="0")
        self.pm_stut_sub.config(text="0.0% · 0 frames")

        # Row 2: Dual Live Graphs (Frame-Time left, FPS + Histogram right)
        graphs = tk.Frame(p, bg=BG_DEEP)
        graphs.grid(row=2, column=0, sticky="nsew", pady=(0, 8))
        graphs.grid_rowconfigure(0, weight=1)
        graphs.grid_columnconfigure(0, weight=3)
        graphs.grid_columnconfigure(1, weight=2)

        # Left: Frame-Time Live Graph
        ft_card = self._card(graphs, padx=10, pady=8)
        ft_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        ft_card.grid_rowconfigure(1, weight=1)
        ft_card.grid_columnconfigure(0, weight=1)
        ft_hdr = tk.Frame(ft_card, bg=BG_CARD)
        ft_hdr.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(ft_hdr, text="Live Frame Time (ms)", bg=BG_CARD, fg=TEXT_MAIN,
                 font=(self.f_ui, 10, "bold")).pack(side="left")
        self.pm_mode_badge = tk.Label(ft_hdr, text="Present Mode: --  |  GPU Busy: --",
                                      bg=BG_CARD, fg=ACCENT_HI, font=(self.f_ui, 8))
        self.pm_mode_badge.pack(side="right")

        self.ft_canvas = tk.Canvas(ft_card, bg=BG_INPUT, highlightthickness=1,
                                   highlightbackground=BORDER, height=190)
        self.ft_canvas.grid(row=1, column=0, sticky="nsew")
        self.ft_canvas.bind("<Configure>", lambda _e: self._draw_fps_charts())

        # Right: Live FPS curve + Frame-Time Histogram
        right_g = tk.Frame(graphs, bg=BG_DEEP)
        right_g.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        right_g.grid_rowconfigure(1, weight=3)
        right_g.grid_rowconfigure(3, weight=2)
        right_g.grid_columnconfigure(0, weight=1)

        fps_card = self._card(right_g, padx=10, pady=8)
        fps_card.grid(row=0, column=0, rowspan=2, sticky="nsew", pady=(0, 6))
        fps_card.grid_rowconfigure(1, weight=1)
        fps_card.grid_columnconfigure(0, weight=1)
        fh = tk.Frame(fps_card, bg=BG_CARD)
        fh.grid(row=0, column=0, sticky="ew", pady=(0, 4))
        tk.Label(fh, text="FPS Trend", bg=BG_CARD, fg=TEXT_MAIN, font=(self.f_ui, 10, "bold")).pack(side="left")
        self.pm_target_lbl = tk.Label(fh, text="No target active", bg=BG_CARD, fg=TEXT_DIM,
                                      font=(self.f_ui, 8))
        self.pm_target_lbl.pack(side="right")
        self.fps_canvas = tk.Canvas(fps_card, bg=BG_INPUT, highlightthickness=1,
                                    highlightbackground=BORDER, height=110)
        self.fps_canvas.grid(row=1, column=0, sticky="nsew")
        self.fps_canvas.bind("<Configure>", lambda _e: self._draw_fps_charts())

        hist_card = self._card(right_g, padx=10, pady=6)
        hist_card.grid(row=2, column=0, rowspan=2, sticky="nsew")
        hist_card.grid_rowconfigure(1, weight=1)
        hist_card.grid_columnconfigure(0, weight=1)
        tk.Label(hist_card, text="Frame-Time Distribution (ms)", bg=BG_CARD, fg=TEXT_MAIN,
                 font=(self.f_ui, 9, "bold")).grid(row=0, column=0, sticky="w", pady=(0, 2))
        self.hist_canvas = tk.Canvas(hist_card, bg=BG_INPUT, highlightthickness=1,
                                     highlightbackground=BORDER, height=82)
        self.hist_canvas.grid(row=1, column=0, sticky="nsew")
        self.hist_canvas.bind("<Configure>", lambda _e: self._draw_fps_charts())

        # Row 3: PresentMon Setup & Compliance Footer Card
        setup = self._card(p, padx=12, pady=8)
        setup.grid(row=3, column=0, sticky="ew")
        setup.grid_columnconfigure(0, weight=1)

        left_s = tk.Frame(setup, bg=BG_CARD)
        left_s.grid(row=0, column=0, sticky="ew")
        self.pm_help_lbl = tk.Label(
            left_s,
            text="Intel PresentMon uses read-only Windows ETW tracing — NO DLL injection, NO render hooks, NO memory or emulator file access.",
            bg=BG_CARD,
            fg=TEXT_DIM,
            font=(self.f_ui, 8),
            anchor="w",
            justify="left",
        )
        self.pm_help_lbl.pack(anchor="w")
        self.pm_dl_canvas = tk.Canvas(left_s, height=5, bg=BG_INPUT, highlightthickness=0, bd=0)
        self.pm_dl_canvas.pack(fill="x", pady=(4, 0))

        btns_s = tk.Frame(setup, bg=BG_CARD)
        btns_s.grid(row=0, column=1, sticky="e", padx=(12, 0))
        ttk.Button(btns_s, text="Locate PresentMon.exe...", command=self.browse_presentmon).pack(side="left", padx=3)
        self.btn_pm_dl = ttk.Button(
            btns_s, text="Download Official PresentMon", style="Cyan.TButton", command=self.download_presentmon
        )
        self.btn_pm_dl.pack(side="left", padx=3)
        ttk.Button(btns_s, text="Releases", command=lambda: webbrowser.open(PRESENTMON_URL)).pack(side="left", padx=3)

    def _pm_path_text(self):
        if self.pm_path:
            return f"PresentMon: {self.pm_path}"
        return "PresentMon not detected yet — click 'Download Official PresentMon' or browse to PresentMon.exe (run Render Smooth as Admin for ETW)."

    # ========================================================================= TAB 3: FIXES
    def _build_fixes_tab(self):
        p = self.tabs["fixes"]
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(2, weight=1)

        top = tk.Frame(p, bg=BG_DEEP)
        top.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        tk.Label(top, text="Reversible System & Emulator Fixes", bg=BG_DEEP, fg=TEXT_MAIN,
                 font=(self.f_ui, 12, "bold")).pack(side="left")
        self.backup_path_lbl = tk.Label(
            top,
            text=f"Backup: {BACKUP}",
            bg=BG_DEEP,
            fg=TEXT_MUTED,
            font=(self.f_mono, 8),
        )
        self.backup_path_lbl.pack(side="right")

        # Fixes checklist card
        fcard = self._card(p, padx=12, pady=10)
        fcard.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.fix_vars = {}
        self.fix_badges = {}
        default_on = {"gpu_pref", "fso", "power"}
        for key, (label, _fn, bkey) in FIXES.items():
            row = tk.Frame(fcard, bg=BG_CARD)
            row.pack(fill="x", pady=3)
            v = tk.BooleanVar(value=(key in default_on))
            self.fix_vars[key] = v
            ttk.Checkbutton(row, text=label, variable=v).pack(side="left")
            badge = tk.Label(row, text="DEFAULT", bg=BG_ELEVATED, fg=TEXT_MUTED,
                             font=(self.f_ui, 7, "bold"), padx=8, pady=2)
            badge.pack(side="right")
            self.fix_badges[key] = badge

        # Emulator executables list card
        ecard = self._card(p, padx=12, pady=10)
        ecard.grid(row=2, column=0, sticky="nsew")
        ecard.grid_rowconfigure(1, weight=1)
        ecard.grid_columnconfigure(0, weight=1)

        ehdr = tk.Frame(ecard, bg=BG_CARD)
        ehdr.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        tk.Label(ehdr, text="Target Emulator Executables (per-app GPU & Fullscreen Optimizations fixes):",
                 bg=BG_CARD, fg=TEXT_DIM, font=(self.f_ui, 9, "bold")).pack(side="left")
        self.exe_count_lbl = tk.Label(ehdr, text="0 executable(s)", bg=BG_CARD, fg=ACCENT_HI,
                                      font=(self.f_ui, 8, "bold"))
        self.exe_count_lbl.pack(side="right")

        lwrap = tk.Frame(ecard, bg=BG_CARD)
        lwrap.grid(row=1, column=0, sticky="nsew")
        lwrap.grid_rowconfigure(0, weight=1)
        lwrap.grid_columnconfigure(0, weight=1)
        self.exebox = self._styled_listbox(lwrap, height=8)
        esb = ttk.Scrollbar(lwrap, orient="vertical", command=self.exebox.yview)
        self.exebox.configure(yscrollcommand=esb.set)
        self.exebox.grid(row=0, column=0, sticky="nsew")
        esb.grid(row=0, column=1, sticky="ns")

        # Action bar
        act = tk.Frame(p, bg=BG_DEEP)
        act.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Button(act, text="Apply Selected", style="Accent.TButton", command=self.apply_selected).pack(side="left")
        ttk.Button(act, text="Undo Selected", style="Cyan.TButton",
                   command=lambda: self.apply_selected(undo=True)).pack(side="left", padx=6)
        ttk.Button(act, text="Add Exe...", command=self.add_exe).pack(side="left", padx=6)
        ttk.Button(act, text="Remove Selected Exe", command=self.remove_selected_exe).pack(side="left", padx=6)
        ttk.Button(act, text="Open Backup Folder", command=self._open_backup_folder).pack(side="right")

        self._refresh_fix_badges()

    def _refresh_fix_badges(self):
        present = backup_keys_present()
        for key, (_lbl, _fn, bkey) in FIXES.items():
            badge = self.fix_badges.get(key)
            if not badge:
                continue
            if bkey and bkey in present:
                badge.config(text="BACKED UP · MODIFIED", bg="#122b22", fg=COL_OK)
            elif bkey:
                badge.config(text="REVERSIBLE · READY", bg=BG_ELEVATED, fg=TEXT_DIM)
            else:
                badge.config(text="DRIVER CACHE ONLY", bg=BG_ELEVATED, fg=ACCENT_CYAN)

    # ========================================================================= TAB 4: LIVE BOOST
    def _build_live_tab(self):
        p = self.tabs["live"]
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(4, weight=1)

        # Row 0: Boost Controls Card
        ctrl = self._card(p, padx=12, pady=10)
        ctrl.grid(row=0, column=0, sticky="ew", pady=(0, 8))

        saved = set(self.cfg.get("profiles", list(PROFILES)))
        self.prof_vars = {}
        top_r = tk.Frame(ctrl, bg=BG_CARD)
        top_r.pack(fill="x")
        tk.Label(top_r, text="Emulators:", bg=BG_CARD, fg=TEXT_DIM, font=(self.f_ui, 9, "bold")).pack(
            side="left", padx=(0, 8)
        )
        for prof in PROFILES:
            v = tk.BooleanVar(value=(prof in saved))
            self.prof_vars[prof] = v
            ttk.Checkbutton(top_r, text=prof, variable=v).pack(side="left", padx=(0, 14))

        self.live_pill = tk.Label(
            top_r,
            text="STANDBY",
            bg=BG_ELEVATED,
            fg=TEXT_DIM,
            font=(self.f_ui, 8, "bold"),
            padx=10,
            pady=3,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.live_pill.pack(side="right")

        self.opt_boost = tk.BooleanVar(value=self.cfg.get("boost", True))
        self.opt_lower = tk.BooleanVar(value=self.cfg.get("lower", False))
        self.opt_auto = tk.BooleanVar(value=self.cfg.get("auto_boost", False))

        ttk.Checkbutton(
            ctrl,
            variable=self.opt_boost,
            text="Engine boost: High priority + opt out of Windows power / EcoQoS throttling (never touches anti-cheat)",
        ).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(
            ctrl,
            variable=self.opt_lower,
            text="Lower competing background apps (>8% CPU) to Below Normal — restored on stop, never closes anything",
        ).pack(anchor="w")
        ttk.Checkbutton(
            ctrl,
            variable=self.opt_auto,
            text="Auto-start Live Boost automatically when a selected emulator engine is running",
        ).pack(anchor="w")

        bot_r = tk.Frame(ctrl, bg=BG_CARD)
        bot_r.pack(fill="x", pady=(8, 0))
        tk.Label(bot_r, text="Extra process names:", bg=BG_CARD, fg=TEXT_DIM, font=(self.f_ui, 9)).pack(side="left")
        self.extra_var = tk.StringVar(value=self.cfg.get("extra", ""))
        ttk.Entry(bot_r, textvariable=self.extra_var, width=32).pack(side="left", padx=6)
        ttk.Button(bot_r, text="Scan Emulator Processes", command=self.scan_procs).pack(side="left", padx=(0, 12))
        self.btn_live = ttk.Button(bot_r, text="Start Live Boost", style="Accent.TButton", command=self.toggle_live)
        self.btn_live.pack(side="right")

        # Row 1: 5 Live Boost Metric Tiles
        mt = tk.Frame(p, bg=BG_DEEP)
        mt.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        for c in range(5):
            mt.grid_columnconfigure(c, weight=1, uniform="live_m")

        m1, self.lv_syscpu_v, self.lv_syscpu_s = self._metric_tile(mt, "System CPU", TEXT_MAIN)
        m1.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.lv_syscpu_v.config(text="0.0%")
        self.lv_syscpu_s.config(text="All cores")

        m2, self.lv_ram_v, self.lv_ram_s = self._metric_tile(mt, "System RAM", ACCENT_CYAN)
        m2.grid(row=0, column=1, sticky="nsew", padx=3)
        self.lv_ram_v.config(text="0.0%")
        self.lv_ram_s.config(text="-- / -- GB")

        m3, self.lv_eng_v, self.lv_eng_s = self._metric_tile(mt, "Engine Load", COL_OK)
        m3.grid(row=0, column=2, sticky="nsew", padx=3)
        self.lv_eng_v.config(text="0.0%")
        self.lv_eng_s.config(text="0 MB · none")

        m4, self.lv_stall_v, self.lv_stall_s = self._metric_tile(mt, "Stalls (60s)", COL_WARN)
        m4.grid(row=0, column=3, sticky="nsew", padx=3)
        self.lv_stall_v.config(text="0")
        self.lv_stall_s.config(text="worst 0 ms")

        m5, self.lv_cnt_v, self.lv_cnt_s = self._metric_tile(mt, "Active Tweaks", ACCENT_HI)
        m5.grid(row=0, column=4, sticky="nsew", padx=(5, 0))
        self.lv_cnt_v.config(text="0 / 0")
        self.lv_cnt_s.config(text="boosted / lowered")

        # Row 2: Mirrored PresentMon FPS & Frame-Time Strip
        pm_strip = self._card(p, bg=BG_BAR, border="#2f1e47", padx=12, pady=7)
        pm_strip.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        tk.Label(pm_strip, text="PRESENTMON LIVE TELEMETRY:", bg=BG_BAR, fg=ACCENT_HI,
                 font=(self.f_ui, 8, "bold")).pack(side="left")
        self.lv_pm_readout = tk.Label(
            pm_strip,
            text="Monitor idle — start in 'FPS & Frame Time' to see live FPS & frame times alongside Live Boost.",
            bg=BG_BAR,
            fg=TEXT_DIM,
            font=(self.f_mono, 9),
        )
        self.lv_pm_readout.pack(side="left", padx=12)
        ttk.Button(
            pm_strip, text="Open FPS Panel",
            command=lambda: self._switch_tab("fps"),
        ).pack(side="right")

        # Row 3: CPU History Canvas Graph
        gcard = self._card(p, padx=10, pady=8)
        gcard.grid(row=3, column=0, sticky="ew", pady=(0, 8))
        gh = tk.Frame(gcard, bg=BG_CARD)
        gh.pack(fill="x", pady=(0, 4))
        tk.Label(gh, text="CPU Usage History (last 90 s)", bg=BG_CARD, fg=TEXT_MAIN,
                 font=(self.f_ui, 9, "bold")).pack(side="left")
        tk.Label(gh, text="● System CPU (white-lavender)    ● Emulator Engine CPU (neon violet)",
                 bg=BG_CARD, fg=TEXT_DIM, font=(self.f_ui, 8)).pack(side="right")
        self.canvas = tk.Canvas(gcard, height=115, bg=BG_INPUT, highlightthickness=1,
                                highlightbackground=BORDER)
        self.canvas.pack(fill="x")
        self.canvas.bind("<Configure>", lambda _e: self._draw_live_chart())

        # Row 4: Active Emulator Engine Processes Table
        ecard = self._card(p, padx=10, pady=8)
        ecard.grid(row=4, column=0, sticky="nsew")
        ecard.grid_rowconfigure(1, weight=1)
        ecard.grid_columnconfigure(0, weight=1)
        tk.Label(
            ecard,
            text="Detected Emulator Engine Processes (Anti-cheat & protected processes are always excluded)",
            bg=BG_CARD,
            fg=TEXT_DIM,
            font=(self.f_ui, 8, "bold"),
        ).grid(row=0, column=0, sticky="w", pady=(0, 4))

        ecols = ("pid", "name", "profile", "prio", "ecoqos", "cpu", "ram")
        self.eng_tree = ttk.Treeview(ecard, columns=ecols, show="headings", selectmode="browse", height=5)
        for col, title, w, anc in (
            ("pid", "PID", 70, "center"),
            ("name", "Process", 190, "w"),
            ("profile", "Emulator", 110, "center"),
            ("prio", "Priority", 100, "center"),
            ("ecoqos", "EcoQoS", 115, "center"),
            ("cpu", "CPU %", 85, "e"),
            ("ram", "RAM (MB)", 95, "e"),
        ):
            self.eng_tree.heading(col, text=title)
            self.eng_tree.column(col, width=w, anchor=anc, stretch=(col in ("name", "ecoqos")))
        self.eng_tree.grid(row=1, column=0, sticky="nsew")

    # ========================================================================= TAB 5: ACTIVITY LOG
    def _build_log_tab(self):
        p = self.tabs["log"]
        p.grid_columnconfigure(0, weight=1)
        p.grid_rowconfigure(1, weight=1)

        bar = tk.Frame(p, bg=BG_DEEP)
        bar.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        ttk.Button(bar, text="Copy Log", command=self.copy_log).pack(side="left")
        ttk.Button(bar, text="Save Log...", command=self.save_log).pack(side="left", padx=6)
        ttk.Button(bar, text="Clear Log", style="Danger.TButton", command=self.clear_log).pack(side="left", padx=6)
        self.log_count_lbl = tk.Label(bar, text="0 events", bg=BG_DEEP, fg=TEXT_DIM, font=(self.f_ui, 9))
        self.log_count_lbl.pack(side="right")

        box = self._card(p, padx=2, pady=2)
        box.grid(row=1, column=0, sticky="nsew")
        box.grid_rowconfigure(0, weight=1)
        box.grid_columnconfigure(0, weight=1)

        self.logbox = tk.Text(
            box,
            bg=BG_INPUT,
            fg=TEXT_MAIN,
            insertbackground=TEXT_MAIN,
            selectbackground=BG_ACTIVE,
            relief="flat",
            wrap="word",
            font=(self.f_mono, 9),
            padx=10,
            pady=8,
            state="disabled",
        )
        self.logbox.tag_configure("ts", foreground=TEXT_MUTED)
        self.logbox.tag_configure("ok", foreground=COL_OK)
        self.logbox.tag_configure("undo", foreground=ACCENT_CYAN)
        self.logbox.tag_configure("warn", foreground=COL_WARN)
        self.logbox.tag_configure("err", foreground=COL_BAD)
        self.logbox.tag_configure("pm", foreground=ACCENT_HI)
        lsb = ttk.Scrollbar(box, orient="vertical", command=self.logbox.yview)
        self.logbox.configure(yscrollcommand=lsb.set)
        self.logbox.grid(row=0, column=0, sticky="nsew")
        lsb.grid(row=0, column=1, sticky="ns")
        self._log_lines = 0

    # ========================================================================= FOOTER SAFETY BAR
    def _build_footer(self):
        foot = tk.Frame(self, bg=BG_BAR, padx=14, pady=6, highlightthickness=1, highlightbackground=BORDER)
        foot.pack(fill="x", side="bottom")
        tk.Label(
            foot,
            text="SAFE BY DESIGN  ·  No DLL injection  ·  No render hooks  ·  No emulator memory/file edits  ·  Anti-cheat protected  ·  All fixes reversible",
            bg=BG_BAR,
            fg=TEXT_MUTED,
            font=(self.f_ui, 8),
        ).pack(side="left")
        cred = tk.Label(
            foot,
            text=f"{DEV}  ·  {HANDLE_TAG}",
            bg=BG_BAR,
            fg=ACCENT_HI,
            font=(self.f_ui, 8, "bold"),
            cursor="hand2",
        )
        cred.pack(side="right")
        cred.bind("<Button-1>", lambda _e: webbrowser.open(TELEGRAM_URL))

    # ========================================================================= ACTIONS
    def _admin(self):
        self._save_cfg()
        self._cleanup_all()
        relaunch_as_admin()
        self.destroy()

    def _open_backup_folder(self):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        open_path_in_shell(DATA_DIR)

    def _save_cfg(self):
        save_config({
            "profiles": [p for p, v in self.prof_vars.items() if v.get()],
            "boost": self.opt_boost.get(),
            "lower": self.opt_lower.get(),
            "auto_boost": self.opt_auto.get(),
            "extra": self.extra_var.get(),
            "custom_exes": list(self.custom_exes),
            "presentmon_path": str(self.pm_path) if self.pm_path else "",
        })

    def _close(self):
        self._closing = True
        self._save_cfg()
        try:
            if self.pm_monitor and self.pm_monitor.is_alive():
                self.pm_monitor.stop()
        except Exception:
            pass
        try:
            if self.booster and self.booster.is_alive():
                self.booster.stop_ev.set()
                self.booster.join(timeout=2.5)
        except Exception:
            pass
        self.destroy()

    def log(self, m):
        self._log_lines += 1
        low = str(m).lower()
        tag = "pm" if "[presentmon]" in low else (
            "err" if ("error" in low or "failed" in low) else (
                "warn" if ("warn" in low or "limited" in low) else (
                    "undo" if "undo" in low else (
                        "ok" if ("fix " in low or "boosted" in low or "started" in low or "saved" in low) else ""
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
        # Cap log memory after 2500 lines
        if self._log_lines > 2500:
            self.logbox.delete("1.0", "200.0")
            self._log_lines = 2301
        self.logbox.see("end")
        self.logbox.config(state="disabled")
        self.log_count_lbl.config(text=f"{self._log_lines} events")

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

    # ---- Diagnosis actions
    def run_diagnosis(self):
        self.diag_status.config(text="Scanning Windows & emulators...")
        self._refresh_fix_badges()
        c_exes = list(self.custom_exes)
        pm_p = str(self.pm_path) if self.pm_path else ""
        threading.Thread(
            target=lambda: self.q.put(("diag",) + diagnose(c_exes, pm_p)),
            daemon=True,
        ).start()

    def _fix_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.findings):
            fx = self.findings[idx].get("fix")
            if fx and fx in FIXES:
                self._run_fixes([fx], False)

    def apply_selected(self, undo=False):
        self._run_fixes([k for k, v in self.fix_vars.items() if v.get()], undo)

    def _all_target_exes(self):
        seen = set()
        out = []
        for e in list(self.detected_exes) + list(self.custom_exes):
            el = e.lower()
            if el not in seen:
                seen.add(el)
                out.append(e)
        return out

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
        if not keys:
            return
        exes = self._all_target_exes()
        action = "Undoing" if undo else "Applying"
        self.diag_status.config(text=f"{action} {len(keys)} fix(es)...")

        def work():
            for k in keys:
                label, fn, _ = FIXES[k]
                try:
                    res = fn(exes, undo=undo)
                except Exception as e:
                    res = f"error: {e}"
                self.q.put(("log", f"{'UNDO' if undo else 'FIX'} · {label}: {res}"))
            self.q.put(("fixes_done",))

        threading.Thread(target=work, daemon=True).start()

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
        # Custom added exes can always be removed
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
                "--- PRESENTMON FPS & FRAME TIME ---",
                f"Target: {s.get('active_target', '--')}",
                f"FPS: {s.get('fps', 0):.1f} (Avg {s.get('avg_fps', 0):.1f} | 1% Low {s.get('low1_fps', 0):.1f} | 0.1% Low {s.get('low01_fps', 0):.1f})",
                f"Frame Time: Avg {s.get('avg_ms', 0):.2f} ms | P95 {s.get('p95_ms', 0):.2f} ms | P99 {s.get('p99_ms', 0):.2f} ms | Jitter {s.get('jitter_ms', 0):.2f} ms",
                f"Stutters: {s.get('stutters', 0)} ({s.get('stutter_pct', 0):.2f}%) | Smoothness: {s.get('smooth_score', 0)}/100",
                f"Present Mode: {s.get('present_mode') or '--'}",
            ]
        lines += ["", "--- ACTIVITY LOG ---", self.logbox.get("1.0", "end")]
        Path(p).write_text("\n".join(lines), encoding="utf-8")
        self.log(f"Report saved to {p}")

    # ---- Live Boost actions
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

    def toggle_live(self, auto=False):
        if self.booster and self.booster.is_alive():
            if auto:
                return
            self.booster.stop_ev.set()
            self.btn_live.config(text="Start Live Boost")
            self.live_pill.config(text="STOPPING...", fg=COL_WARN, bg="#2b2112", highlightbackground="#5c4519")
            return
        self._save_cfg()
        profs = [p for p, v in self.prof_vars.items() if v.get()]
        self.booster = Booster(self.q, {
            "profiles": profs,
            "boost": self.opt_boost.get(),
            "lower": self.opt_lower.get(),
            "extra": self.extra_var.get().split(","),
        })
        self.booster.start()
        self.btn_live.config(text="Stop Live Boost", style="Danger.TButton")
        self.live_pill.config(text="BOOST ACTIVE", fg=COL_OK, bg="#102920", highlightbackground="#1e5e42")
        self.nav_bar.set_badge("live", "●", COL_OK)
        self.diag_boost_val.config(text="Active", fg=COL_OK)
        if auto:
            self.log("Auto-started Live Boost because an emulator engine was detected running.")

    # ---- PresentMon FPS & Frame-Time actions
    def _refresh_target_procs(self):
        extra = {n.strip().lower() for n in self.extra_var.get().split(",") if n.strip()}
        items = ["Auto (detected emulator engines)", "All visible presents"]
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
        m = re.match(r"^(.+?)\s+\(PID\s+(\d+)\)", text)
        if m:
            return f"pid:{m.group(2)}", text
        if text == "Auto (detected emulator engines)":
            return "auto", "Auto (GameLoop / MuMu engines)"
        return "name:" + text.strip(), text

    def browse_presentmon(self):
        p = filedialog.askopenfilename(
            title="Select PresentMon.exe",
            filetypes=[("PresentMon Executable", "*.exe"), ("All Files", "*.*")],
        )
        if p:
            self.pm_path = Path(os.path.normpath(p))
            self._save_cfg()
            self.pm_pill.config(text="PRESENTMON READY", bg="#12243a", fg=ACCENT_CYAN, highlightbackground="#23466b")
            self.pm_status_line.config(text=self._pm_path_text())
            self.diag_pm_val.config(text="Ready", fg=ACCENT_CYAN)
            self.log(f"[PresentMon] Configured path: {self.pm_path}")

    def download_presentmon(self):
        if self.pm_downloading:
            return
        self.pm_downloading = True
        self.btn_pm_dl.config(state="disabled", text="Downloading...")
        threading.Thread(target=download_presentmon_worker, args=(self.q,), daemon=True).start()

    def _draw_dl_bar(self, pct):
        c = self.pm_dl_canvas
        w = c.winfo_width()
        if w < 20:
            return
        c.delete("all")
        c.create_rectangle(0, 0, w, 5, fill=BG_INPUT, outline="")
        if pct > 0:
            c.create_rectangle(0, 0, int(w * min(100, pct) / 100.0), 5, fill=ACCENT, outline="")

    def toggle_pm(self):
        if self.pm_monitor and self.pm_monitor.is_alive():
            self.btn_pm_toggle.config(text="Stopping...")
            threading.Thread(target=self.pm_monitor.stop, daemon=True).start()
            return
        if not self.pm_path or not Path(self.pm_path).exists():
            # Re-check automatically before asking user
            self.pm_path = find_presentmon(self.cfg.get("presentmon_path", ""))
        if not self.pm_path or not Path(self.pm_path).exists():
            messagebox.showinfo(
                APP,
                "PresentMon.exe was not found.\n\nClick 'Download Official PresentMon' (free Intel open-source ETW tool) "
                "or click 'Locate PresentMon.exe...' to select it manually.",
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
            "profiles": [p for p, v in self.prof_vars.items() if v.get()],
            "extra": {n.strip().lower() for n in self.extra_var.get().split(",") if n.strip()},
        })
        self.pm_monitor.start()
        self.btn_pm_toggle.config(text="Stop Monitor", style="Danger.TButton")
        self.pm_pill.config(text="CAPTURING ETW", bg="#102920", fg=COL_OK, highlightbackground="#1e5e42")
        self.nav_bar.set_badge("fps", "●", ACCENT_CYAN)
        self.diag_pm_val.config(text="Live", fg=COL_OK)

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
                elif kind == "fixes_done":
                    self._refresh_fix_badges()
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
                elif kind == "pm_dl_progress":
                    self.pm_help_lbl.config(text=msg[2], fg=ACCENT_SOFT)
                    self._draw_dl_bar(msg[1])
                elif kind == "pm_dl_done":
                    self._on_pm_dl_done(msg[1], msg[2])
        except queue.Empty:
            pass

        if self.booster and not self.booster.is_alive() and self.live_pill.cget("text") == "BOOST ACTIVE":
            self._set_booster_idle()
        if self.pm_monitor and not self.pm_monitor.is_alive() and self.btn_pm_toggle.cget("text") == "Stop Monitor":
            self.btn_pm_toggle.config(text="Start FPS Monitor", style="Accent.TButton")
            self.nav_bar.set_badge("fps", "")
        self.after(90, self._poll)

    def _set_booster_idle(self):
        self.btn_live.config(text="Start Live Boost", style="Accent.TButton")
        self.live_pill.config(text="STANDBY", fg=TEXT_DIM, bg=BG_ELEVATED, highlightbackground=BORDER)
        self.nav_bar.set_badge("live", "")
        self.diag_boost_val.config(text="Standby", fg=COL_OK)
        self.diag_boost_sub.config(text="Ready when you play")

    def _on_diag_result(self, findings, emus):
        self.findings = findings
        self.detected_exes = [e for v in emus.values() for e in v]
        self._populate_diag_tree()
        self._refresh_exe_listbox()

        bad = sum(1 for f in findings if f["sev"] == "BAD")
        warn = sum(1 for f in findings if f["sev"] == "WARN")
        ok = sum(1 for f in findings if f["sev"] == "OK")
        checks = max(1, ok + warn + bad)
        score = int(round(100.0 * (ok + 0.45 * warn) / checks))
        self._health_score = max(5, min(100, score))
        col = COL_OK if score >= 80 else (COL_WARN if score >= 55 else COL_BAD)
        self.health_val.config(text=f"{self._health_score}%", fg=col)
        self._draw_health_bar()

        issues = bad + warn
        if issues:
            self.health_sub.config(text=f"{issues} item(s) need attention ({bad} critical)", fg=col)
            self.diag_status.config(text=f"{issues} issue(s) need attention", fg=COL_WARN if not bad else COL_BAD)
        else:
            self.health_sub.config(text="All checks passed", fg=COL_OK)
            self.diag_status.config(text="No problems found", fg=COL_OK)

        found_profs = [p for p, v in emus.items() if v]
        if found_profs:
            self.diag_emu_val.config(text=" + ".join(found_profs), fg=ACCENT_HI)
            mumu_info = ""
            if emus.get("MuMu Player"):
                mumu_info = "MuMu: " + ("MuMuVMM" if "MuMuVMM" in mumu_core_label(emus["MuMu Player"]) else "Nemu")
            self.diag_emu_sub.config(text=f"{len(self.detected_exes)} exe(s) found" + (f" · {mumu_info}" if mumu_info else ""))
        else:
            self.diag_emu_val.config(text="None found", fg=TEXT_DIM)
            self.diag_emu_sub.config(text="Start emulator once or add exe")

        self._update_admin_pill()
        self._refresh_fix_badges()

        # Optional Auto-start Live Boost when an emulator engine is already running
        if self.opt_auto.get() and not self._auto_boost_tried and not (self.booster and self.booster.is_alive()):
            eng_finding = next((f["detail"] for f in findings if f["title"] == "Engine processes running"), "")
            if eng_finding and not eng_finding.startswith("none"):
                self._auto_boost_tried = True
                self.after(400, lambda: self.toggle_live(auto=True))

    def _on_live_stats(self, s):
        self.hist_total.append(s["total"])
        self.hist_eng.append(s["eng_cpu"])
        self.lv_syscpu_v.config(text=f"{s['total']:.1f}%")
        self.lv_ram_v.config(text=f"{s['ram']:.1f}%")
        self.lv_ram_s.config(text=f"{s.get('ram_used_gb', 0):.1f} / {s.get('ram_total_gb', 0):.1f} GB")
        per = "  ".join(f"{k}: {v}" for k, v in s["counts"].items()) or "none running"
        self.lv_eng_v.config(text=f"{s['eng_cpu']:.1f}%", fg=COL_OK if s["counts"] else TEXT_DIM)
        self.lv_eng_s.config(text=f"{s['eng_mem'] / (1024 ** 2):,.0f} MB · {per}")
        self.lv_stall_v.config(text=str(s["hitches"]), fg=COL_WARN if s["hitches"] > 3 else COL_OK)
        self.lv_stall_s.config(text=f"worst overshoot {s['worst']:.0f} ms")
        self.lv_cnt_v.config(text=f"{s['boosted']} / {s['lowered']}")
        self.diag_boost_sub.config(text=f"{s['boosted']} boosted · {s['eng_cpu']:.1f}% engine CPU")

        # Update active engine process table
        self.eng_tree.delete(*self.eng_tree.get_children())
        for row in s.get("engines", []):
            self.eng_tree.insert(
                "",
                "end",
                values=(
                    row["pid"],
                    row["name"],
                    row["profile"],
                    row["priority"],
                    row["ecoqos"],
                    f"{row['cpu']:.1f}%",
                    f"{row['ram_mb']:,.0f}",
                ),
            )
        if self.nav_bar.active_key == "live":
            self._draw_live_chart()

    def _on_pm_status(self, state, text):
        if state == "running":
            self.pm_pill.config(text="CAPTURING ETW", bg="#102920", fg=COL_OK, highlightbackground="#1e5e42")
            self.pm_status_line.config(text=text, fg=COL_OK)
            self.pm_target_lbl.config(text="Listening for frames...")
        elif state == "stopped":
            self.btn_pm_toggle.config(text="Start FPS Monitor", style="Accent.TButton")
            self.pm_pill.config(
                text="PRESENTMON READY" if self.pm_path else "PRESENTMON NOT FOUND",
                bg="#12243a" if self.pm_path else "#2b2112",
                fg=ACCENT_CYAN if self.pm_path else COL_WARN,
                highlightbackground="#23466b" if self.pm_path else "#5c4519",
            )
            self.pm_status_line.config(text=self._pm_path_text(), fg=TEXT_DIM)
            self.nav_bar.set_badge("fps", "")
            self.pm_presenters_lbl.config(text="Detected presenters: none yet", fg=TEXT_MUTED)
            self.diag_pm_val.config(text="Ready" if self.pm_path else "Setup", fg=ACCENT_CYAN if self.pm_path else COL_WARN)
            self.diag_pm_sub.config(text="Open FPS tab to monitor")
        else:
            self.pm_status_line.config(text=text, fg=ACCENT_HI)

    def _on_pm_error(self, err_msg):
        self.btn_pm_toggle.config(text="Start FPS Monitor", style="Accent.TButton")
        self.pm_pill.config(text="MONITOR ERROR", bg="#2b1322", fg=COL_BAD, highlightbackground="#5c223b")
        self.pm_status_line.config(text=err_msg, fg=COL_BAD)
        self.nav_bar.set_badge("fps", "!", COL_BAD)
        self.diag_pm_val.config(text="Error", fg=COL_BAD)
        self.diag_pm_sub.config(text="Check FPS & Frame Time tab")
        self.log(f"[PresentMon] ERROR: {err_msg}")

    def _on_pm_dl_done(self, ok, info):
        self.pm_downloading = False
        self.btn_pm_dl.config(state="normal", text="Download Official PresentMon")
        if ok:
            self.pm_path = Path(info)
            self._save_cfg()
            self.pm_pill.config(text="PRESENTMON READY", bg="#12243a", fg=ACCENT_CYAN, highlightbackground="#23466b")
            self.pm_status_line.config(text=self._pm_path_text(), fg=COL_OK)
            self.pm_help_lbl.config(text=f"Installed official Intel PresentMon at: {self.pm_path}", fg=COL_OK)
            self._draw_dl_bar(100)
            self.diag_pm_val.config(text="Ready", fg=ACCENT_CYAN)
            self.log(f"[PresentMon] {self.pm_help_lbl.cget('text')}")
        else:
            self.pm_help_lbl.config(text=info, fg=COL_BAD)
            self._draw_dl_bar(0)
            self.log(f"[PresentMon] {info}")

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
        self.pm_presenters_lbl.config(text=self._format_presenters(info.get("proc_list", [])), fg=TEXT_DIM)
        if self.pm_last_stats is None:
            self.pm_fps_sub.config(text=f"Elapsed {info.get('elapsed_s', 0)} s · {info.get('total_seen', 0)} raw presents")

    def _on_pm_stats(self, s):
        self.pm_last_stats = s
        for ft in s.get("ft_hist", [])[-12:]:
            self.pm_ft_hist.append(ft)
        self.pm_fps_hist.append(s["fps"])
        # Append frame samples to CSV export buffer
        base_idx = len(self.pm_csv_rows) + 1
        for k, (ft, is_st) in enumerate(s.get("ft_hist", [])[-12:], start=base_idx):
            self.pm_csv_rows.append(f"{k},{ft:.3f},{int(is_st)}")

        self.pm_fps_val.config(text=f"{s['fps']:.1f} FPS", fg=ACCENT_CYAN)
        self.pm_fps_sub.config(text=f"Avg: {s['avg_fps']:.1f} FPS")

        low_col = COL_OK if s["low1_fps"] >= 55 else (COL_WARN if s["low1_fps"] >= 30 else COL_BAD)
        self.pm_low1_val.config(text=f"{s['low1_fps']:.1f} FPS", fg=low_col)
        self.pm_low1_sub.config(text=f"0.1% Low: {s['low01_fps']:.1f} FPS")

        self.pm_avgms_val.config(text=f"{s['avg_ms']:.2f} ms")
        self.pm_avgms_sub.config(text=f"Min {s['min_ms']:.1f} / Max {s['max_ms']:.1f} ms")

        self.pm_p99_val.config(text=f"{s['p99_ms']:.2f} ms")
        self.pm_p99_sub.config(text=f"P95: {s['p95_ms']:.2f} ms")

        sc_col = COL_OK if s["smooth_score"] >= 80 else (COL_WARN if s["smooth_score"] >= 60 else COL_BAD)
        self.pm_jitter_val.config(text=f"{s['jitter_ms']:.2f} ms", fg=sc_col)
        self.pm_jitter_sub.config(text=f"Smoothness: {s['smooth_score']}/100")

        st_col = COL_OK if s["stutters"] == 0 else (COL_WARN if s["stutter_pct"] < 3.0 else COL_BAD)
        self.pm_stut_val.config(text=str(s["stutters"]), fg=st_col)
        self.pm_stut_sub.config(text=f"{s['stutter_pct']:.2f}% · {s['frames']} frames")

        gpu_txt = f"{s['gpu_busy_ms']:.2f} ms" if s.get("gpu_busy_ms") is not None else "--"
        mode_txt = s.get("present_mode") or "--"
        self.pm_mode_badge.config(text=f"Present Mode: {mode_txt}  |  GPU Busy: {gpu_txt}")
        self.pm_target_lbl.config(text=f"{s.get('active_target', '--')}  ({s.get('total_seen', 0):,} frames)")
        self.pm_presenters_lbl.config(text=self._format_presenters(s.get("proc_list", [])), fg=ACCENT_HI)

        self.diag_pm_val.config(text=f"{s['fps']:.0f} FPS", fg=ACCENT_CYAN)
        self.diag_pm_sub.config(text=f"{s['avg_ms']:.1f} ms · 1% Low {s['low1_fps']:.0f}")

        self.lv_pm_readout.config(
            text=(
                f"FPS {s['fps']:.1f}  ·  1% Low {s['low1_fps']:.1f}  ·  "
                f"Frame {s['avg_ms']:.2f} ms (P99 {s['p99_ms']:.2f} ms)  ·  "
                f"Jitter {s['jitter_ms']:.2f} ms  ·  Stutters {s['stutters']}  ·  Smooth {s['smooth_score']}/100"
            ),
            fg=ACCENT_CYAN,
        )
        if self.nav_bar.active_key == "fps":
            self._draw_fps_charts()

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

        for hist, col in ((self.hist_total, "#d8cee8"), (self.hist_eng, ACCENT)):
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
        pad_l, pad_r, pad_t, pad_b = 42, 12, 10, 18
        gw = max(10, w - pad_l - pad_r)
        gh = max(10, h - pad_t - pad_b)

        data = list(self.pm_ft_hist)
        peak = max((ft for ft, _ in data), default=33.33)
        # Scale y-axis cleanly to at least 33.3 ms (or dynamic ceiling in nice steps)
        y_max = max(33.33, min(100.0, math.ceil(peak * 1.2 / 10.0) * 10.0))

        # Gridlines + FPS budget reference lines (120 / 60 / 30 FPS)
        for ms_val, lbl, col in (
            (8.33, "120 FPS · 8.3ms", "#3b2a5c"),
            (16.67, "60 FPS · 16.7ms", "#274e63"),
            (33.33, "30 FPS · 33.3ms", "#4a2d45"),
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
                text="Start PresentMon Monitor to view real-time frame times",
                fill=TEXT_MUTED,
                font=(self.f_ui, 10),
            )
            return

        n = len(data)
        coords = []
        base_y = pad_t + gh
        for i, (ft, is_stut) in enumerate(data):
            x = pad_l + i * gw / float(max(1, n - 1))
            y = pad_t + gh * (1.0 - min(y_max, ft) / y_max)
            coords.append((x, y, ft, is_stut))

        # Filled area under curve for crisp depth
        poly = [coords[0][0], base_y]
        for x, y, _, _ in coords:
            poly += [x, y]
        poly += [coords[-1][0], base_y]
        c.create_polygon(*poly, fill="#1d1033", outline="")

        # Frame-time line + stutter spike dots
        line_pts = []
        for x, y, _, _ in coords:
            line_pts += [x, y]
        c.create_line(*line_pts, fill=ACCENT_HI, width=2)
        for x, y, ft, is_stut in coords:
            if is_stut:
                c.create_oval(x - 3, y - 3, x + 3, y + 3, fill=COL_BAD, outline="#ffffff")
        last_ft = coords[-1][2]
        c.create_text(pad_l + 6, pad_t + 6, text=f"{last_ft:.2f} ms", anchor="nw",
                      fill=ACCENT_SOFT, font=(self.f_mono, 9, "bold"))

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
            c.create_line(*pts, fill=ACCENT_CYAN, width=2)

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
            col = COL_OK if i <= 4 else (ACCENT if i <= 6 else (COL_WARN if i <= 7 else COL_BAD))
            c.create_rectangle(x0, pad_t + gh - bh, x1, pad_t + gh, fill=col, outline="")
            c.create_text((x0 + x1) / 2, h - 7, text=lbl, fill=TEXT_MUTED, font=(self.f_mono, 6))

    # ---- legacy helper preserved for compatibility
    def _draw(self):
        self._draw_live_chart()


def main():
    if psutil is None:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(APP, "The 'psutil' package is missing.\nRun:  pip install psutil")
        return
    App().mainloop()


if __name__ == "__main__":
    main()
