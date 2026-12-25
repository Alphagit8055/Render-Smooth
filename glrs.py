"""
GameLoop Render Smoother  v1.0
A Windows desktop tool that diagnoses and fixes the things that actually break
GameLoop rendering (virtualization conflicts, wrong GPU, throttled engine
process, fullscreen-optimization stutter, power plan) and runs a live booster
that keeps the emulator engine scheduled smoothly while you play.

It does NOT touch GameLoop files, inject into processes or read game memory.
Everything it changes is a normal Windows setting and is backed up so it can
be undone from the Fixes tab.

Requires: Windows 10/11, Python 3.9+, psutil, customtkinter
Run as administrator for the Hyper-V fix and power-plan changes.
"""
import ctypes
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
import datetime
import webbrowser
from collections import deque
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, filedialog, Canvas
import customtkinter as ctk
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageTk

try:
    import psutil
except ImportError:  # handled in main()
    psutil = None

IS_WIN = sys.platform == "win32"
if IS_WIN:
    import winreg
    HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE

APP = "GameLoop Render Smoother"
VERSION = "1.0"
DEV = "Alpha N"
TELEGRAM = "@Alpha0NemesiSS"
TELEGRAM_URL = "https://t.me/Alpha0NemesiSS"
DATA_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / "GLRenderSmoother"
BACKUP = DATA_DIR / "backup.json"

# Process names (lowercase). Engine = renders the Android VM, UI = launcher.
ENGINE_EXES = {"aow_exe.exe", "androidemulatorex.exe", "androidemulatoren.exe", "androidemulator.exe"}
UI_EXES = {"gameloop.exe", "appmarket.exe", "gameloader.exe"}
ALL_EXES = ENGINE_EXES | UI_EXES
# Never touched by this tool (anti-cheat, security, shell, audio, itself)
PROTECTED_HINTS = ("tersafe", "tprt", "tenprotect", "anticheat", "aceservice", "ace-", "tgpa", "msmpeng", "defender")
PROTECTED = {"system", "system idle process", "registry", "explorer.exe", "dwm.exe", "csrss.exe",
             "winlogon.exe", "audiodg.exe", "svchost.exe", "lsass.exe", "services.exe", "wininit.exe",
             "winlogon.exe", "taskmgr.exe", "python.exe", "pythonw.exe", "glrendersmoother.exe", "obs64.exe", "obs32.exe"}

HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


# --------------------------------------------------------------------------- helpers
def run(cmd, timeout=25):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           creationflags=0x08000000 if IS_WIN else 0)
        out = (p.stdout or "").strip()
        if p.returncode and p.stderr:
            out += " " + p.stderr.strip()
        return p.returncode, out.strip()
    except Exception as e:  # noqa
        return 1, str(e)


def ps(script, timeout=30):
    return run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-Command", script], timeout)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    if getattr(sys, "frozen", False):
        exe, params = sys.executable, ""
    else:
        exe, params = sys.executable, f'"{os.path.abspath(__file__)}"'
    ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)


def reg_get(hive, path, name):
    try:
        with winreg.OpenKey(hive, path) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def reg_set(hive, path, name, value):
    with winreg.CreateKeyEx(hive, path, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)


def reg_del(hive, path, name):
    try:
        with winreg.OpenKey(hive, path, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def load_backup():
    try:
        return json.loads(BACKUP.read_text())
    except Exception:
        return {}


def save_backup(d):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP.write_text(json.dumps(d, indent=2))


def find_gameloop():
    """Return a sorted list of GameLoop executables (engine + UI) found on this PC."""
    roots = set()
    if psutil:
        for p in psutil.process_iter(["name", "exe"]):
            try:
                if (p.info["name"] or "").lower() in ALL_EXES and p.info["exe"]:
                    roots.add(str(Path(p.info["exe"]).parent))
            except Exception:
                pass
    if IS_WIN:
        for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), "C:\\", "D:\\", "E:\\"):
            if not base:
                continue
            for sub in ("TxGameAssistant", "Tencent\\TxGameAssistant", "GameLoop", "Program Files\\TxGameAssistant"):
                d = Path(base) / sub
                if d.is_dir():
                    roots.add(str(d))
        for hive, key in ((HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                          (HKLM, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                          (HKCU, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            sub = winreg.EnumKey(k, i)
                            name = str(reg_get(hive, key + "\\" + sub, "DisplayName") or "").lower()
                            if "gameloop" in name or "tencent gaming buddy" in name:
                                loc = reg_get(hive, key + "\\" + sub, "InstallLocation")
                                if loc and Path(loc).is_dir():
                                    roots.add(loc)
                        except OSError:
                            pass
            except OSError:
                pass
    found = set()
    for r in roots:
        base_depth = r.rstrip("\\/").count(os.sep)
        for dp, dn, fn in os.walk(r):
            if dp.count(os.sep) - base_depth >= 4:
                dn[:] = []
            for f in fn:
                if f.lower() in ALL_EXES:
                    found.add(os.path.join(dp, f))
    return sorted(found)


# --------------------------------------------------------------------------- diagnosis
def diagnose():
    F = []

    def add(sev, title, detail, fix=""):
        F.append({"sev": sev, "title": title, "detail": detail, "fix": fix})

    if not IS_WIN:
        add("BAD", "Unsupported OS", "This tool only works on Windows 10/11.")
        return F

    v = sys.getwindowsversion()
    add("INFO", "Windows", f"Build {v.build}  |  admin rights: {'yes' if is_admin() else 'no'}")

    rc, out = ps("$c=Get-CimInstance Win32_ComputerSystem;$p=Get-CimInstance Win32_Processor|Select-Object -First 1;"
                 "('{0}|{1}|{2}|{3}|{4}|{5}' -f $p.Name,$p.NumberOfCores,$p.NumberOfLogicalProcessors,"
                 "$c.HypervisorPresent,$p.VirtualizationFirmwareEnabled,[math]::Round($c.TotalPhysicalMemory/1GB,1))")
    parts = out.split("|")
    if len(parts) == 6:
        name, cores, threads, hv, virt, ram = [x.strip() for x in parts]
        add("INFO", "CPU", f"{name}  ({cores} cores / {threads} threads)")
        try:
            add("WARN" if float(ram) < 8 else "OK", "RAM",
                f"{ram} GB installed" + ("  - 8 GB or more recommended" if float(ram) < 8 else ""))
        except ValueError:
            pass
        if hv == "True":
            add("WARN", "Windows hypervisor is running",
                "Hyper-V / Virtual Machine Platform / Sandbox owns virtualization, so GameLoop runs nested "
                "and slower, and often hits black screens or the 98% hang.", "hyperv")
        elif virt != "True":
            add("BAD", "CPU virtualization looks disabled",
                "Enable Intel VT-x / AMD SVM in the BIOS. This cannot be changed from Windows.")
        else:
            add("OK", "CPU virtualization", "Enabled and not blocked by the Windows hypervisor.")
    else:
        add("WARN", "Hardware query failed", out[:200])

    # Memory integrity
    mi = reg_get(HKLM, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity", "Enabled")
    if mi == 1:
        add("WARN", "Memory Integrity (Core Isolation) is on",
            "It runs on the hypervisor and can hurt emulator speed. Manual: Windows Security > Device security > "
            "Core isolation. Turning it off lowers protection, so it is your call.")

    # GPUs
    rc, out = ps("Get-CimInstance Win32_VideoController | ForEach-Object { '{0}|{1}|{2}' -f $_.Name,$_.DriverVersion,"
                 "$(if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')}) }")
    gpus = []
    for line in out.splitlines():
        p = line.split("|")
        if len(p) == 3:
            gpus.append(p)
            n = p[0]
            sev, extra = "INFO", ""
            try:
                age = (datetime.date.today() - datetime.datetime.strptime(p[2].strip(), "%Y-%m-%d").date()).days
                if age > 365 and not any(x in n.lower() for x in ("microsoft", "basic", "virtual")):
                    sev, extra = "WARN", f"  - driver is {age // 30} months old, install a clean current one"
            except ValueError:
                pass
            add(sev, "GPU", f"{n}  driver {p[1]} ({p[2]}){extra}")
    real = [g for g in gpus if not any(x in g[0].lower() for x in ("microsoft", "remote", "virtual", "parsec", "basic", "idd"))]
    hybrid = len(real) >= 2

    # Power plan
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

    # GameLoop installation
    exes = find_gameloop()
    if not exes:
        add("WARN", "GameLoop not found", "Start GameLoop once, or use 'Add exe...' on the Fixes tab.")
    else:
        add("OK", "GameLoop", f"{len(exes)} executable(s) found")
        key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        missing = [e for e in exes if "GpuPreference=2" not in str(reg_get(HKCU, key, e) or "")]
        if missing:
            add("WARN" if hybrid else "INFO", "GPU assignment",
                ("Hybrid graphics detected and " if hybrid else "") +
                f"{len(missing)} GameLoop exe(s) not forced to the high-performance GPU.", "gpu_pref")
        else:
            add("OK", "GPU assignment", "GameLoop is set to the high-performance GPU.")
        lk = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
        nofso = [e for e in exes if "DISABLEDXMAXIMIZEDWINDOWEDMODE" not in str(reg_get(HKCU, lk, e) or "")]
        if nofso:
            add("INFO", "Fullscreen optimizations",
                "Still enabled for GameLoop; disabling can remove window-mode frame pacing hiccups.", "fso")
        else:
            add("OK", "Fullscreen optimizations", "Disabled for GameLoop.")

    if psutil:
        eng = [p for p in psutil.process_iter(["name"]) if (p.info["name"] or "").lower() in ENGINE_EXES]
        add("INFO", "Engine processes running", str(len(eng)) if eng else "none (start a game, then use Live Boost)")
    return F


# --------------------------------------------------------------------------- fixes (each reversible)
def _exe_reg_fix(bkey, key, builder, exes, undo):
    b = load_backup()
    store = b.setdefault(bkey, {})
    if not undo:
        for e in exes:
            if e not in store:
                store[e] = reg_get(HKCU, key, e)
            reg_set(HKCU, key, e, builder(store[e]))
        save_backup(b)
        return f"applied to {len(exes)} exe(s)"
    for e, old in list(store.items()):
        reg_del(HKCU, key, e) if old is None else reg_set(HKCU, key, e, old)
    b.pop(bkey, None)
    save_backup(b)
    return "restored previous values"


def fix_gpu_pref(exes, undo=False):
    return _exe_reg_fix("gpu_pref", r"Software\Microsoft\DirectX\UserGpuPreferences",
                        lambda old: "GpuPreference=2;", exes, undo)


def fix_fso(exes, undo=False):
    def build(old):
        toks = [t for t in str(old or "").split() if t != "~"]
        if "DISABLEDXMAXIMIZEDWINDOWEDMODE" not in toks:
            toks.append("DISABLEDXMAXIMIZEDWINDOWEDMODE")
        return "~ " + " ".join(toks)
    return _exe_reg_fix("fso", r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers", build, exes, undo)


def fix_power(exes=None, undo=False):
    b = load_backup()
    if not undo:
        rc, out = run(["powercfg", "/getactivescheme"])
        m = re.search(r"([0-9a-fA-F]{8}-[0-9a-fA-F-]{27})", out)
        if m and "power" not in b:
            b["power"] = m.group(1)
            save_backup(b)
        rc, out = run(["powercfg", "/setactive", HIGH_PERF_GUID])
        if rc:  # plan hidden on modern-standby PCs: create it from the template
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
    if not is_admin():
        return "needs administrator rights"
    b = load_backup()
    if not undo:
        rc, out = run(["bcdedit", "/enum", "{current}"])
        m = re.search(r"hypervisorlaunchtype\s+(\w+)", out, re.I)
        b.setdefault("hyperv", m.group(1) if m else "Auto")
        save_backup(b)
        rc, out = run(["bcdedit", "/set", "hypervisorlaunchtype", "off"])
        return "hypervisor disabled at boot - RESTART Windows (WSL2/Docker/Sandbox stop working until undone)" if rc == 0 else f"failed: {out}"
    old = b.pop("hyperv", "Auto")
    rc, out = run(["bcdedit", "/set", "hypervisorlaunchtype", old.lower()])
    save_backup(b)
    return "hypervisor restored - restart Windows" if rc == 0 else f"failed: {out}"


def fix_cache(exes=None, undo=False):
    if undo:
        return "caches rebuild automatically (nothing to undo)"
    la = os.environ.get("LOCALAPPDATA", "")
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
    return f"deleted {removed} shader cache files ({skipped} in use). First launch afterwards may be slower while it rebuilds."


FIXES = {
    "gpu_pref": ("Force GameLoop onto the high-performance GPU", fix_gpu_pref, True),
    "fso": ("Disable fullscreen optimizations for GameLoop", fix_fso, True),
    "power": ("Switch to the High performance power plan", fix_power, False),
    "hyperv": ("Turn off the Windows hypervisor at boot (needs admin + restart)", fix_hyperv, False),
    "cache": ("Clear GPU shader caches (fixes corrupted-cache glitches)", fix_cache, False),
}


# --------------------------------------------------------------------------- live booster
class PTS(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]


def disable_power_throttling(pid):
    """Opt a process out of EcoQoS / execution-speed throttling (matters on Win11 + hybrid CPUs)."""
    try:
        k32 = ctypes.windll.kernel32
        k32.OpenProcess.restype = wintypes.HANDLE
        h = k32.OpenProcess(0x0200, False, pid)  # PROCESS_SET_INFORMATION
        if not h:
            return False
        st = PTS(1, 1, 0)  # version 1, control EXECUTION_SPEED, state 0 = not throttled
        ok = k32.SetProcessInformation(h, 4, ctypes.byref(st), ctypes.sizeof(st))  # 4 = ProcessPowerThrottling
        k32.CloseHandle(h)
        return bool(ok)
    except Exception:
        return False


class Booster(threading.Thread):
    def __init__(self, q, opts):
        super().__init__(daemon=True)
        self.q, self.opts = q, opts
        self.stop_ev = threading.Event()
        self.boosted, self.lowered = {}, {}
        self.hitches = deque(maxlen=5000)  # (timestamp, overshoot_ms)
        self.cores = psutil.cpu_count() or 1
        self.extra = {n.lower() for n in opts.get("extra", [])}

    def log(self, m):
        self.q.put(("log", m))

    def _jitter(self):
        # Scheduler-latency probe: a 16 ms sleep that overshoots a lot means the system stalled.
        while not self.stop_ev.is_set():
            t = time.perf_counter()
            time.sleep(0.016)
            over = (time.perf_counter() - t) * 1000 - 16
            if over > 10:
                self.hitches.append((time.time(), over))

    def _protected(self, name):
        return name in PROTECTED or name in ALL_EXES or any(h in name for h in PROTECTED_HINTS)

    def run(self):
        threading.Thread(target=self._jitter, daemon=True).start()
        self.log("Live Boost started.")
        tick = 0
        while not self.stop_ev.is_set():
            try:
                self._cycle(tick)
            except Exception as e:  # noqa
                self.log(f"booster error: {e}")
            tick += 1
            self.stop_ev.wait(1.0)
        self._restore()
        self.log("Live Boost stopped, priorities restored.")

    def _cycle(self, tick):
        eng_cpu = eng_mem = eng_n = 0
        engines = ENGINE_EXES | self.extra
        for p in psutil.process_iter():
            try:
                name = p.name().lower()
                cpu = p.cpu_percent(None) / self.cores
                if name in engines:
                    eng_n += 1
                    eng_cpu += cpu
                    eng_mem += p.memory_info().rss
                    if self.opts["boost"] and p.pid not in self.boosted:
                        orig = p.nice()
                        if orig != psutil.HIGH_PRIORITY_CLASS:
                            p.nice(psutil.HIGH_PRIORITY_CLASS)
                        self.boosted[p.pid] = orig
                        thr = disable_power_throttling(p.pid)
                        self.log(f"boosted {name} (pid {p.pid}): High priority, power-throttling opt-out {'ok' if thr else 'n/a'}")
                elif (self.opts["lower"] and tick % 2 == 0 and cpu > 8 and not self._protected(name)
                      and p.pid != os.getpid() and p.pid not in self.lowered
                      and p.nice() == psutil.NORMAL_PRIORITY_CLASS):
                    p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                    self.lowered[p.pid] = psutil.NORMAL_PRIORITY_CLASS
                    self.log(f"lowered background {name} (pid {p.pid}, {cpu:.0f}% CPU)")
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        now = time.time()
        recent = [o for t, o in self.hitches if now - t < 60]
        self.q.put(("stats", {"total": psutil.cpu_percent(None), "ram": psutil.virtual_memory().percent,
                              "eng_cpu": eng_cpu, "eng_n": eng_n, "eng_mem": eng_mem,
                              "hitches": len(recent), "worst": max(recent) if recent else 0,
                              "boosted": len(self.boosted), "lowered": len(self.lowered)}))

    def _restore(self):
        for store in (self.boosted, self.lowered):
            for pid, orig in store.items():
                try:
                    psutil.Process(pid).nice(orig)
                except Exception:
                    pass
            store.clear()


# --------------------------------------------------------------------------- theme
ctk.set_appearance_mode("dark")
ctk.set_default_color_theme("blue")

BG_OUTER      = "#050308"
CONTAINER     = "#0d0a12"
SIDEBAR       = "#09070d"
SIDEBAR_HOVER = "#171020"
CARD          = "#0a0710"
CARD_SOFT     = "#100b17"
MINI          = "#120d19"
BORDER        = "#241d2e"
BORDER_SOFT   = "#1b1422"
TEXT_MAIN     = "#f2ecfa"
TEXT_DIM      = "#968ca6"
TEXT_FAINT    = "#6e657c"
ACCENT        = "#e9d5ff"
ACCENT_2      = "#f0b6e6"
ACCENT_DEEP   = "#a78bfa"
SUCCESS       = "#7ee2b8"
WARN          = "#f6c177"
DANGER        = "#ff8ba0"
INFO          = "#b9a8cc"
GRAPH_MAIN    = "#e6d7f7"
GRAPH_ENGINE  = "#f2b8e7"
GRAPH_GRID    = "#1c1624"
DARK_TEXT     = "#171021"

PANEL_INSET   = 14
PANEL_RADIUS  = 26
FRAME_INSET   = 24

# Bundled premium typeface: SF Pro (Apple) with open-source fallbacks.
FONT   = "Segoe UI Variable Text"
FONT_D = "Segoe UI Variable Display"
MONO   = "Cascadia Mono"
TYPE_SCALE = 1.28

_SF_FILES = ("SF-Pro-Display-Regular.otf", "SF-Pro-Display-Medium.otf",
             "SF-Pro-Display-Semibold.otf", "SF-Pro-Display-Bold.otf",
             "SF-Pro-Display-Heavy.otf", "SF-Pro-Text-Regular.otf",
             "SF-Pro-Text-Medium.otf", "SF-Pro-Text-Semibold.otf",
             "SF-Pro-Text-Bold.otf")
_PJS_FILES = ("PlusJakartaSans-Light.ttf", "PlusJakartaSans-Regular.ttf",
              "PlusJakartaSans-Medium.ttf", "PlusJakartaSans-SemiBold.ttf",
              "PlusJakartaSans-Bold.ttf", "PlusJakartaSans-ExtraBold.ttf")

# (display?, weight) -> family exposed by Tk
_SF_FAMILIES = {
    (False, "light"): "SF Pro Text",
    (False, "regular"): "SF Pro Text",
    (False, "medium"): "SF Pro Text Medium",
    (False, "semibold"): "SF Pro Text Semibold",
    (False, "bold"): "SF Pro Text Bold",
    (False, "xbold"): "SF Pro Text Bold",
    (True, "light"): "SF Pro Display",
    (True, "regular"): "SF Pro Display",
    (True, "medium"): "SF Pro Display Medium",
    (True, "semibold"): "SF Pro Display Semibold",
    (True, "bold"): "SF Pro Display Bold",
    (True, "xbold"): "SF Pro Display Heavy",
}
_PJS_FAMILIES = {}
for _w, _fam in (("light", "Plus Jakarta Sans Light"),
                 ("regular", "Plus Jakarta Sans"),
                 ("medium", "Plus Jakarta Sans Medium"),
                 ("semibold", "Plus Jakarta Sans SemiBold"),
                 ("bold", "Plus Jakarta Sans Bold"),
                 ("xbold", "Plus Jakarta Sans ExtraBold")):
    _PJS_FAMILIES[(False, _w)] = _fam
    _PJS_FAMILIES[(True, _w)] = _fam

# (display?, weight) -> file used for PIL-rendered gradient text
_SF_TEXT_FILES = {
    (False, "light"): "SF-Pro-Text-Regular.otf",
    (False, "regular"): "SF-Pro-Text-Regular.otf",
    (False, "medium"): "SF-Pro-Text-Medium.otf",
    (False, "semibold"): "SF-Pro-Text-Semibold.otf",
    (False, "bold"): "SF-Pro-Text-Bold.otf",
    (False, "xbold"): "SF-Pro-Text-Bold.otf",
    (True, "light"): "SF-Pro-Display-Regular.otf",
    (True, "regular"): "SF-Pro-Display-Regular.otf",
    (True, "medium"): "SF-Pro-Display-Medium.otf",
    (True, "semibold"): "SF-Pro-Display-Semibold.otf",
    (True, "bold"): "SF-Pro-Display-Bold.otf",
    (True, "xbold"): "SF-Pro-Display-Heavy.otf",
}
_PJS_TEXT_FILES = {
    (False, "light"): "PlusJakartaSans-Light.ttf",
    (False, "regular"): "PlusJakartaSans-Regular.ttf",
    (False, "medium"): "PlusJakartaSans-Medium.ttf",
    (False, "semibold"): "PlusJakartaSans-SemiBold.ttf",
    (False, "bold"): "PlusJakartaSans-Bold.ttf",
    (False, "xbold"): "PlusJakartaSans-ExtraBold.ttf",
}
for _k, _v in list(_PJS_TEXT_FILES.items()):
    _PJS_TEXT_FILES[(True, _k[1])] = _v

_FONT_CACHE = {}
_FAMILIES = {}
_FONT_KIND = "system"


def _font_dir():
    base = getattr(sys, "_MEIPASS", None)
    if base:
        return Path(base) / "fonts"
    return Path(__file__).resolve().parent / "fonts"


def _register_fonts():
    """Load bundled fonts privately for this process (no install needed)."""
    if not IS_WIN:
        return
    root = _font_dir()
    if not root.is_dir():
        return
    for name in _SF_FILES + _PJS_FILES:
        p = root / name
        if p.exists():
            try:
                ctypes.windll.gdi32.AddFontResourceExW(str(p), 0x10, 0)
            except Exception:
                pass


def _resolve_fonts():
    """Pick the best installed family set, otherwise fall back cleanly."""
    global _FONT_KIND, _FAMILIES, _FONT_CACHE
    _FONT_CACHE = {}
    try:
        have = set(tkfont.families())
    except Exception:
        have = set()
    if all(f in have for f in set(_SF_FAMILIES.values())):
        _FONT_KIND = "sf"
        _FAMILIES = dict(_SF_FAMILIES)
    elif all(f in have for f in set(_PJS_FAMILIES.values())):
        _FONT_KIND = "jakarta"
        _FAMILIES = dict(_PJS_FAMILIES)
    else:
        _FONT_KIND = "system"
        _FAMILIES = {}
        for _d in (False, True):
            for _w in ("light", "regular", "medium", "semibold", "bold", "xbold"):
                _FAMILIES[(_d, _w)] = FONT_D if _d else FONT


def _weight(bold, display, weight):
    if weight:
        return weight
    if bold and display:
        return "bold"
    if bold:
        return "semibold"
    if display:
        return "medium"
    return "regular"


def _sz(size):
    """Type scale bump: the UI reads noticeably larger and more premium."""
    return max(7, int(size * TYPE_SCALE + 0.5))


def _font(size, bold=False, display=False, weight=None):
    size = _sz(size)
    w = _weight(bold, display, weight)
    key = (size, bool(display), w)
    if key not in _FONT_CACHE:
        style = "bold" if _FONT_KIND == "system" and w in (
            "semibold", "bold", "xbold") else "normal"
        _FONT_CACHE[key] = ctk.CTkFont(
            family=_FAMILIES.get((bool(display), w), FONT),
            size=size, weight=style)
    return _FONT_CACHE[key]


def _cf(size, bold=False, display=False, weight=None):
    """Canvas friendly font tuple."""
    w = _weight(bold, display, weight)
    style = "bold" if _FONT_KIND == "system" and w in (
        "semibold", "bold", "xbold") else "normal"
    return (_FAMILIES.get((bool(display), w), FONT), _sz(size), style)


def _mono(size):
    return (MONO, _sz(size), "normal")


def _pil_path(display, weight):
    if _FONT_KIND == "sf":
        table = _SF_TEXT_FILES
    elif _FONT_KIND == "jakarta":
        table = _PJS_TEXT_FILES
    else:
        table = {}
    name = table.get((bool(display), weight))
    if name:
        p = _font_dir() / name
        if p.exists():
            return str(p)
    if weight in ("semibold", "bold", "xbold", "heavy"):
        return r"C:\Windows\Fonts\segoeuib.ttf"
    return r"C:\Windows\Fonts\segoeui.ttf"


_register_fonts()

SEV_META = {
    "OK":   ("PASS", SUCCESS, "#14261f"),
    "WARN": ("WARN", WARN,    "#2e2415"),
    "BAD":  ("FAIL", DANGER,  "#321922"),
    "INFO": ("INFO", INFO,    "#1d1726"),
}


def _rgb(hx):
    hx = hx.lstrip("#")
    return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))


def _mix(c1, c2, t):
    a, b = _rgb(c1), _rgb(c2)
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def _hex(rgb):
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(v))) for v in rgb)


# --------------------------------------------------------------------------- shiny type
def text_image(parts, pt, display=True, weight="semibold",
               top="#ffffff", bottom="#c7b0e6", glow="#a97fdc",
               glow_alpha=90, pad=5):
    """Render text with a top-lit gradient, glossy sheen and soft glow.

    ``parts`` is a string or a list of (text, top_color, bottom_color) so a
    single headline can mix a dim lead-in with a bright name.
    """
    if isinstance(parts, str):
        parts = [(parts, top, bottom)]
    ss = 2
    try:
        fnt = ImageFont.truetype(_pil_path(display, weight),
                                 max(8, int(pt * 4 / 3 * ss)))
    except Exception:
        fnt = ImageFont.load_default()
    widths = [fnt.getlength(t) for t, _a, _b in parts]
    text_w = int(sum(widths))
    asc, desc = fnt.getmetrics()
    W = max(4, text_w + pad * 2 * ss)
    H = max(4, asc + desc + pad * 2 * ss)
    alpha = Image.new("L", (W, H), 0)
    painted = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    x = pad * ss
    for (t, ctop, cbot), wdt in zip(parts, widths):
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).text((x, pad * ss), t, font=fnt, fill=255)
        grad = _vgrad(W, H, ctop, cbot).convert("RGBA")
        grad.putalpha(m)
        painted.alpha_composite(grad)
        alpha = ImageChops.lighter(alpha, m)
        x += wdt
    # Glossy sheen: strongest at the top of each glyph, fading down.
    sheen = ImageOps.invert(Image.linear_gradient("L").resize((W, H)))
    sheen = sheen.point(lambda v: int((v / 255) ** 1.8 * 110))
    sheen = ImageChops.multiply(sheen, alpha)
    gloss = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    gloss.putalpha(sheen)
    painted.alpha_composite(gloss)

    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if glow and glow_alpha:
        gm = alpha.filter(ImageFilter.GaussianBlur(max(1, int(pad * ss * 0.9))))
        gm = gm.point(lambda v: int(v * glow_alpha / 255))
        gl = Image.new("RGBA", (W, H), _rgb(glow) + (255,))
        gl.putalpha(gm)
        out.alpha_composite(gl)
    out.alpha_composite(painted)
    return out.resize((max(1, W // ss), max(1, H // ss)), Image.LANCZOS)


class ShinyLabel(tk.Canvas):
    """Canvas label with gradient/specular type, sized to the rendered text."""

    def __init__(self, master, parts, pt, bg, display=True, weight="semibold",
                 **kw):
        img = text_image(parts, _sz(pt), display=display, weight=weight)
        self._photo = ImageTk.PhotoImage(img)
        kw.setdefault("highlightthickness", 0)
        kw.setdefault("bd", 0)
        super().__init__(master, width=img.width, height=img.height, bg=bg, **kw)
        self.create_image(0, 0, anchor="nw", image=self._photo)


# --------------------------------------------------------------------------- image helpers
def _vgrad(w, h, top, bottom):
    w, h = max(2, int(w)), max(2, int(h))
    strip = Image.new("RGB", (1, h))
    px = strip.load()
    a, b = _rgb(top), _rgb(bottom)
    for y in range(h):
        f = y / max(1, h - 1)
        px[0, y] = tuple(int(a[i] + (b[i] - a[i]) * f) for i in range(3))
    return strip.resize((w, h))


def _rounded_mask(w, h, radius):
    m = Image.new("L", (max(1, int(w)), max(1, int(h))), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1],
                                        radius=max(0, int(radius)), fill=255)
    return m


def _glow(base, cx, cy, radius, color, strength):
    size = max(16, int(radius * 2))
    inset = max(2, int(size * 0.16))
    m = Image.new("L", (size, size), 0)
    ImageDraw.Draw(m).ellipse([inset, inset, size - 1 - inset, size - 1 - inset],
                              fill=255)
    m = m.filter(ImageFilter.GaussianBlur(max(1, int(inset * 0.9))))
    m = m.point(lambda v: int(v * strength))
    layer = Image.new("RGB", (size, size), color)
    base.paste(layer, (int(cx - size / 2), int(cy - size / 2)), m)


def make_backdrop(w, h):
    """Dark studio backdrop with a floating, antialiased glass panel."""
    w, h = max(2, int(w)), max(2, int(h))
    s = 0.5
    W, H = max(2, int(w * s)), max(2, int(h * s))
    base = Image.new("RGB", (W, H), "#050308")
    _glow(base, W * 0.16, H * 0.08, W * 0.60, (92, 56, 148), 0.46)
    _glow(base, W * 0.95, H * 0.92, W * 0.55, (122, 42, 108), 0.34)
    _glow(base, W * 0.72, H * 0.00, W * 0.40, (68, 46, 126), 0.22)
    _glow(base, W * 0.02, H * 0.90, W * 0.38, (54, 34, 92), 0.28)
    base = base.resize((w, h), Image.BICUBIC).convert("RGBA")
    noise = Image.effect_noise((w, h), 10).convert("RGB")
    base = Image.blend(base.convert("RGB"), noise, 0.018).convert("RGBA")

    # Soft drop shadow under the floating panel.
    sh = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle(
        [PANEL_INSET + 8, PANEL_INSET + 12,
         w - PANEL_INSET - 8, h - PANEL_INSET + 2],
        radius=PANEL_RADIUS + 8, fill=(0, 0, 0, 165))
    base = Image.alpha_composite(base, sh.filter(ImageFilter.GaussianBlur(20)))

    # Panel surface + 1px border rendered supersampled (no jagged corners).
    pw, ph = w - PANEL_INSET * 2, h - PANEL_INSET * 2
    ss = 3
    panel = Image.new("RGBA", (pw * ss, ph * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(panel)
    d.rounded_rectangle([0, 0, pw * ss - 1, ph * ss - 1],
                        radius=PANEL_RADIUS * ss,
                        fill=_rgb(CONTAINER) + (255,),
                        outline=_rgb("#2c2437") + (255,), width=max(1, ss))
    d.line([(PANEL_RADIUS * ss, ss), ((pw - PANEL_RADIUS) * ss, ss)],
           fill=(255, 255, 255, 22), width=ss)
    base.alpha_composite(panel.resize((pw, ph), Image.LANCZOS),
                         (PANEL_INSET, PANEL_INSET))
    return base.convert("RGB")


def make_glass(w, h, radius=20):
    """Rounded glassy lavender card face (supersampled for smooth corners)."""
    w, h = max(2, int(w)), max(2, int(h))
    ss = 2
    W, H, R = w * ss, h * ss, radius * ss
    base = _vgrad(W, H, "#43295e", "#0e0815")
    _glow(base, W * 0.88, H * -0.05, max(W, H) * 1.05, (198, 142, 242), 0.52)
    _glow(base, W * 0.02, H * 1.05, max(W, H) * 0.85, (112, 52, 150), 0.42)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.paste(base, (0, 0), _rounded_mask(W, H, R))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, W - 1, H - 1], radius=R,
                        outline="#54405f", width=ss)
    d.line([(R, ss), (W - R, ss)], fill=(255, 255, 255, 34), width=ss)
    return img.resize((w, h), Image.LANCZOS)


def make_pill(w, h, radius, top, bottom, border=None, border_alpha=255):
    w, h = max(2, int(w)), max(2, int(h))
    ss = 2
    W, H, R = w * ss, h * ss, radius * ss
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.paste(_vgrad(W, H, top, bottom), (0, 0), _rounded_mask(W, H, R))
    if border:
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=R,
                            outline=_rgb(border) + (border_alpha,), width=ss)
    return img.resize((w, h), Image.LANCZOS)


def make_avatar(px, initial="A"):
    n = max(8, int(px)) * 4
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    mask = Image.new("L", (n, n), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, n - 1, n - 1], fill=255)
    img.paste(_vgrad(n, n, "#f6d9ff", "#8560c9"), (0, 0), mask)
    d = ImageDraw.Draw(img)
    d.ellipse([1, 1, n - 3, n - 3], outline=(255, 255, 255, 72), width=max(1, n // 90))
    try:
        fnt = ImageFont.truetype(str(_font_dir() / "PlusJakartaSans-Bold.ttf"),
                                 int(n * 0.42))
    except Exception:
        try:
            fnt = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", int(n * 0.42))
        except Exception:
            fnt = ImageFont.load_default()
    t = (initial or "G")[:1].upper()
    box = d.textbbox((0, 0), t, font=fnt)
    tw, th = box[2] - box[0], box[3] - box[1]
    d.text(((n - tw) / 2 - box[0], (n - th) / 2 - box[1] - n * 0.01),
           t, font=fnt, fill=(34, 18, 46, 255))
    return img


# --------------------------------------------------------------------------- icons
_ICON_CACHE = {}
_PHOTO_CACHE = {}
_CTKIMG_CACHE = {}

_WHITE = (255, 255, 255, 255)


def make_icon(name, px, color="#ffffff"):
    """Line icon on a 24 unit grid, rendered large then tinted."""
    key = ("icon", name, color)
    if key in _ICON_CACHE:
        return _ICON_CACHE[key]
    S = 5
    n = 24
    im = Image.new("RGBA", (n * S, n * S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    W = max(2, int(1.7 * S))

    def P(*pts):
        return [(x * S, y * S) for x, y in pts]

    def L(pts, w=1.7):
        d.line(P(*pts), fill=_WHITE, width=max(1, int(w * S)), joint="curve")

    def C(cx, cy, r, w=1.7):
        d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S],
                  outline=_WHITE, width=max(1, int(w * S)))

    def F(cx, cy, r):
        d.ellipse([(cx - r) * S, (cy - r) * S, (cx + r) * S, (cy + r) * S], fill=_WHITE)

    def R(x1, y1, x2, y2, r=2, w=1.7):
        d.rounded_rectangle([x1 * S, y1 * S, x2 * S, y2 * S], radius=r * S,
                            outline=_WHITE, width=max(1, int(w * S)))

    def RF(x1, y1, x2, y2, r=2):
        d.rounded_rectangle([x1 * S, y1 * S, x2 * S, y2 * S], radius=r * S, fill=_WHITE)

    def A(x1, y1, x2, y2, start, end, w=1.7):
        d.arc([x1 * S, y1 * S, x2 * S, y2 * S], start, end,
              fill=_WHITE, width=max(1, int(w * S)))

    if name == "home":
        L([(3, 10.5), (12, 3.4), (21, 10.5)])
        L([(5.4, 8.8), (5.4, 20.2), (18.6, 20.2), (18.6, 8.8)])
        L([(9.5, 20.2), (9.5, 14.4), (14.5, 14.4), (14.5, 20.2)])
    elif name == "pulse":
        L([(2, 12), (5.5, 12), (8, 6.4), (11, 17.8), (14, 8.8), (16.5, 12), (22, 12)])
    elif name == "sliders":
        L([(3, 7), (21, 7)])
        C(8, 7, 2.3)
        L([(3, 12), (21, 12)])
        C(15, 12, 2.3)
        L([(3, 17), (21, 17)])
        C(10, 17, 2.3)
    elif name == "bolt":
        d.polygon(P((13.5, 2), (5.2, 13.4), (11, 13.4), (9.4, 22),
                    (19.6, 9.8), (13.1, 9.8)), fill=_WHITE)
    elif name == "terminal":
        R(2.4, 4.4, 21.6, 19.6, 3)
        L([(6.8, 9.2), (10.2, 12), (6.8, 14.8)])
        L([(12.3, 15), (17, 15)])
    elif name == "gear":
        C(12, 12, 3.3)
        for i in range(8):
            ang = i * 3.14159265 / 4
            import math as _m
            x1, y1 = 12 + _m.cos(ang) * 6.4, 12 + _m.sin(ang) * 6.4
            x2, y2 = 12 + _m.cos(ang) * 9.1, 12 + _m.sin(ang) * 9.1
            L([(x1, y1), (x2, y2)], 1.9)
    elif name == "info":
        C(12, 12, 8.6)
        F(12, 7.6, 1.25)
        L([(12, 11), (12, 16.6)])
    elif name == "bell":
        A(5.6, 4.2, 18.4, 17, 180, 360)
        L([(5.6, 10.6), (5.6, 16.2)])
        L([(18.4, 10.6), (18.4, 16.2)])
        L([(3.6, 16.6), (20.4, 16.6)])
        F(12, 19.4, 1.25)
    elif name == "search":
        C(10.5, 10.5, 6.1)
        L([(15, 15), (20.4, 20.4)])
    elif name == "mic":
        R(9, 2.4, 15, 12.8, 3)
        A(6.4, 7.6, 17.6, 18.4, 0, 180)
        L([(12, 17.8), (12, 20.6)])
        L([(9, 20.6), (15, 20.6)])
    elif name == "arrow_ur":
        L([(6, 18), (18, 6)])
        L([(10.4, 6), (18, 6), (18, 13.6)])
    elif name == "arrow_r":
        L([(4, 12), (20, 12)])
        L([(14, 6), (20, 12), (14, 18)])
    elif name == "sparkle":
        d.polygon(P((12, 1.8), (14.2, 9.8), (22.2, 12), (14.2, 14.2),
                    (12, 22.2), (9.8, 14.2), (1.8, 12), (9.8, 9.8)), fill=_WHITE)
    elif name == "gamepad":
        R(2, 7, 22, 18.2, 5)
        L([(7.4, 10.8), (7.4, 14.8)])
        L([(5.4, 12.8), (9.4, 12.8)])
        F(16, 11.8, 1.05)
        F(18.4, 14.2, 1.05)
    elif name == "cpu":
        R(6, 6, 18, 18, 2)
        R(9.6, 9.6, 14.4, 14.4, 1)
        for p in (9, 12, 15):
            L([(p, 2.6), (p, 6)])
            L([(p, 18), (p, 21.4)])
            L([(2.6, p), (6, p)])
            L([(18, p), (21.4, p)])
    elif name == "memory":
        R(3, 6.6, 21, 17.4, 2)
        for x in (7.6, 12, 16.4):
            L([(x, 9.6), (x, 14.4)])
    elif name == "shield":
        d.polygon(P((12, 2.4), (20, 5.4), (20, 11), (12, 21.6),
                    (4, 11), (4, 5.4)), outline=_WHITE, width=W)
        L([(8.4, 11.6), (11, 14.2), (15.6, 8.6)])
    elif name == "monitor":
        R(2, 3.8, 22, 16.2, 2)
        L([(12, 16.2), (12, 20)])
        L([(8, 20), (16, 20)])
    elif name == "windows":
        R(3, 3, 11, 11, 1.4)
        R(13, 3, 21, 11, 1.4)
        R(3, 13, 11, 21, 1.4)
        R(13, 13, 21, 21, 1.4)
    elif name == "chart":
        L([(3, 20.4), (21, 20.4)])
        L([(5.6, 16.4), (9.6, 12.2), (12.8, 15), (19, 7.2)])
    elif name == "check":
        L([(4.4, 12.4), (9.6, 17.6), (19.6, 6.4)], 2)
    elif name == "plus":
        L([(12, 5), (12, 19)])
        L([(5, 12), (19, 12)])
    elif name == "close":
        L([(6, 6), (18, 18)])
        L([(18, 6), (6, 18)])
    elif name == "chevron":
        L([(9, 5), (16, 12), (9, 19)])
    elif name == "clock":
        C(12, 12, 8.6)
        L([(12, 7.2), (12, 12.2), (15.8, 14.6)])
    elif name == "user":
        C(12, 8.4, 3.8)
        A(4.4, 12.6, 19.6, 23, 180, 360)
    elif name == "play":
        d.polygon(P((8, 5), (19, 12), (8, 19)), fill=_WHITE)
    elif name == "send":
        d.polygon(P((21, 3), (3, 10.5), (10.3, 12.9), (12.8, 21)),
                  outline=_WHITE, width=W)
        L([(10.4, 12.8), (20.4, 3.6)], 1.5)
    elif name == "stop":
        RF(6.5, 6.5, 17.5, 17.5, 2.4)
    elif name == "refresh":
        A(4, 4, 20, 20, 30, 320)
        d.polygon(P((17.4, 3.4), (21, 7.6), (16, 8.6)), fill=_WHITE)
    else:
        C(12, 12, 8)

    alpha = im.getchannel("A")
    tint = Image.new("RGBA", im.size, _rgb(color) + (255,))
    tint.putalpha(alpha)
    _ICON_CACHE[key] = tint
    return tint


def icon_photo(name, px, color):
    key = (name, int(px), color)
    if key not in _PHOTO_CACHE:
        im = make_icon(name, px, color)
        im = im.resize((max(1, int(px)), max(1, int(px))), Image.LANCZOS)
        _PHOTO_CACHE[key] = ImageTk.PhotoImage(im)
    return _PHOTO_CACHE[key]


def icon_ctk(name, px, color):
    key = ("ctk", name, int(px), color)
    if key not in _CTKIMG_CACHE:
        _CTKIMG_CACHE[key] = ctk.CTkImage(light_image=make_icon(name, px, color),
                                          dark_image=make_icon(name, px, color),
                                          size=(int(px), int(px)))
    return _CTKIMG_CACHE[key]


def make_tile(name, px=34, bg="#17111f", fg="#d6c9e5"):
    n = int(px) * 4
    tile = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    ImageDraw.Draw(tile).rounded_rectangle([0, 0, n - 1, n - 1],
                                           radius=int(n * 0.3), fill=_rgb(bg) + (255,))
    icon = make_icon(name, px, fg)
    icon = icon.resize((int(px * 2.2), int(px * 2.2)), Image.LANCZOS)
    tile.alpha_composite(icon, ((n - icon.width) // 2, (n - icon.height) // 2))
    return tile.resize((int(px * 2), int(px * 2)), Image.LANCZOS)


def make_logo(px=38):
    """Render the bundled app logo for the sidebar without substituting a placeholder."""
    try:
        icon = Image.open(_asset_dir() / "app.ico").convert("RGBA")
        n = max(8, int(px) * 4)
        icon.thumbnail((n, n), Image.Resampling.LANCZOS)
        canvas = Image.new("RGBA", (n, n), (0, 0, 0, 0))
        canvas.alpha_composite(icon, ((n - icon.width) // 2, (n - icon.height) // 2))
        return canvas
    except Exception:
        n = max(8, int(px) * 4)
        return make_icon("bolt", px, DARK_TEXT).resize((n, n), Image.LANCZOS)


def ensure_app_icon():
    """Return the bundled multi-resolution icon used by the EXE and app windows."""
    try:
        path = _asset_dir() / "app.ico"
        return path if path.is_file() else None
    except Exception:
        return None


def apply_window_chrome(win):
    """Dark caption + native rounded window corners (Win11)."""
    if not IS_WIN:
        return
    try:
        win.update_idletasks()
        user32 = ctypes.windll.user32
        dwm = ctypes.windll.dwmapi
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        hwnd = user32.GetAncestor(win.winfo_id(), 2) or win.winfo_id()
        dwm.DwmSetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD,
                                              ctypes.c_void_p, wintypes.DWORD]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long

        def set_attr(attr, value):
            v = ctypes.c_int(value)
            return dwm.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)

        set_attr(20, 1)
        set_attr(19, 1)
        build = sys.getwindowsversion().build
        if build >= 17763:
            for attr, col in ((34, BORDER), (35, CONTAINER), (36, TEXT_MAIN)):
                r, g, b = _rgb(col)
                set_attr(attr, (b << 16) | (g << 8) | r)
        if build >= 22000:
            set_attr(33, 2)
    except Exception:
        pass


def round_rect(canvas, x1, y1, x2, y2, r, fill, outline=None, width=1, tags=()):
    """Rounded rectangle made of canvas primitives (works with no PIL round-trips)."""
    tags = tuple(tags)
    if outline:
        canvas.create_rectangle(x1 + r, y1 - width, x2 - r, y2 + width,
                                fill=outline, outline="", tags=tags)
        canvas.create_rectangle(x1 - width, y1 + r, x2 + width, y2 - r,
                                fill=outline, outline="", tags=tags)
        canvas.create_oval(x1 - width, y1 - width, x1 + 2 * r + width, y1 + 2 * r + width,
                           fill=outline, outline="", tags=tags)
        canvas.create_oval(x2 - 2 * r - width, y1 - width, x2 + width, y1 + 2 * r + width,
                           fill=outline, outline="", tags=tags)
        canvas.create_oval(x1 - width, y2 - 2 * r - width, x1 + 2 * r + width, y2 + width,
                           fill=outline, outline="", tags=tags)
        canvas.create_oval(x2 - 2 * r - width, y2 - 2 * r - width, x2 + width, y2 + width,
                           fill=outline, outline="", tags=tags)
        inset = width
        x1, y1, x2, y2 = x1 + inset, y1 + inset, x2 - inset, y2 - inset
        r = max(1, r - inset)
    canvas.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="", tags=tags)
    canvas.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline="", tags=tags)
    for cx, cy in ((x1, y1), (x2 - 2 * r, y1), (x1, y2 - 2 * r), (x2 - 2 * r, y2 - 2 * r)):
        canvas.create_oval(cx, cy, cx + 2 * r, cy + 2 * r, fill=fill, outline="", tags=tags)

# --------------------------------------------------------------------------- custom nav item
class NavItem(tk.Canvas):
    def __init__(self, master, key, label, icon, command, scale=1.0):
        self._h = max(38, int(46 * scale))
        super().__init__(master, width=220, height=self._h, bg=SIDEBAR,
                         highlightthickness=0, bd=0)
        self.key, self.label, self.icon, self.command = key, label, icon, command
        self.scale = scale
        self.active = False
        self.hover = False
        self._pills = {}
        self._i_dim = icon_photo(icon, max(14, int(17 * scale)), TEXT_DIM)
        self._i_bright = icon_photo(icon, max(14, int(17 * scale)), TEXT_MAIN)
        self.bind("<Button-1>", lambda e: self.command())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Configure>", lambda e: self.redraw())
        self.redraw()

    def _enter(self, _e=None):
        self.hover = True
        self.configure(cursor="hand2")
        self.redraw()

    def _leave(self, _e=None):
        self.hover = False
        self.configure(cursor="")
        self.redraw()

    def _pill(self, w, h, state):
        key = (w, h, state)
        if key not in self._pills:
            r = max(8, int(14 * self.scale))
            if state == "active":
                img = make_pill(w, h, r, "#4b3d5e", "#33283f", "#6b5680")
            else:
                img = make_pill(w, h, r, SIDEBAR_HOVER, SIDEBAR_HOVER, "#211a2b")
            self._pills[key] = ImageTk.PhotoImage(img)
        return self._pills[key]

    def set_active(self, on):
        if self.active != on:
            self.active = on
            self.redraw()

    def redraw(self):
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 4:
            w = 220
        if h <= 4:
            h = self._h
        self.delete("all")
        if self.active or self.hover:
            self.create_image(0, 0, anchor="nw",
                              image=self._pill(w, h, "active" if self.active else "hover"))
        icon = self._i_bright if (self.active or self.hover) else self._i_dim
        self.create_image(int(18 * self.scale), h // 2, anchor="w", image=icon)
        self.create_text(int(44 * self.scale), h // 2,
                         anchor="w", text=self.label,
                         fill=TEXT_MAIN if self.active else (TEXT_MAIN if self.hover else TEXT_DIM),
                         font=_cf(10.5, self.active))


def _asset_dir():
    """Return bundled assets in the frozen app or beside source files."""
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "assets" if base else Path(__file__).resolve().parent / "assets"


BANNER_PATH = _asset_dir() / "header-banner.webp"
BANNER_W = 2172.0
BANNER_H = 724.0
_BANNER_CACHE = {}
_BANNER_SOURCE = None


def _banner_image(w, h):
    global _BANNER_SOURCE
    key = (int(round(w)), int(round(h)))
    cached = _BANNER_CACHE.get(key)
    if cached is not None:
        return cached
    if _BANNER_SOURCE is None:
        _BANNER_SOURCE = Image.open(BANNER_PATH).convert("RGBA")
    img = _BANNER_SOURCE.resize((key[0], key[1]), Image.LANCZOS)
    fh = key[1]
    fade_h = max(6, int(round(fh * 0.2)))
    if fade_h < fh:
        grad = Image.new("RGBA", (key[0], fh), (0, 0, 0, 0))
        d = ImageDraw.Draw(grad)
        for y in range(fh):
            a = int(255 * max(0.0, 1.0 - y / float(max(1, fh - fade_h))))
            d.line([(0, y), (key[0], y)], fill=(0, 0, 0, a))
        img = Image.alpha_composite(img, grad)
    out = Image.new("RGB", (key[0], key[1]), (13, 10, 18))
    out.paste(img, (0, 0))
    out = out.convert("RGB")
    _BANNER_CACHE[key] = out
    return out


# --------------------------------------------------------------------------- GUI
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        _resolve_fonts()
        self.title(f"{APP} {VERSION}  ·  by {DEV}")
        self.geometry("1310x870")
        self.minsize(1180, 800)
        self.configure(fg_color=BG_OUTER)

        try:
            self.scale = ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            self.scale = 1.0

        self.q = queue.Queue()
        self.findings, self.exes, self.booster = [], [], None
        self.hist_total = deque(maxlen=300)
        self.hist_eng = deque(maxlen=300)
        self.live = {"total": 0.0, "ram": 0.0, "eng_cpu": 0.0, "eng_n": 0,
                     "eng_mem": 0, "hitches": 0, "worst": 0, "boosted": 0, "lowered": 0}
        self._seeded = False
        self._ui_ready = False
        self._boosting = False
        self._closing = False
        self._stop = threading.Event()
        self._health_photo = None
        self._health_size = None
        self._health_job = None
        self._bg_job = None
        self._bg_photo = None
        self._bg_rendering = False
        self._bg_size = None
        self._banner_job = None
        self._banner_photo = None
        self._smooth_job = None
        self._scroll_vel = 0.0
        self._scroll_pos = 0.0
        self._chart_geom = None
        self._chart_mouse = None
        self._chart_job = None
        self._reco_job = None
        self._reco_canvas = None
        self._reco_photo = None
        self._reco_btn = None
        self._reco_hover = False
        self._range_job = None
        self.chart_range = 60
        self.check_tab = "all"
        self.auto_boost_var = ctk.BooleanVar(value=False)
        self.fix_vars = {}
        self.nav_items = {}
        self.views = {}
        self.settings = _load_settings()
        self.auto_boost_var.set(bool(self.settings.get("auto_boost", False)))

        user = os.environ.get("USERNAME", "Alpha").split("\\")[-1] or "Alpha"
        self.user = user.title() if user.isupper() else user

        self._build()
        self.update_idletasks()
        apply_window_chrome(self)
        ico = ensure_app_icon()
        if ico:
            try:
                self.iconbitmap(default=str(ico))
            except Exception:
                try:
                    self.iconbitmap(str(ico))
                except Exception:
                    pass
            try:
                icon_image = Image.open(ico).convert("RGBA")
                icon_image.thumbnail((64, 64), Image.Resampling.LANCZOS)
                self._window_icon = ImageTk.PhotoImage(icon_image)
                self.iconphoto(True, self._window_icon)
            except Exception:
                pass

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._initial)
        self.after(120, self._poll)
        self.run_diagnosis()
        threading.Thread(target=self._sampler, daemon=True).start()
        if self.settings.get("auto_boost"):
            self.after(1800, self._auto_boost)

    # ---- shell ------------------------------------------------------------
    def _build(self):
        self.bg_canvas = tk.Canvas(self, bg=BG_OUTER, highlightthickness=0, bd=0)
        self.bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.bg_canvas.bind("<Configure>", self._on_bg_resize)

        self.container = ctk.CTkFrame(self, fg_color=CONTAINER, corner_radius=0,
                                      border_width=0)
        self.container.pack(padx=FRAME_INSET, pady=FRAME_INSET,
                            fill="both", expand=True)
        self.container.grid_columnconfigure(0, minsize=256, weight=0)
        self.container.grid_columnconfigure(1, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_content()

    def _on_bg_resize(self, _e=None):
        if self._bg_job:
            try:
                self.after_cancel(self._bg_job)
            except Exception:
                pass
        self._bg_job = self.after(180, self._draw_backdrop)

    def _draw_backdrop(self):
        self._bg_job = None
        w, h = self.bg_canvas.winfo_width(), self.bg_canvas.winfo_height()
        if w < 40 or h < 40:
            return
        if self._bg_size == (w, h) and self._bg_photo is not None:
            return
        if self._bg_rendering:
            return
        self._bg_rendering = True
        threading.Thread(target=self._render_backdrop, args=(w, h), daemon=True).start()

    def _render_backdrop(self, w, h):
        """Render the expensive backdrop off the UI thread."""
        try:
            self.q.put(("backdrop", w, h, make_backdrop(w, h)))
        except Exception as exc:
            self.q.put(("backdrop_error", str(exc)))

    def _on_banner_resize(self, _e=None):
        if self._banner_job:
            try:
                self.after_cancel(self._banner_job)
            except Exception:
                pass
        self._banner_job = self.after(320, self._banner_tick)

    def _banner_tick(self):
        self._banner_job = None
        try:
            w = self.banner_canvas.winfo_width()
            if w < 60:
                return
            self._draw_banner(int(w))
        except Exception:
            pass

    def _draw_banner(self, w=None):
        try:
            if w is None:
                w = self.banner_canvas.winfo_width()
            w = int(w)
            if w < 60:
                return
            h = max(40, int(round(w * BANNER_H / BANNER_W * self.scale)))
            img = _banner_image(w, h)
            self._banner_photo = ImageTk.PhotoImage(img)
            self.banner_canvas.delete("all")
            self.banner_canvas.create_image(0, 0, anchor="nw", image=self._banner_photo)
        except Exception:
            pass

    # ---- smooth scrolling ------------------------------------------------------
    def _on_smooth_scroll(self, e, scrollable=None):
        try:
            target = scrollable or self.diag_scroll
            cv = target._parent_canvas
            delta = int(getattr(e, "delta", 0))
            # Match Windows' conventional 20-line wheel step per 120-delta notch.
            units = -int(delta / 6)
            if units == 0 and delta:
                units = -1 if delta > 0 else 1
            if units:
                cv.yview_scroll(units, "units")
        except Exception:
            return None
        return "break"

    def _bind_scroll_tree(self, widget, scrollable):
        """Route wheel input from nested labels and cards to their scroll canvas."""
        try:
            if not getattr(widget, "_glrs_wheel_bound", False):
                widget.bind(
                    "<MouseWheel>",
                    lambda event, target=scrollable: self._on_smooth_scroll(event, target),
                    add="+",
                )
                widget._glrs_wheel_bound = True
        except Exception:
            pass
        for child in widget.winfo_children():
            self._bind_scroll_tree(child, scrollable)

    def _build_sidebar(self):
        sb = ctk.CTkFrame(self.container, fg_color=SIDEBAR, corner_radius=22)
        sb.grid(row=0, column=0, sticky="nsew", padx=(14, 0), pady=14)

        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=20, pady=(24, 26))
        mark = ctk.CTkLabel(logo, text="", image=ctk.CTkImage(
            light_image=make_logo(38), dark_image=make_logo(38), size=(38, 38)))
        mark.pack(side="left")
        ltxt = ctk.CTkFrame(logo, fg_color="transparent")
        ltxt.pack(side="left", padx=(10, 0))
        ShinyLabel(ltxt, "GameLoop", 14, SIDEBAR, weight="bold").pack(anchor="w")
        ctk.CTkLabel(ltxt, text="Render Smoother", font=_font(8.5),
                     text_color=TEXT_DIM).pack(anchor="w")

        nav = [("dashboard", "Dashboard", "home"),
               ("diagnose", "Diagnosis", "pulse"),
               ("fixes", "Fixes", "sliders"),
               ("live", "Live Boost", "bolt"),
               ("log", "Activity Log", "terminal")]
        for key, label, icon in nav:
            item = NavItem(sb, key, label, icon, lambda k=key: self._switch_view(k), self.scale)
            item.pack(fill="x", padx=14, pady=1)
            self.nav_items[key] = item

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=14, pady=(0, 14))

        if IS_WIN and not is_admin():
            notice = ctk.CTkFrame(bottom, fg_color="#171020", corner_radius=14,
                                  border_width=1, border_color="#33273f")
            notice.pack(fill="x", pady=(0, 12))
            ctk.CTkLabel(notice, text="LIMITED MODE", font=_font(8, True),
                         text_color=WARN).pack(anchor="w", padx=12, pady=(10, 1))
            ctk.CTkLabel(notice, text="Some fixes need admin rights.",
                         font=_font(8.5), text_color=TEXT_DIM,
                         wraplength=170, justify="left").pack(anchor="w", padx=12)
            ctk.CTkButton(notice, text="Restart as administrator", command=self._admin,
                          fg_color="transparent", hover_color="#221a2b", text_color=ACCENT,
                          height=24, corner_radius=8, anchor="w",
                          font=_font(8.5, True)).pack(fill="x", padx=8, pady=(2, 7))

        for key, label, icon in (("settings", "Settings", "gear"),
                                 ("support", "Support", "info")):
            item = NavItem(bottom, key, label, icon, lambda k=key: self._switch_view(k), self.scale)
            item.pack(fill="x", pady=1)
            self.nav_items[key] = item

        ctk.CTkLabel(bottom, text=f"Version {VERSION}", font=_font(8),
                     text_color=TEXT_FAINT).pack(anchor="w", padx=20, pady=(10, 0))
        credit = ctk.CTkFrame(bottom, fg_color="transparent")
        credit.pack(fill="x", padx=20, pady=(3, 0))
        ctk.CTkLabel(credit, text="", image=icon_ctk("send", 11, TEXT_FAINT)).pack(
            side="left")
        ctk.CTkLabel(credit, text=f" {DEV}", font=_font(8),
                     text_color=TEXT_FAINT).pack(side="left")
        link = ctk.CTkLabel(credit, text=TELEGRAM, font=_font(8),
                            text_color=TEXT_DIM, cursor="hand2")
        link.pack(side="left", padx=(6, 0))
        link.bind("<Button-1>", self._open_telegram)

    def _build_content(self):
        content = ctk.CTkFrame(self.container, fg_color="transparent")
        content.grid(row=0, column=1, sticky="nsew", padx=(20, 24), pady=(0, 20))

        # header
        header = ctk.CTkFrame(content, fg_color="transparent")
        header.pack(fill="x", pady=(22, 6))
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", anchor="n")
        wl = ctk.CTkFrame(left, fg_color="transparent")
        wl.pack(anchor="w")
        ShinyLabel(wl, [("Welcome, ", "#b3a4c6", "#8a7c9f"),
                        (self.user, "#ffffff", "#e3ccff")],
                   22, CONTAINER, weight="semibold").pack(anchor="w")
        ctk.CTkLabel(left, text="Here's your GameLoop render overview",
                     font=_font(9.5), text_color=TEXT_DIM).pack(anchor="w", pady=(1, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", anchor="n", pady=(2, 0))

        def icon_btn(name, cmd, tip):
            b = ctk.CTkButton(right, text="", image=icon_ctk(name, 16, TEXT_MAIN),
                              command=cmd, width=38, height=38, corner_radius=19,
                              fg_color="#17111f", hover_color="#201827",
                              border_width=1, border_color=BORDER)
            b.pack(side="left", padx=4)
            return b

        self.btn_bell = icon_btn("bell", lambda: self._switch_view("diagnose"), "Issues")
        icon_btn("gear", lambda: self._switch_view("settings"), "Settings")
        av = ctk.CTkLabel(right, text="", image=ctk.CTkImage(
            light_image=make_avatar(42, self.user[:1]),
            dark_image=make_avatar(42, self.user[:1]), size=(42, 42)))
        av.pack(side="left", padx=(10, 8))
        ut = ctk.CTkFrame(right, fg_color="transparent")
        ut.pack(side="left")
        ctk.CTkLabel(ut, text=self.user, font=_font(9.5, True),
                     text_color=TEXT_MAIN).pack(anchor="w")
        ctk.CTkLabel(ut, text=("Administrator" if is_admin() else "Standard user") +
                     "  ·  Windows", font=_font(8), text_color=TEXT_FAINT).pack(anchor="w")

        # header banner
        self.banner_canvas = tk.Canvas(content, bg="#0d0a12", highlightthickness=0, bd=0)
        self.banner_canvas.pack(fill="x", pady=(12, 2))
        self.banner_canvas.bind("<Configure>", self._on_banner_resize)
        self._draw_banner()

        self.view_area = ctk.CTkFrame(content, fg_color="transparent")
        self.view_area.pack(fill="both", expand=True)
        self.view_area.grid_columnconfigure(0, weight=1)
        self.view_area.grid_rowconfigure(0, weight=1)

        self._build_dashboard()
        self._build_diagnose()
        self._build_fixes()
        self._build_live()
        self._build_log()
        self._build_settings()
        self._build_support()
        self._switch_view("dashboard")

    # ---- common bits ------------------------------------------------------
    def _card(self, parent, **kw):
        kw.setdefault("fg_color", CARD)
        kw.setdefault("corner_radius", 20)
        kw.setdefault("border_width", 1)
        kw.setdefault("border_color", BORDER)
        return ctk.CTkFrame(parent, **kw)

    def _primary(self, parent, text, cmd, width=140, height=38):
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=height,
                             corner_radius=height // 2, fg_color=ACCENT,
                             hover_color="#f7edff", text_color=DARK_TEXT,
                             font=_font(9, True))

    def _ghost(self, parent, text, cmd, width=120, height=38):
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=height,
                             corner_radius=height // 2, fg_color="transparent",
                             hover_color="#191121", border_width=1,
                             border_color=BORDER, text_color=TEXT_MAIN, font=_font(9))

    def _nav_active(self, key):
        for k, item in self.nav_items.items():
            item.set_active(k == key)

    def _switch_view(self, key):
        if key not in self.views:
            return
        self._nav_active(key)
        for v in self.views.values():
            v.grid_remove()
        self.views[key].grid(row=0, column=0, sticky="nsew")
        # header banner only on the dashboard section
        if key == "dashboard":
            try:
                self.banner_canvas.pack(fill="x", pady=(12, 2), before=self.view_area)
                self.after_idle(self._draw_banner)
            except Exception:
                pass
        else:
            try:
                self.banner_canvas.pack_forget()
            except Exception:
                pass
        if key == "dashboard" and self._ui_ready:
            self.after(120, self._draw_health)
            self.after(180, self._draw_chart)
            self.after(240, self._draw_live_graph)
        elif key == "live":
            self.after(30, lambda: self._draw_live_graph())

    # ===================== DASHBOARD =====================
    def _build_dashboard(self):
        frame = ctk.CTkScrollableFrame(
            self.view_area, fg_color="transparent",
            scrollbar_button_color="#2a2134", scrollbar_button_hover_color="#3a2e48")
        self.views["dashboard"] = frame
        for c in range(3):
            frame.grid_columnconfigure(c, weight=1, uniform="dash")
        frame.grid_rowconfigure(0, weight=1, minsize=150)
        frame.grid_rowconfigure(1, weight=1, minsize=170)
        frame.grid_rowconfigure(2, weight=2, minsize=160)

        self.health_canvas = tk.Canvas(frame, bg=CONTAINER, highlightthickness=0, bd=0,
                                       width=300, height=160)
        self.health_canvas.grid(row=0, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        self.health_canvas.bind("<Configure>", self._on_health_config)

        self._build_checks(frame)
        self._build_metrics(frame)
        self._build_reco(frame)
        self._build_chart(frame)
        self._bind_scroll_tree(frame, frame)

    # ---- glass health card ------------------------------------------------
    def _on_health_config(self, _e=None):
        if self._health_job:
            try:
                self.after_cancel(self._health_job)
            except Exception:
                pass
        self._health_job = self.after(80, self._draw_health)

    def _health_values(self):
        if not self.findings:
            return "--", "Running first scan...", TEXT_FAINT
        bad = sum(f["sev"] == "BAD" for f in self.findings)
        warn = sum(f["sev"] == "WARN" for f in self.findings)
        score = max(35, 100 - 18 * bad - 7 * warn)
        if score >= 85:
            col = SUCCESS
        elif score >= 65:
            col = WARN
        else:
            col = DANGER
        n = bad + warn
        cap = (f"{n} check{'s' if n != 1 else ''} need attention" if n
               else "All checks passed")
        return str(score), cap, col

    def _refresh_health(self):
        self._health_vals = self._health_values()
        self._draw_health()

    def _draw_health(self):
        self._health_job = None
        c = getattr(self, "health_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40 or h < 40:
            return
        if (w, h) != self._health_size or self._health_photo is None:
            self._health_photo = ImageTk.PhotoImage(make_glass(w, h, 20))
            self._health_size = (w, h)
        score, cap, col = getattr(self, "_health_vals", self._health_values())
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._health_photo)
        if not hasattr(self, "_health_title_photo"):
            self._health_title_photo = ImageTk.PhotoImage(text_image(
                [("Render Health", "#ffffff", "#d9bdff")], _sz(10.5),
                weight="bold", glow_alpha=72, pad=3))
        c.create_image(22, 18, anchor="nw", image=self._health_title_photo)
        round_rect(c, w - 78, 15, w - 16, 39, 12,
                   fill="#2b2135", outline="#4b3c5c")
        c.create_oval(w - 66, 25, w - 60, 31, fill=col, outline="")
        c.create_text(w - 55, 27, text="Live", anchor="w", fill=TEXT_MAIN,
                      font=_cf(8.5))
        if score != "--":
            key = ("score", score)
            if getattr(self, "_score_key", None) != key:
                self._score_photo = ImageTk.PhotoImage(text_image(
                    [(score, "#ffffff", "#e8d3ff")], _sz(28),
                    display=True, weight="xbold", glow_alpha=85, pad=4))
                self._score_key = key
            c.create_image(19, h - 29, anchor="sw", image=self._score_photo)
            c.create_text(20 + self._score_photo.width(), h - 30,
                          text="%", anchor="sw", fill=TEXT_DIM,
                          font=_cf(12, True))
        else:
            c.create_text(22, h - 30, text=score, anchor="sw",
                          fill=TEXT_MAIN, font=_cf(28, True, True))
        c.create_text(23, h - 12, text=cap, anchor="sw", fill=TEXT_DIM,
                      font=_cf(8.5, weight="medium"))

    # ---- top checks (watchlist) ------------------------------------------
    def _build_checks(self, parent):
        card = self._card(parent)
        card.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(0, 12), pady=(0, 12))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 8))
        ShinyLabel(head, "Top Checks", 11, CARD, weight="bold").pack(side="left")
        self.checks_count = ctk.CTkLabel(head, text="scanning", font=_font(8),
                                         text_color=TEXT_FAINT)
        self.checks_count.pack(side="right")

        tabs = ctk.CTkFrame(card, fg_color="transparent")
        tabs.pack(fill="x", padx=14, pady=(0, 8))
        self.check_tabs = {}
        for key, label in (("all", "All"), ("issues", "Issues"), ("passed", "Passed")):
            b = ctk.CTkButton(tabs, text=label, width=62, height=28, corner_radius=14,
                              fg_color="transparent", hover_color="#1c1424",
                              border_width=1, border_color=BORDER,
                              text_color=TEXT_DIM, font=_font(8.5),
                              command=lambda k=key: self._set_check_tab(k))
            b.pack(side="left", padx=(0, 6))
            self.check_tabs[key] = b

        self.checks_body = ctk.CTkFrame(card, fg_color="transparent")
        ctk.CTkButton(card, text="View full report", image=icon_ctk("arrow_ur", 10, TEXT_DIM),
                      compound="right", command=lambda: self._switch_view("diagnose"),
                      fg_color="transparent", hover_color="#160f1e", anchor="w",
                      text_color=TEXT_DIM, height=28, corner_radius=8,
                      font=_font(8.5)).pack(side="bottom", fill="x", padx=14, pady=(0, 8))
        self.checks_body.pack(fill="both", expand=True, padx=10, pady=(0, 2))
        self._set_check_tab("all")

    def _set_check_tab(self, key):
        self.check_tab = key
        for k, b in self.check_tabs.items():
            on = (k == key)
            b.configure(fg_color="#e9dcf5" if on else "transparent",
                        text_color=DARK_TEXT if on else TEXT_DIM,
                        hover_color="#f4eaff" if on else "#1c1424",
                        border_width=0 if on else 1, border_color=BORDER,
                        font=_font(8.5, on))
        self._refresh_checks()

    def _refresh_checks(self):
        body = getattr(self, "checks_body", None)
        if body is None:
            return
        for w in body.winfo_children():
            w.destroy()
        order = {"BAD": 0, "WARN": 1, "OK": 2, "INFO": 3}
        items = list(self.findings)
        if self.check_tab == "issues":
            items = [f for f in items if f["sev"] in ("BAD", "WARN")]
        elif self.check_tab == "passed":
            items = [f for f in items if f["sev"] == "OK"]
        items = [f for f in items if f["title"].lower() != "windows"]
        items.sort(key=lambda f: order.get(f["sev"], 9))
        items = items[:5]
        try:
            self.checks_count.configure(text=f"{len(items)} shown")
        except Exception:
            pass
        if not items:
            ctk.CTkLabel(body, text="Nothing here yet.\nRun a scan to fill this list.",
                         font=_font(9), text_color=TEXT_FAINT, justify="left").pack(
                anchor="w", padx=10, pady=18)
            self._bind_scroll_tree(self.views["dashboard"], self.views["dashboard"])
            return
        for f in items:
            sev = f["sev"]
            short, fg, bg = SEV_META.get(sev, SEV_META["INFO"])
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkButton(row, text=short, command=lambda: self._switch_view("diagnose"),
                          width=52, height=23, corner_radius=11, fg_color=bg,
                          hover_color=bg, text_color=fg, font=_font(7.5, True)).pack(
                side="right", padx=(4, 6))
            tile = ctk.CTkLabel(row, text="", image=ctk.CTkImage(
                light_image=make_tile(_finding_icon(f["title"]), 34),
                dark_image=make_tile(_finding_icon(f["title"]), 34), size=(34, 34)))
            tile.pack(side="left", padx=(4, 9))
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True)
            title = f["title"]
            ctk.CTkLabel(txt, text=(title[:24] + "…") if len(title) > 25 else title,
                         font=_font(9, True), text_color=TEXT_MAIN,
                         anchor="w").pack(fill="x")
            detail = f["detail"].replace("\n", " ")
            ctk.CTkLabel(txt, text=(detail[:30] + "…") if len(detail) > 31 else detail,
                         font=_font(7.5), text_color=TEXT_FAINT,
                         anchor="w").pack(fill="x")
        self._bind_scroll_tree(self.views["dashboard"], self.views["dashboard"])

    # ---- live metrics (portfolio) ----------------------------------------
    def _build_metrics(self, parent):
        card = self._card(parent)
        card.grid(row=0, column=2, rowspan=2, sticky="nsew", pady=(0, 12))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 8))
        ShinyLabel(head, "Live Metrics", 11, CARD, weight="bold").pack(side="left")
        ctk.CTkButton(head, text="See all", command=lambda: self._switch_view("live"),
                      width=62, height=26, corner_radius=13, fg_color="transparent",
                      hover_color="#1c1424", border_width=1, border_color=BORDER,
                      text_color=TEXT_MAIN, font=_font(8)).pack(side="right")

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        for i in (0, 1):
            grid.grid_rowconfigure(i, weight=1, uniform="m")
            grid.grid_columnconfigure(i, weight=1, uniform="m")

        self.metric_labels = {}
        specs = (("cpu", "cpu", "CPU LOAD", "now"),
                 ("ram", "memory", "MEMORY", "used"),
                 ("eng", "gamepad", "ENGINE", "proc"),
                 ("stalls", "bolt", "STALLS", "60 s"))
        for i, (key, icon, label, unit) in enumerate(specs):
            mini = ctk.CTkFrame(grid, fg_color=MINI, corner_radius=14,
                                border_width=1, border_color=BORDER_SOFT)
            mini.grid(row=i // 2, column=i % 2, sticky="nsew",
                      padx=(0 if i % 2 == 0 else 5, 0),
                      pady=(0 if i < 2 else 5, 0))
            val = ctk.CTkLabel(mini, text="--", font=_font(15, True, True),
                               text_color=TEXT_MAIN, anchor="w")
            val.pack(anchor="w", padx=11, pady=(11, 0))
            sub = ctk.CTkLabel(mini, text="waiting", font=_font(7.5),
                               text_color=TEXT_FAINT, anchor="w")
            sub.pack(anchor="w", padx=11, pady=(0, 2))
            foot = ctk.CTkFrame(mini, fg_color="transparent")
            foot.pack(side="bottom", fill="x", padx=10, pady=(4, 9))
            ctk.CTkLabel(foot, text="", image=icon_ctk(icon, 12, TEXT_DIM)).pack(side="left")
            ctk.CTkLabel(foot, text=label, font=_font(7, True),
                         text_color=TEXT_DIM).pack(side="left", padx=(5, 0))
            ctk.CTkLabel(foot, text=unit, font=_font(7),
                         text_color=TEXT_FAINT).pack(side="right")
            self.metric_labels[key] = {"value": val, "sub": sub}

    def _refresh_metrics(self):
        labels = getattr(self, "metric_labels", {})
        if not labels:
            return
        s = self.live
        try:
            vm = psutil.virtual_memory()
            used = vm.used / 2 ** 30
            total = vm.total / 2 ** 30
        except Exception:
            used, total = 0, 0
        vals = {
            "cpu": (f"{s['total']:.0f}%", "system load"),
            "ram": (f"{s['ram']:.0f}%", f"{used:.1f} / {total:.1f} GB"),
            "eng": (str(s["eng_n"]), "engine process" + ("es" if s["eng_n"] != 1 else "")),
            "stalls": (str(s["hitches"]), f"worst {s['worst']:.0f} ms"),
        }
        for key, (v, sub) in vals.items():
            if key in labels:
                labels[key]["value"].configure(text=v)
                labels[key]["sub"].configure(text=sub)

    # ---- recommended actions (decisions) ---------------------------------
    def _build_reco(self, parent):
        card = self._card(parent)
        card.grid(row=1, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        ctk.CTkLabel(card, text="Recommended Actions",
                     font=_font(10.5, True), text_color=TEXT_MAIN,
                     anchor="w").pack(fill="x", padx=18, pady=(13, 2))
        self.reco_desc = ctk.CTkLabel(
            card, text="These fixes are normal Windows settings, backed up and reversible. "
                       "Apply them in one click.",
            font=_font(8.5), text_color=TEXT_DIM, justify="left",
            wraplength=250, anchor="w")
        self.reco_desc.pack(fill="x", padx=18, pady=(0, 0))
        self._reco_canvas = tk.Canvas(card, bg=CARD, highlightthickness=0, bd=0,
                                      width=250, height=96)
        self._reco_canvas.pack(fill="both", expand=True, pady=(0, 0))
        self._reco_canvas.bind("<Configure>", lambda e: self._draw_reco())
        self._reco_canvas.bind("<Motion>", self._reco_motion)
        self._reco_canvas.bind("<Leave>", lambda e: self._reco_hover_set(False))
        self._reco_canvas.bind("<Button-1>", self._reco_click)
        self._reco_action = self.run_diagnosis
        self._reco_text = "Run a new scan"
        self._reco_rect = None

    def _recommended(self):
        seen = []
        for f in self.findings:
            k = f.get("fix")
            if k in FIXES and k not in seen:
                seen.append(k)
        return seen

    def _draw_reco(self):
        c = getattr(self, "_reco_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40 or h < 30:
            return
        sig = (w, h)
        if getattr(self, "_reco_sig", None) != sig:
            base = _vgrad(w, h, CARD, "#2a1840")
            _glow(base, w * 0.55, h * 1.16, max(w, h) * 0.62,
                  (186, 110, 205), 0.55)
            _glow(base, w * 0.14, h * 1.26, max(w, h) * 0.46,
                  (120, 62, 170), 0.45)
            # Ease the top of the canvas into the card so there is no seam.
            fade = max(26, int(h * 0.32))
            row = Image.new("RGB", (w, 1), CARD)
            for yy in range(min(fade, h)):
                t = (yy / fade) ** 1.7
                strip = base.crop((0, yy, w, yy + 1))
                base.paste(Image.blend(row, strip, t), (0, yy))
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                [0, 0, w - 1, h - 1], radius=19, fill=255)
            img = Image.new("RGB", (w, h), CARD)
            img.paste(base, (0, 0), mask)
            self._reco_photo = ImageTk.PhotoImage(img)
            self._reco_sig = sig
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._reco_photo)
        self._draw_reco_btn()

    def _draw_reco_btn(self):
        c = getattr(self, "_reco_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40:
            return
        c.delete("cta")
        cx, cy = w / 2, h * 0.60
        x1, y1, x2, y2 = cx - 100, cy - 19, cx + 100, cy + 19
        fill = "#fbf2ff" if self._reco_hover else "#f0e1ff"
        round_rect(c, x1, y1, x2, y2, 19, fill=fill, outline="#ffffff",
                   width=1, tags=("cta",))
        c.create_text(cx, cy, text=self._reco_text, fill=DARK_TEXT,
                      font=_cf(9, True), tags=("cta",))
        self._reco_rect = (x1, y1, x2, y2)

    def _reco_hover_set(self, on):
        if self._reco_hover == on:
            return
        self._reco_hover = on
        try:
            self._reco_canvas.configure(cursor="hand2" if on else "")
        except Exception:
            pass
        self._draw_reco_btn()

    def _reco_motion(self, e):
        r = getattr(self, "_reco_rect", None)
        inside = bool(r and r[0] <= e.x <= r[2] and r[1] <= e.y <= r[3])
        self._reco_hover_set(inside)

    def _reco_click(self, e):
        r = getattr(self, "_reco_rect", None)
        if r and r[0] <= e.x <= r[2] and r[1] <= e.y <= r[3]:
            self._reco_action()

    def _refresh_reco(self):
        fixes = self._recommended()
        if fixes:
            self.reco_desc.configure(
                text=f"{len(fixes)} safe, reversible fix{'es' if len(fixes) != 1 else ''} "
                     "ready from your latest scan. Apply them in one click.")
            self._reco_text = f"Apply {len(fixes)} recommended"
            self._reco_action = self._apply_recommended
        elif self.findings:
            self.reco_desc.configure(
                text="No fixes are needed right now. Re-scan after launching GameLoop "
                     "or installing a new GPU driver.")
            self._reco_text = "Run a new scan"
            self._reco_action = self.run_diagnosis
        else:
            self.reco_desc.configure(
                text="Reading your hardware, power plan and GameLoop install to find "
                     "anything that can hurt frame pacing.")
            self._reco_text = "Scanning..."
            self._reco_action = self.run_diagnosis
        self._draw_reco()

    def _apply_recommended(self):
        fixes = self._recommended()
        if fixes:
            self._run_fixes(fixes, False)
        else:
            self.run_diagnosis()

    # ---- performance chart ------------------------------------------------
    def _build_chart(self, parent):
        card = self._card(parent)
        card.grid(row=2, column=0, columnspan=3, sticky="nsew")
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(13, 2))
        ShinyLabel(head, "Render Performance", 11, CARD, weight="bold").pack(side="left")
        pills = ctk.CTkFrame(head, fg_color="transparent")
        pills.pack(side="right")
        self.range_buttons = {}
        for label, sec in (("15s", 15), ("30s", 30), ("60s", 60), ("2m", 120), ("5m", 300)):
            b = ctk.CTkButton(pills, text=label, width=44, height=26, corner_radius=13,
                              fg_color="transparent", hover_color="#1c1424",
                              border_width=1, border_color=BORDER, text_color=TEXT_DIM,
                              font=_font(8), command=lambda s=sec: self._set_chart_range(s))
            b.pack(side="left", padx=(0, 6))
            self.range_buttons[sec] = b
        self.chart_canvas = tk.Canvas(card, bg=CARD, highlightthickness=0, bd=0,
                                      width=600, height=140)
        self.chart_canvas.pack(fill="both", expand=True, padx=18, pady=(2, 12))
        self.chart_canvas.bind("<Configure>", self._on_chart_config)
        self.chart_canvas.bind("<Motion>", self._chart_motion)
        self.chart_canvas.bind("<Leave>", self._chart_leave)
        self._style_ranges()

    def _style_ranges(self):
        for sec, b in self.range_buttons.items():
            on = (sec == self.chart_range)
            b.configure(fg_color="#e9dcf5" if on else "transparent",
                        text_color=DARK_TEXT if on else TEXT_DIM,
                        hover_color="#f4eaff" if on else "#1c1424",
                        border_width=0 if on else 1, border_color=BORDER,
                        font=_font(8, on))

    def _set_chart_range(self, sec):
        self.chart_range = sec
        self._style_ranges()
        self._draw_chart()

    def _on_chart_config(self, _e=None):
        if self._chart_job:
            try:
                self.after_cancel(self._chart_job)
            except Exception:
                pass
        self._chart_job = self.after(70, self._draw_chart)

    def _draw_chart(self):
        c = getattr(self, "chart_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 90 or h < 90:
            return
        c.delete("all")
        pl, pt, pr, pb = 42, 12, w - 16, h - 28
        top_col, bot_col = "#2a1b38", CARD
        for y in range(pt, pb + 1, 1):
            t = (y - pt) / max(1, pb - pt)
            c.create_line(pl, y, pr, y, fill=_hex(_mix(top_col, bot_col, t)))
        for i in range(5):
            y = pt + (pb - pt) * i / 4
            val = 100 - 25 * i
            c.create_text(pl - 9, y, text=f"{val}%", anchor="e",
                          fill=TEXT_FAINT, font=_cf(7.5))
        vals = list(self.hist_total)[-self.chart_range:]
        if len(vals) < 2:
            c.create_text((pl + pr) / 2, (pt + pb) / 2,
                          text="Collecting live samples...", fill=TEXT_FAINT,
                          font=_cf(9))
            self._chart_geom = None
            return
        n = len(vals)
        pts = []
        for i, v in enumerate(vals):
            x = pl + (pr - pl) * i / (n - 1)
            y = pb - (max(0.0, min(100.0, v)) / 100) * (pb - pt)
            pts.append((x, y))
        flat = [p for pt2 in pts for p in pt2]
        fill_poly = [pl, pt, pr, pt] + [q for p in reversed(pts) for q in p]
        c.create_polygon(*fill_poly, fill=CARD, outline="")
        for i in range(5):
            y = pt + (pb - pt) * i / 4
            c.create_line(pl, y, pr, y, fill=GRAPH_GRID)
        c.create_line(pl, pt, pl, pb, fill="#171020")
        c.create_line(pl, pb, pr, pb, fill="#171020")
        sec = self.chart_range
        for i in range(5):
            x = pl + (pr - pl) * i / 4
            lab = "now" if i == 4 else f"-{int(sec * (1 - i / 4))}s"
            c.create_text(x, pb + 12, text=lab, fill=TEXT_FAINT, font=_cf(7.5),
                          anchor="center")
        eng = list(self.hist_eng)[-sec:]
        if len(eng) >= 2 and max(eng) > 0.4:
            epts = []
            for i, v in enumerate(eng):
                x = pl + (pr - pl) * i / (len(eng) - 1)
                y = pb - (max(0.0, min(100.0, v)) / 100) * (pb - pt)
                epts.append((x, y))
            c.create_line(*[q for p in epts for q in p], fill="#7e4c72",
                          width=1, smooth=True)
        c.create_line(*flat, fill="#33203f", width=9, joinstyle="round")
        c.create_line(*flat, fill="#4c2d60", width=5, joinstyle="round")
        c.create_line(*flat, fill=GRAPH_MAIN, width=2, joinstyle="round", smooth=True)
        self._chart_geom = {"pl": pl, "pt": pt, "pr": pr, "pb": pb,
                            "pts": pts, "vals": vals,
                            "eng": list(self.hist_eng)[-sec:]}
        if self._chart_mouse:
            self._draw_hover_at(self._chart_mouse[0])

    def _chart_motion(self, e):
        self._chart_mouse = (e.x, e.y)
        g = self._chart_geom
        c = getattr(self, "chart_canvas", None)
        if not g or c is None:
            return
        if not (g["pl"] - 4 <= e.x <= g["pr"] + 4 and g["pt"] - 8 <= e.y <= g["pb"] + 10):
            c.delete("hover")
            return
        self._draw_hover_at(e.x)

    def _chart_leave(self, _e=None):
        self._chart_mouse = None
        c = getattr(self, "chart_canvas", None)
        if c is not None:
            c.delete("hover")

    def _draw_hover_at(self, x):
        g = self._chart_geom
        c = getattr(self, "chart_canvas", None)
        if not g or c is None:
            return
        n = len(g["pts"])
        idx = int(round((x - g["pl"]) / max(1, (g["pr"] - g["pl"])) * (n - 1)))
        idx = max(0, min(n - 1, idx))
        px, py = g["pts"][idx]
        c.delete("hover")
        c.create_line(px, g["pt"] + 2, px, g["pb"], fill="#6b5680", dash=(4, 4),
                      tags=("hover",))
        c.create_oval(px - 9, py - 9, px + 9, py + 9, fill="#3a2450",
                      outline="#765a91", tags=("hover",))
        c.create_oval(px - 4, py - 4, px + 4, py + 4, fill="#f6ecff",
                      outline="", tags=("hover",))
        tw, th = 138, 66
        tx = px + 16
        if tx + tw > g["pr"]:
            tx = px - 16 - tw
        ty = max(g["pt"] + 4, min(g["pb"] - th, py - th - 12))
        round_rect(c, tx + 2, ty + 3, tx + tw + 2, ty + th + 3, 10,
                   fill="#040208", tags=("hover",))
        round_rect(c, tx, ty, tx + tw, ty + th, 10,
                   fill="#1a1223", outline="#3d2d4d", tags=("hover",))
        t = datetime.datetime.now() - datetime.timedelta(seconds=n - 1 - idx)
        c.create_text(tx + 12, ty + 11, text=t.strftime("%H:%M:%S"), anchor="nw",
                      fill=TEXT_FAINT, font=_cf(7.5), tags=("hover",))
        c.create_text(tx + 12, ty + 25, text=f"CPU {g['vals'][idx]:.0f}%", anchor="nw",
                      fill=TEXT_MAIN, font=_cf(11, True), tags=("hover",))
        eng = g.get("eng") or []
        ev = eng[idx] if idx < len(eng) else 0
        c.create_text(tx + 12, ty + 47, text=f"Engine {ev:.0f}%  ·  live",
                      anchor="nw", fill=GRAPH_ENGINE, font=_cf(7.5),
                      tags=("hover",))

    def _draw_live_graph(self):
        c = getattr(self, "live_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 90 or h < 80:
            return
        c.delete("all")
        c.configure(bg=CARD)
        pl, pt, pr, pb = 40, 10, w - 14, h - 24
        for y in range(pt, pb + 1):
            t = (y - pt) / max(1, pb - pt)
            c.create_line(pl, y, pr, y, fill=_hex(_mix("#241731", CARD, t)))
        vals = list(self.hist_total)[-120:]
        if len(vals) >= 2:
            pts = []
            for i, v in enumerate(vals):
                pts.append((pl + (pr - pl) * i / (len(vals) - 1),
                            pb - (max(0, min(100, v)) / 100) * (pb - pt)))
            poly = [pl, pt, pr, pt] + [q for p in reversed(pts) for q in p]
            c.create_polygon(*poly, fill=CARD, outline="")
            for i in range(4):
                y = pt + (pb - pt) * i / 3
                c.create_line(pl, y, pr, y, fill=GRAPH_GRID)
            flat = [q for p in pts for q in p]
            c.create_line(*flat, fill="#33203f", width=8, joinstyle="round")
            c.create_line(*flat, fill=GRAPH_MAIN, width=2, smooth=True)
            eng = list(self.hist_eng)[-120:]
            if len(eng) >= 2 and max(eng) > 0.4:
                epts = []
                for i, v in enumerate(eng):
                    epts.append((pl + (pr - pl) * i / (len(eng) - 1),
                                 pb - (max(0, min(100, v)) / 100) * (pb - pt)))
                c.create_line(*[q for p in epts for q in p], fill=GRAPH_ENGINE,
                              width=1, smooth=True)
        else:
            c.create_text((pl + pr) / 2, (pt + pb) / 2, text="No samples yet",
                          fill=TEXT_FAINT, font=_cf(9))
        for i in range(4):
            y = pt + (pb - pt) * i / 3
            c.create_text(pl - 8, y, text=f"{100 - i * 33}%", anchor="e",
                          fill=TEXT_FAINT, font=_cf(7.5))
        c.create_text(pr, pb + 11, text="now", anchor="e", fill=TEXT_FAINT, font=_cf(7.5))
        c.create_text(pl, pb + 11, text="-2m", anchor="w", fill=TEXT_FAINT, font=_cf(7.5))

    # ===================== DIAGNOSE =====================
    def _build_diagnose(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["diagnose"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ShinyLabel(top, "Diagnostics", 16, CONTAINER, weight="bold").pack(anchor="w")
        ctk.CTkLabel(top, text="Every setting that affects emulator frame pacing, checked live.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").pack(anchor="w")

        stats = ctk.CTkFrame(frame, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(3):
            stats.grid_columnconfigure(i, weight=1, uniform="s")
        self.diag_stat = {}
        for i, (key, label, col) in enumerate((("bad", "Critical", DANGER),
                                               ("warn", "Warnings", WARN),
                                               ("ok", "Passed", SUCCESS))):
            c = ctk.CTkFrame(stats, fg_color=CARD, corner_radius=16,
                             border_width=1, border_color=BORDER_SOFT)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5,
                                                      0 if i == 2 else 5))
            v = ctk.CTkLabel(c, text="0", font=_font(18, True, True), text_color=col)
            v.pack(side="left", padx=(16, 8), pady=10)
            ctk.CTkLabel(c, text=label, font=_font(8), text_color=TEXT_DIM).pack(
                side="left", pady=10)
            self.diag_stat[key] = v

        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self._primary(bar, "Run diagnosis", self.run_diagnosis, width=132,
                      height=36).pack(side="left", padx=(0, 8))
        self._ghost(bar, "Export report", self.export, width=122,
                    height=36).pack(side="left", padx=(0, 8))
        self.diag_status = ctk.CTkLabel(bar, text="", font=_font(8.5),
                                        text_color=TEXT_DIM)
        self.diag_status.pack(side="left", padx=14)

        self.diag_scroll = ctk.CTkScrollableFrame(
            frame, fg_color="transparent",
            scrollbar_button_color="#2a2134", scrollbar_button_hover_color="#3a2e48")
        self.diag_scroll.grid(row=3, column=0, sticky="nsew")
        self._bind_scroll_tree(self.diag_scroll, self.diag_scroll)

        ctk.CTkLabel(frame, text="Every change is a normal Windows setting and is backed up. "
                                "Use Undo on the Fixes tab to restore it.",
                     font=_font(8), text_color=TEXT_FAINT, anchor="w").grid(
            row=4, column=0, sticky="w", pady=(8, 0))

    def _render_diagnosis(self):
        scroll = getattr(self, "diag_scroll", None)
        if scroll is None:
            return
        for w in scroll.winfo_children():
            w.destroy()
        items = self.findings
        if not items:
            ctk.CTkLabel(scroll, text="Scanning your system. Results appear here.",
                         font=_font(9), text_color=TEXT_FAINT).pack(anchor="w",
                                                                   padx=8, pady=20)
            self._bind_scroll_tree(scroll, scroll)
            return
        for f in items:
            sev = f["sev"]
            short, fg, bg = SEV_META.get(sev, SEV_META["INFO"])
            card = ctk.CTkFrame(scroll, fg_color=CARD, corner_radius=16,
                                border_width=1, border_color=BORDER_SOFT)
            card.pack(fill="x", padx=2, pady=4)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=15, pady=12)
            head = ctk.CTkFrame(inner, fg_color="transparent")
            head.pack(fill="x")
            ctk.CTkLabel(head, text=short, width=52, height=23, corner_radius=8,
                         fg_color=bg, text_color=fg,
                         font=_font(7.5, True)).pack(side="left")
            ctk.CTkLabel(head, text=f["title"], font=_font(9.5, True),
                         text_color=TEXT_MAIN, anchor="w").pack(side="left", padx=10)
            if f.get("fix") in FIXES:
                ctk.CTkButton(head, text="Fix", command=lambda k=f["fix"]: self._run_fixes([k], False),
                              width=54, height=26, corner_radius=13, fg_color=ACCENT,
                              hover_color="#f7edff", text_color=DARK_TEXT,
                              font=_font(8, True)).pack(side="right")
            ctk.CTkLabel(inner, text=f["detail"], font=_font(8.5),
                         text_color=TEXT_DIM, justify="left", anchor="w",
                         wraplength=640).pack(fill="x", pady=(6, 0))
        self._bind_scroll_tree(scroll, scroll)

    def _update_counts(self):
        bad = sum(f["sev"] == "BAD" for f in self.findings)
        warn = sum(f["sev"] == "WARN" for f in self.findings)
        ok = sum(f["sev"] == "OK" for f in self.findings)
        for key, val in (("bad", bad), ("warn", warn), ("ok", ok)):
            if key in self.diag_stat:
                self.diag_stat[key].configure(text=str(val))
        if hasattr(self, "diag_status"):
            n = bad + warn
            self.diag_status.configure(
                text=(f"{n} issue{'s' if n != 1 else ''} need attention" if n
                      else "All clear" if self.findings else "Scanning..."))

    # ===================== FIXES =====================
    def _build_fixes(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["fixes"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(4, weight=1)

        ShinyLabel(frame, "Fixes", 16, CONTAINER, weight="bold").grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(frame, text="Each fix is backed up first, so it can always be undone.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").grid(
            row=1, column=0, sticky="w", pady=(0, 10))

        box = ctk.CTkFrame(frame, fg_color="transparent")
        box.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        box.grid_columnconfigure(0, weight=1)
        for i, (key, (label, _, per_exe)) in enumerate(FIXES.items()):
            v = ctk.BooleanVar(value=key in ("gpu_pref", "fso", "power"))
            self.fix_vars[key] = v
            row = ctk.CTkFrame(box, fg_color=CARD, corner_radius=14,
                               border_width=1, border_color=BORDER_SOFT)
            row.grid(row=i, column=0, sticky="ew", pady=3)
            ctk.CTkCheckBox(row, text=label, variable=v, corner_radius=5,
                            checkbox_width=19, checkbox_height=19,
                            fg_color=ACCENT_DEEP, hover_color=ACCENT,
                            border_color="#4a3c58", checkmark_color=DARK_TEXT,
                            text_color=TEXT_MAIN, font=_font(9)).pack(
                side="left", padx=15, pady=11)
            ctk.CTkLabel(row, text=("per-app" if per_exe else "system"),
                         font=_font(7.5), text_color=TEXT_FAINT).pack(
                side="right", padx=15)

        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", pady=(4, 10))
        self._primary(actions, "Apply selected", self.apply_selected, width=132,
                      height=36).pack(side="left", padx=(0, 8))
        self._ghost(actions, "Undo selected", lambda: self.apply_selected(undo=True),
                    width=122, height=36).pack(side="left", padx=(0, 8))
        self._ghost(actions, "Add exe...", self.add_exe, width=96,
                    height=36).pack(side="left", padx=(0, 8))
        self.fix_count = ctk.CTkLabel(actions, text="", font=_font(8.5),
                                      text_color=TEXT_DIM)
        self.fix_count.pack(side="left", padx=12)

        exe_head = ctk.CTkFrame(frame, fg_color="transparent")
        exe_head.grid(row=4, column=0, sticky="new")
        ctk.CTkLabel(exe_head, text="GameLoop executables", font=_font(9, True),
                     text_color=TEXT_MAIN).pack(side="left")
        ctk.CTkLabel(exe_head, text="  per-app fixes apply to these",
                     font=_font(8), text_color=TEXT_FAINT).pack(side="left")

        exef = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=14,
                            border_width=1, border_color=BORDER_SOFT)
        exef.grid(row=5, column=0, sticky="nsew", pady=(6, 0))
        frame.grid_rowconfigure(5, weight=1)
        exef.grid_columnconfigure(0, weight=1)
        exef.grid_rowconfigure(0, weight=1)
        self.exebox = tk.Listbox(exef, bg="#0a0710", fg=TEXT_MAIN, selectbackground="#3d2b51",
                                 selectforeground=TEXT_MAIN, borderwidth=0,
                                 highlightthickness=0, font=_cf(8.5),
                                 activestyle="none")
        self.exebox.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=6)
        vsb = ctk.CTkScrollbar(exef, command=self.exebox.yview, width=9,
                               fg_color="transparent", button_color="#2c2338",
                               button_hover_color="#433552")
        vsb.grid(row=0, column=1, sticky="ns", pady=8, padx=(0, 8))
        self.exebox.configure(yscrollcommand=vsb.set)

    # ===================== LIVE BOOST =====================
    def _build_live(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["live"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        ShinyLabel(frame, "Live Boost", 16, CONTAINER, weight="bold").grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(frame, text="Keeps the emulator engine scheduled smoothly while you play.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").grid(
            row=1, column=0, sticky="w", pady=(0, 10))

        hero = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                            border_width=1, border_color=BORDER)
        hero.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        hleft = ctk.CTkFrame(hero, fg_color="transparent")
        hleft.pack(side="left", fill="both", expand=True, padx=18, pady=14)
        hrow = ctk.CTkFrame(hleft, fg_color="transparent")
        hrow.pack(fill="x")
        ctk.CTkLabel(hrow, text="Engine scheduler", font=_font(10, True),
                     text_color=TEXT_MAIN).pack(side="left")
        self.live_badge = ctk.CTkLabel(hrow, text="IDLE", width=54, height=22,
                                       corner_radius=11, fg_color="#1d1726",
                                       text_color=TEXT_DIM, font=_font(7, True))
        self.live_badge.pack(side="left", padx=10)
        self.live_detail = ctk.CTkLabel(hleft, text="Not running. Engine priorities are untouched.",
                                        font=_font(8.5), text_color=TEXT_DIM, anchor="w")
        self.live_detail.pack(anchor="w", pady=(4, 10))
        self.btn_live = self._primary(hleft, "Start Live Boost", self.toggle_live,
                                      width=164, height=38)
        self.btn_live.pack(anchor="w")

        hright = ctk.CTkFrame(hero, fg_color="transparent")
        hright.pack(side="right", fill="y", padx=(10, 18), pady=14)
        self.opt_boost = ctk.BooleanVar(value=True)
        self.opt_lower = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(hright, variable=self.opt_boost,
                        text="High priority + no power throttling for the engine",
                        fg_color=ACCENT_DEEP, hover_color=ACCENT, corner_radius=5,
                        checkbox_width=18, checkbox_height=18, border_color="#4a3c58",
                        checkmark_color=DARK_TEXT, text_color=TEXT_MAIN,
                        font=_font(8.5)).pack(anchor="w", pady=(0, 8))
        ctk.CTkCheckBox(hright, variable=self.opt_lower,
                        text="Lower background apps above 8% CPU (restored on stop)",
                        fg_color=ACCENT_DEEP, hover_color=ACCENT, corner_radius=5,
                        checkbox_width=18, checkbox_height=18, border_color="#4a3c58",
                        checkmark_color=DARK_TEXT, text_color=TEXT_MAIN,
                        font=_font(8.5)).pack(anchor="w")

        strip = ctk.CTkFrame(frame, fg_color="transparent")
        strip.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        for i in range(4):
            strip.grid_columnconfigure(i, weight=1, uniform="l")
        self.live_tiles = {}
        for i, (key, title, icon) in enumerate((("cpu", "SYSTEM CPU", "cpu"),
                                                ("ram", "RAM", "memory"),
                                                ("eng", "ENGINE", "gamepad"),
                                                ("stalls", "STALLS / MIN", "bolt"))):
            tile = ctk.CTkFrame(strip, fg_color=CARD, corner_radius=14,
                                border_width=1, border_color=BORDER_SOFT)
            tile.grid(row=0, column=i, sticky="nsew",
                      padx=(0 if i == 0 else 5, 0 if i == 3 else 5))
            ctk.CTkLabel(tile, text="", image=icon_ctk(icon, 14, TEXT_DIM)).pack(
                anchor="w", padx=12, pady=(10, 0))
            val = ctk.CTkLabel(tile, text="--", font=_font(16, True, True),
                               text_color=TEXT_MAIN)
            val.pack(anchor="w", padx=12, pady=(1, 0))
            ctk.CTkLabel(tile, text=title, font=_font(7, True),
                         text_color=TEXT_FAINT).pack(anchor="w", padx=12, pady=(0, 10))
            self.live_tiles[key] = val

        graph = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                             border_width=1, border_color=BORDER)
        graph.grid(row=4, column=0, sticky="nsew")
        frame.grid_rowconfigure(4, weight=1)
        ghead = ctk.CTkFrame(graph, fg_color="transparent")
        ghead.pack(fill="x", padx=18, pady=(12, 0))
        ctk.CTkLabel(ghead, text="Smoothness Graph", font=_font(10, True),
                     text_color=TEXT_MAIN).pack(side="left")
        leg = ctk.CTkFrame(ghead, fg_color="transparent")
        leg.pack(side="right")
        ctk.CTkLabel(leg, text="●  System CPU", font=_font(7.5),
                     text_color=GRAPH_MAIN).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(leg, text="●  Engine", font=_font(7.5),
                     text_color=GRAPH_ENGINE).pack(side="left")
        self.live_canvas = tk.Canvas(graph, bg=CARD, highlightthickness=0, bd=0,
                                     width=600, height=180)
        self.live_canvas.pack(fill="both", expand=True, padx=16, pady=(4, 4))
        self.live_canvas.bind("<Configure>", lambda e: self._draw_live_graph())
        ctk.CTkLabel(graph, text="Stalls are 16 ms scheduling misses in the last minute. "
                                "Lowering background apps never closes them.",
                     font=_font(7.5), text_color=TEXT_FAINT, anchor="w").pack(
            fill="x", padx=18, pady=(0, 10))

    # ===================== LOG =====================
    def _build_log(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["log"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(frame, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ShinyLabel(head, "Activity Log", 16, CONTAINER, weight="bold").pack(side="left")
        self._ghost(head, "Clear", self._clear_log, width=76, height=32).pack(side="right")
        box = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                           border_width=1, border_color=BORDER)
        box.grid(row=1, column=0, sticky="nsew")
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.logbox = tk.Text(box, bg="#08060c", fg="#cfc4dc", insertbackground=TEXT_MAIN,
                              selectbackground="#3d2b51", selectforeground=TEXT_MAIN,
                              borderwidth=0, highlightthickness=0, font=_mono(8.5),
                              padx=16, pady=14, spacing1=2, spacing3=1, wrap="word")
        self.logbox.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=1)
        vsb = ctk.CTkScrollbar(box, command=self.logbox.yview, width=9,
                               fg_color="transparent", button_color="#2c2338",
                               button_hover_color="#433552")
        vsb.grid(row=0, column=1, sticky="ns", pady=8, padx=(0, 8))
        self.logbox.configure(yscrollcommand=vsb.set, state="disabled")

    def _clear_log(self):
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.configure(state="disabled")

    # ===================== SETTINGS =====================
    def _build_settings(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["settings"] = frame
        ShinyLabel(frame, "Settings", 16, CONTAINER, weight="bold").pack(anchor="w")
        ctk.CTkLabel(frame, text="Preferences are stored locally for this Windows user.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").pack(anchor="w",
                                                                         pady=(0, 12))
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x")
        rows = ctk.CTkFrame(card, fg_color="transparent")
        rows.pack(fill="x", padx=18, pady=16)
        r1 = ctk.CTkFrame(rows, fg_color="transparent")
        r1.pack(fill="x", pady=6)
        t1 = ctk.CTkFrame(r1, fg_color="transparent")
        t1.pack(side="left")
        ctk.CTkLabel(t1, text="Start Live Boost with the app", font=_font(9.5, True),
                     text_color=TEXT_MAIN).pack(anchor="w")
        ctk.CTkLabel(t1, text="Useful when you always launch GameLoop right after this tool.",
                     font=_font(8), text_color=TEXT_DIM).pack(anchor="w")
        ctk.CTkSwitch(r1, text="", variable=self.auto_boost_var,
                      command=self._save_auto_boost, width=44,
                      progress_color=ACCENT_DEEP, button_color=TEXT_MAIN,
                      button_hover_color="#ffffff").pack(side="right", pady=6)
        r2 = ctk.CTkFrame(rows, fg_color="transparent")
        r2.pack(fill="x", pady=(12, 6))
        self._ghost(r2, "Open data folder", self._open_data, width=140,
                    height=34).pack(side="left", padx=(0, 8))
        self._ghost(r2, "Undo every fix", self._undo_all, width=130,
                    height=34).pack(side="left")
        r3 = ctk.CTkFrame(rows, fg_color="transparent")
        r3.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(r3, text="", image=icon_ctk("send", 13, TEXT_DIM)).pack(side="left")
        ctk.CTkLabel(r3, text=f"  Designed & built by {DEV}", font=_font(8.5),
                     text_color=TEXT_MAIN).pack(side="left")
        lnk = ctk.CTkLabel(r3, text=TELEGRAM, font=_font(8.5), text_color=ACCENT,
                           cursor="hand2")
        lnk.pack(side="left", padx=(8, 0))
        lnk.bind("<Button-1>", self._open_telegram)
        ctk.CTkLabel(rows, text=f"Data folder:  {DATA_DIR}", font=_font(8),
                     text_color=TEXT_FAINT, anchor="w").pack(anchor="w", pady=(10, 0))
        ctk.CTkLabel(rows, text=f"{APP} v{VERSION}",
                     font=_font(8), text_color=TEXT_FAINT, anchor="w").pack(anchor="w")

    def _build_support(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["support"] = frame
        ShinyLabel(frame, "Support", 16, CONTAINER, weight="bold").pack(anchor="w")
        ctk.CTkLabel(frame, text="A quick reference for what this tool does — and does not do.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").pack(anchor="w",
                                                                         pady=(0, 12))
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x")
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=18)
        ctk.CTkLabel(inner, text="Safe by design", font=_font(10.5, True),
                     text_color=TEXT_MAIN, anchor="w").pack(anchor="w")
        ctk.CTkLabel(inner, text=(
            "This tool does not touch GameLoop files, inject into processes, or read game "
            "memory. Every change is a normal Windows setting — power plan, GPU preference, "
            "fullscreen-optimization flags — and is backed up so it can be undone.\n\n"
            "Live Boost temporarily raises the emulator engine priority and lowers busy "
            "background apps. Priorities are restored when you press Stop or close the app. "
            "Nothing is ever closed automatically."),
            font=_font(8.5), text_color=TEXT_DIM, justify="left", anchor="w",
            wraplength=760).pack(anchor="w", pady=(6, 14))
        btns = ctk.CTkFrame(inner, fg_color="transparent")
        btns.pack(fill="x")
        self._primary(btns, "Copy system info", self._copy_info, width=132,
                      height=34).pack(side="left", padx=(0, 8))
        self._ghost(btns, "Export report", self.export, width=122,
                    height=34).pack(side="left")
        foot = ctk.CTkFrame(inner, fg_color="transparent")
        foot.pack(fill="x", pady=(16, 0))
        ctk.CTkLabel(foot, text=f"GameLoop Render Smoother  ·  designed & built by {DEV}",
                     font=_font(8), text_color=TEXT_FAINT).pack(side="left")
        fl = ctk.CTkLabel(foot, text=TELEGRAM, font=_font(8),
                          text_color=TEXT_DIM, cursor="hand2")
        fl.pack(side="left", padx=(8, 0))
        fl.bind("<Button-1>", self._open_telegram)

    # ===================== ACTIONS / LIFECYCLE =====================
    def _initial(self):
        self._ui_ready = True
        self._draw_backdrop()
        # Spread image and chart work across several idle frames so the window
        # becomes interactive before the decorative canvases finish rendering.
        self.after_idle(self._draw_health)
        self.after(80, self._draw_reco)
        self.after(160, self._draw_chart)
        self.after(240, self._draw_live_graph)
        self.after(300, self._refresh_metrics)
        self.after(420, lambda: apply_window_chrome(self))

    def _admin(self):
        relaunch_as_admin()
        self._on_close()

    def log(self, m):
        try:
            self.logbox.configure(state="normal")
            self.logbox.insert("end", f"[{datetime.datetime.now():%H:%M:%S}] {m}\n")
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        except Exception:
            pass

    def run_diagnosis(self):
        if hasattr(self, "diag_status"):
            self.diag_status.configure(text="Scanning hardware, power and GameLoop...")
        threading.Thread(target=lambda: self.q.put(
            ("diag", diagnose(), find_gameloop())), daemon=True).start()

    def apply_selected(self, undo=False):
        keys = [k for k, v in self.fix_vars.items() if v.get()]
        if keys:
            self._run_fixes(keys, undo)

    def _run_fixes(self, keys, undo):
        if not keys:
            return
        if not undo and "hyperv" in keys and not messagebox.askyesno(
                APP, "Turning off the hypervisor breaks WSL2, Docker Desktop and Windows "
                     "Sandbox until you undo it, and needs a restart. Continue?"):
            keys = [k for k in keys if k != "hyperv"]
        exes = list(self.exes)

        def work():
            for k in keys:
                label, fn, _ = FIXES[k]
                try:
                    res = fn(exes, undo=undo)
                except Exception as e:  # noqa
                    res = f"error: {e}"
                self.q.put(("log", f"{'UNDO' if undo else 'FIX'} {label}: {res}"))
            self.q.put(("rescan",))

        threading.Thread(target=work, daemon=True).start()

    def add_exe(self):
        p = filedialog.askopenfilename(title="Select an executable",
                                       filetypes=[("Programs", "*.exe")])
        if p:
            p = os.path.normpath(p)
            if p not in self.exes:
                self.exes.append(p)
                self.exebox.insert("end", "   " + p)
                self._refresh_fix_count()

    def _refresh_fix_count(self):
        if hasattr(self, "fix_count"):
            n = len(self.exes)
            self.fix_count.configure(text=f"{n} exe{'s' if n != 1 else ''} targeted")

    def toggle_live(self):
        if self.booster and self.booster.is_alive():
            self.booster.stop_ev.set()
            self._boosting = False
            self._update_live_ui()
            self.log("Live Boost stopping...")
            return
        self.booster = Booster(self.q, {"boost": self.opt_boost.get(),
                                       "lower": self.opt_lower.get()})
        self.booster.start()
        self._boosting = True
        self._update_live_ui()

    def _auto_boost(self):
        if not (self.booster and self.booster.is_alive()):
            self.toggle_live()

    def _update_live_ui(self):
        if not hasattr(self, "btn_live"):
            return
        on = self._boosting
        self.btn_live.configure(
            text="Stop Live Boost" if on else "Start Live Boost",
            fg_color="#3a2430" if on else ACCENT,
            hover_color="#4a2c3a" if on else "#f7edff",
            text_color=DANGER if on else DARK_TEXT)
        self.live_badge.configure(
            text="ACTIVE" if on else "IDLE",
            fg_color="#14261f" if on else "#1d1726",
            text_color=SUCCESS if on else TEXT_DIM)

    def _refresh_live_tiles(self):
        labels = getattr(self, "live_tiles", {})
        if not labels:
            return
        s = self.live
        vals = {"cpu": f"{s['total']:.0f}%", "ram": f"{s['ram']:.0f}%",
                "eng": str(s["eng_n"]), "stalls": str(s["hitches"])}
        for k, v in vals.items():
            if k in labels:
                labels[k].configure(text=v)
        try:
            if self._boosting:
                self.live_detail.configure(
                    text=f"Boosted {s['boosted']} · lowered {s['lowered']} · "
                         f"{s['hitches']} stall(s) in the last minute.")
            else:
                self.live_detail.configure(
                    text="Not running. Engine priorities are untouched.")
        except Exception:
            pass

    def export(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt",
                                         initialfile="gameloop_report.txt")
        if not p:
            return
        lines = [f"{APP} {VERSION} report  {datetime.datetime.now():%Y-%m-%d %H:%M}", ""]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        lines += ["", "--- executables ---"] + list(self.exes)
        lines += ["", "--- log ---", self.logbox.get("1.0", "end")]
        Path(p).write_text("\n".join(lines), encoding="utf-8")
        self.log(f"report saved to {p}")

    def _open_data(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(DATA_DIR))
        except Exception as e:
            self.log(f"could not open data folder: {e}")

    def _open_telegram(self, _e=None):
        try:
            webbrowser.open(TELEGRAM_URL)
        except Exception as e:
            self.log(f"could not open Telegram: {e}")

    def _undo_all(self):
        if not messagebox.askyesno(APP, "Undo every fix this tool has ever applied?"):
            return
        self._run_fixes(list(FIXES), True)

    def _copy_info(self):
        lines = [f"{APP} {VERSION}", f"Windows build: {sys.getwindowsversion().build}",
                 f"Admin: {is_admin()}", f"Python: {sys.version.split()[0]}", ""]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        try:
            self.clipboard_clear()
            self.clipboard_append("\n".join(lines))
            self.log("system info copied to clipboard")
        except Exception as e:
            self.log(f"copy failed: {e}")

    def _save_auto_boost(self):
        self.settings["auto_boost"] = bool(self.auto_boost_var.get())
        _save_settings(self.settings)
        self.log(f"auto-start Live Boost {'enabled' if self.settings['auto_boost'] else 'disabled'}")

    def _on_close(self):
        self._closing = True
        self._stop.set()
        if self.booster and self.booster.is_alive():
            self.booster.stop_ev.set()
        try:
            self.destroy()
        except Exception:
            pass

    # ===================== QUEUE / LIVE SAMPLER =====================
    def _poll(self):
        if self._closing:
            return
        try:
            while True:
                m = self.q.get_nowait()
                kind = m[0]
                if kind == "log":
                    self.log(m[1])
                elif kind == "backdrop":
                    self._bg_rendering = False
                    _, width, height, img = m
                    current_size = (self.bg_canvas.winfo_width(), self.bg_canvas.winfo_height())
                    if current_size == (width, height):
                        self._bg_photo = ImageTk.PhotoImage(img)
                        self._bg_size = (width, height)
                        self.bg_canvas.delete("all")
                        self.bg_canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)
                    else:
                        self._bg_size = None
                        self._bg_job = self.after(50, self._draw_backdrop)
                elif kind == "backdrop_error":
                    self._bg_rendering = False
                elif kind == "diag":
                    self.findings, self.exes = m[1], m[2]
                    self._render_diagnosis()
                    self._refresh_checks()
                    self._refresh_health()
                    self._refresh_reco()
                    self._update_counts()
                    self.exebox.delete(0, "end")
                    for e in self.exes:
                        self.exebox.insert("end", "   " + e)
                    self._refresh_fix_count()
                    self.log("diagnosis complete")
                elif kind == "rescan":
                    self.run_diagnosis()
                elif kind in ("stats", "live"):
                    self._apply_stats(m[1])
        except queue.Empty:
            pass
        if self.booster and not self.booster.is_alive() and self._boosting:
            self._boosting = False
            self._update_live_ui()
        self.after(120, self._poll)

    def _apply_stats(self, s):
        self.live.update(s)
        if not self._seeded:
            self.hist_total.extend([s["total"]] * self.hist_total.maxlen)
            self.hist_eng.extend([s["eng_cpu"]] * self.hist_eng.maxlen)
            self._seeded = True
        else:
            self.hist_total.append(s["total"])
            self.hist_eng.append(s["eng_cpu"])
        self._refresh_metrics()
        self._refresh_live_tiles()
        try:
            if self.views["dashboard"].winfo_ismapped():
                self._draw_chart()
            if self.views["live"].winfo_ismapped():
                self._draw_live_graph()
        except Exception:
            pass

    def _sampler(self):
        try:
            psutil.cpu_percent(None)
        except Exception:
            pass
        while not self._stop.wait(1.0):
            if self._closing:
                return
            if self.booster and self.booster.is_alive():
                continue
            try:
                total = psutil.cpu_percent(None)
                vm = psutil.virtual_memory()
                cores = psutil.cpu_count() or 1
                eng_n = 0
                eng_cpu = 0.0
                eng_mem = 0
                for p in psutil.process_iter(["name"]):
                    try:
                        if (p.info["name"] or "").lower() in ENGINE_EXES:
                            eng_n += 1
                            eng_cpu += p.cpu_percent(None) / cores
                            eng_mem += p.memory_info().rss
                    except Exception:
                        pass
                self.q.put(("live", {
                    "total": total, "ram": vm.percent, "eng_cpu": eng_cpu,
                    "eng_n": eng_n, "eng_mem": eng_mem, "hitches": 0,
                    "worst": 0, "boosted": 0, "lowered": 0}))
            except Exception:
                pass


# --------------------------------------------------------------------------- misc helpers
def _finding_icon(title):
    t = title.lower()
    if "cpu" in t or "processor" in t:
        return "cpu"
    if "ram" in t or "memory" in t:
        return "memory"
    if "gpu" in t or "graphics" in t or "driver" in t:
        return "monitor"
    if "power" in t or "plan" in t:
        return "bolt"
    if "hypervisor" in t or "virtual" in t:
        return "shield"
    if "gameloop" in t:
        return "gamepad"
    if "fullscreen" in t:
        return "monitor"
    return "pulse"


def _load_settings():
    try:
        return json.loads((DATA_DIR / "settings.json").read_text())
    except Exception:
        return {}


def _save_settings(d):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "settings.json").write_text(json.dumps(d, indent=2))
    except Exception:
        pass

def main():
    if IS_WIN:
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "AlphaNemesis.GameLoopRenderSmoother"
            )
        except Exception:
            pass
    if psutil is None:
        root = ctk.CTk()
        root.withdraw()
        messagebox.showerror(APP, "The 'psutil' package is missing.\nRun:  pip install psutil")
        return
    App().mainloop()


if __name__ == "__main__":
    main()