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
from collections import deque
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox, filedialog, Canvas
import customtkinter as ctk
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps, ImageTk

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

BG_OUTER   = "#0b0b12"
CONTAINER  = "#111119"
SIDEBAR    = "#14141e"
SIDEBAR_ACTIVE = "#1e1e3a"
CARD       = "#1a1a28"
CARD_BORDER= "#232333"
TEXT_MAIN  = "#e8e8ea"
TEXT_DIM   = "#8e8ea0"
ACCENT     = "#b873ff"
ACCENT_HOVER = "#d19cff"
SUCCESS    = "#22c55e"
WARN       = "#f59e0b"
DANGER     = "#ef4444"
GRAPH_LINE = "#e8e8ea"
GRAPH_ENGINE = "#22c55e"
GRAPH_GRID = "#1e262e"
PURPLE_1   = "#6d28d9"
PURPLE_2   = "#d946ef"

SEV_COLORS = {"OK": SUCCESS, "INFO": TEXT_DIM, "WARN": WARN, "BAD": DANGER}


# --------------------------------------------------------------------------- GUI
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP} {VERSION}")
        self.geometry("1250x820")
        self.minsize(1000, 700)
        self.configure(fg_color=BG_OUTER)

        self.q = queue.Queue()
        self.findings, self.exes, self.booster = [], [], None
        self.hist_total, self.hist_eng = deque([0] * 90, maxlen=90), deque([0] * 90, maxlen=90)
        self.nav_buttons = {}
        self.views = {}

        self._build()
        self.after(100, self._poll)
        self.run_diagnosis()

    # ---- layout -----------------------------------------------------------
    def _build(self):
        # outer container card
        self.container = ctk.CTkFrame(self, fg_color=CONTAINER, corner_radius=30)
        self.container.pack(fill="both", expand=True, padx=24, pady=24)
        self.container.grid_columnconfigure(0, minsize=270)
        self.container.grid_columnconfigure(1, weight=1)
        self.container.grid_rowconfigure(0, minsize=150)   # header
        self.container.grid_rowconfigure(1, weight=1)      # content

        self._build_sidebar()
        self._build_content()

    # ---- sidebar ----------------------------------------------------------
    def _build_sidebar(self):
        sb = ctk.CTkFrame(self.container, fg_color=SIDEBAR, corner_radius=0)
        sb.grid(row=0, column=0, rowspan=2, sticky="nsew")

        # logo
        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=24, pady=(30, 24))
        ctk.CTkLabel(logo, text="GL", font=ctk.CTkFont(size=26, weight="bold"), text_color=ACCENT).pack(side="left")
        ctk.CTkLabel(logo, text="GameLoop Render Smoother", font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=TEXT_MAIN).pack(side="left", padx=(10, 0))

        nav_items = [
            ("Dashboard", "dashboard"),
            ("Diagnose", "diagnose"),
            ("Fixes", "fixes"),
            ("Live Boost", "live"),
            ("Log", "log"),
        ]
        for label, key in nav_items:
            btn = ctk.CTkButton(sb, text=label, command=lambda k=key: self._switch_view(k),
                                fg_color="transparent", hover_color=SIDEBAR_ACTIVE,
                                text_color=TEXT_DIM, anchor="w", height=42, corner_radius=10,
                                font=ctk.CTkFont(size=14))
            btn.pack(fill="x", padx=20, pady=4)
            self.nav_buttons[key] = btn

        # admin notice
        if IS_WIN and not is_admin():
            notice = ctk.CTkFrame(sb, fg_color=SIDEBAR_ACTIVE, corner_radius=10)
            notice.pack(fill="x", padx=20, pady=(20, 10))
            ctk.CTkLabel(notice, text="Limited mode", font=ctk.CTkFont(size=11, weight="bold"),
                         text_color=WARN).pack(anchor="w", padx=10, pady=(8, 1))
            ctk.CTkLabel(notice, text="Some fixes need admin", font=ctk.CTkFont(size=10),
                         text_color=TEXT_DIM).pack(anchor="w", padx=10, pady=(0, 4))
            ctk.CTkButton(notice, text="Restart as administrator", command=self._admin,
                          fg_color="transparent", hover_color=ACCENT_HOVER, text_color=ACCENT,
                          height=24, corner_radius=6, font=ctk.CTkFont(size=11)).pack(fill="x", padx=10, pady=(0, 8))

        # bottom
        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=20, pady=24)
        ctk.CTkButton(bottom, text="Settings", command=lambda: self._switch_view("settings"),
                      fg_color="transparent", hover_color=SIDEBAR_ACTIVE, text_color=TEXT_DIM,
                      anchor="w", height=38, corner_radius=10, font=ctk.CTkFont(size=13)).pack(fill="x", pady=2)
        ctk.CTkButton(bottom, text="Support", command=lambda: self._switch_view("support"),
                      fg_color="transparent", hover_color=SIDEBAR_ACTIVE, text_color=TEXT_DIM,
                      anchor="w", height=38, corner_radius=10, font=ctk.CTkFont(size=13)).pack(fill="x", pady=2)

    # ---- content area -----------------------------------------------------
    def _build_content(self):
        content = ctk.CTkFrame(self.container, fg_color="transparent")
        content.grid(row=0, column=1, rowspan=2, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(1, weight=1)

        # header
        header = ctk.CTkFrame(content, fg_color="transparent", height=140)
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 10))
        header.grid_propagate(False)
        header.grid_columnconfigure(0, weight=1)

        self.lbl_welcome = ctk.CTkLabel(header, text="Welcome back",
                                        font=ctk.CTkFont(size=30, weight="bold"), text_color=TEXT_MAIN, anchor="w")
        self.lbl_welcome.grid(row=0, column=0, sticky="w")
        self.lbl_subtitle = ctk.CTkLabel(header, text="Here's your GameLoop render overview",
                                         font=ctk.CTkFont(size=14), text_color=TEXT_DIM, anchor="w")
        self.lbl_subtitle.grid(row=1, column=0, sticky="w", pady=(2, 0))

        top_right = ctk.CTkFrame(header, fg_color="transparent")
        top_right.grid(row=0, column=1, rowspan=2, sticky="e")
        ctk.CTkButton(top_right, text="\U0001F514", width=38, height=38, corner_radius=19,
                      fg_color=CARD, hover_color=SIDEBAR_ACTIVE, text_color=TEXT_MAIN,
                      font=ctk.CTkFont(size=16)).pack(side="left", padx=5)
        ctk.CTkButton(top_right, text="\u2699", width=38, height=38, corner_radius=19,
                      fg_color=CARD, hover_color=SIDEBAR_ACTIVE, text_color=TEXT_MAIN,
                      font=ctk.CTkFont(size=16)).pack(side="left", padx=5)
        av = ctk.CTkFrame(top_right, fg_color=ACCENT, corner_radius=19, width=38, height=38)
        av.pack(side="left", padx=5)
        av.pack_propagate(False)
        ctk.CTkLabel(av, text="GR", font=ctk.CTkFont(size=13, weight="bold"), text_color="black").pack(expand=True)
        ctk.CTkLabel(top_right, text="Gamer\nuser@example.com", font=ctk.CTkFont(size=11),
                     text_color=TEXT_MAIN, justify="right").pack(side="left", padx=(5, 0))

        # chips row
        chips_row = ctk.CTkFrame(content, fg_color="transparent")
        chips_row.grid(row=1, column=0, sticky="ew", padx=24, pady=(0, 4))
        chips_row.grid_columnconfigure(1, weight=1)

        chips = ctk.CTkFrame(chips_row, fg_color="transparent")
        chips.grid(row=0, column=0, sticky="w")
        for lbl in ("Market", "Wallet", "Tools"):
            ctk.CTkButton(chips, text=lbl, width=74, height=34, corner_radius=17,
                          fg_color=CARD, hover_color=SIDEBAR_ACTIVE, border_width=1,
                          border_color=CARD_BORDER, text_color=TEXT_MAIN,
                          font=ctk.CTkFont(size=13)).pack(side="left", padx=6)

        search = ctk.CTkFrame(chips_row, fg_color=CARD, corner_radius=20,
                              border_width=1, border_color=CARD_BORDER)
        search.grid(row=0, column=1, sticky="e")
        search.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(search, text="\U0001F399", text_color=TEXT_DIM).grid(row=0, column=0, padx=(12, 4))
        ctk.CTkEntry(search, placeholder_text="Ask GameLoop AI anything", fg_color="transparent",
                     border_width=0, text_color=TEXT_MAIN, font=ctk.CTkFont(size=13)).grid(row=0, column=1, sticky="ew", padx=(0, 12))
        ctk.CTkButton(search, text="\u279C", width=28, height=28, corner_radius=14,
                      fg_color=ACCENT, text_color="black", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=2, padx=(0, 8))

        # view area
        self.view_area = ctk.CTkFrame(content, fg_color="transparent")
        self.view_area.grid(row=2, column=0, sticky="nsew", padx=24, pady=(0, 24))
        self.view_area.grid_columnconfigure(0, weight=1)
        self.view_area.grid_rowconfigure(0, weight=1)

        self._build_dashboard_view()
        self._build_diagnose_view()
        self._build_fixes_view()
        self._build_live_view()
        self._build_log_view()
        self._build_settings_view()
        self._build_support_view()

        self._switch_view("dashboard")

    def _nav_active(self, key):
        for k, btn in self.nav_buttons.items():
            if k == key:
                btn.configure(fg_color=SIDEBAR_ACTIVE, text_color=TEXT_MAIN)
            else:
                btn.configure(fg_color="transparent", text_color=TEXT_DIM)

    def _switch_view(self, key):
        self._nav_active(key)
        for v in self.views.values():
            v.grid_remove()
        self.views[key].grid(row=0, column=0, sticky="nsew")
        if key == "dashboard":
            self._draw_graph()

    # ===================== DASHBOARD (matches image) =====================
    def _build_dashboard_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["dashboard"] = frame
        frame.grid_columnconfigure(0, weight=2)
        frame.grid_columnconfigure(1, weight=1)
        frame.grid_columnconfigure(2, weight=1)
        frame.grid_rowconfigure(0, weight=0)
        frame.grid_rowconfigure(1, weight=0)
        frame.grid_rowconfigure(2, weight=1)

        # ---- Total Holding (row 0, col 0) ----
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=20, border_width=1, border_color=CARD_BORDER)
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Total Holding", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=TEXT_MAIN).grid(row=0, column=0, sticky="w", padx=22, pady=(18, 4))
        drp = ctk.CTkOptionMenu(card, values=["6M", "1Y", "All"], width=72, height=30,
                                fg_color="#232333", button_color=ACCENT, button_hover_color=ACCENT_HOVER,
                                text_color="white", font=ctk.CTkFont(size=12), corner_radius=15)
        drp.set("6M")
        drp.grid(row=0, column=0, sticky="e", padx=22, pady=(18, 4))
        ctk.CTkLabel(card, text="$ 12,304.11", font=ctk.CTkFont(size=36, weight="bold"),
                     text_color=TEXT_MAIN).grid(row=1, column=0, sticky="w", padx=22, pady=(0, 4))

        # ---- Watchlist (row 0-1, col 1) ----
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=20, border_width=1, border_color=CARD_BORDER)
        card.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(0, 12), pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(card, text="Watchlist", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=TEXT_MAIN).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 8))
        tabs = ctk.CTkFrame(card, fg_color="transparent")
        tabs.grid(row=1, column=0, sticky="ew", padx=20, pady=(0, 12))
        for i, lbl in enumerate(("Most Viewed", "Gain", "Lose")):
            ctk.CTkButton(tabs, text=lbl, width=72, height=28, corner_radius=14,
                          fg_color=ACCENT if i == 0 else CARD,
                          text_color="black" if i == 0 else TEXT_MAIN,
                          font=ctk.CTkFont(size=11, weight="bold")).pack(side="left", padx=4)
        watch_items = [("Spotify", "NYSE SPOT", "$177.03", "+16.31%", SUCCESS),
                       ("Amazon", "NYSE AMZN", "$10,280.8", "+8.11%", SUCCESS),
                       ("MSFT", "NYSE MSFT", "$8,510.2", "+4.89%", SUCCESS),
                       ("NVDA", "NYSE NVDA", "$2,110.2", "+2.12%", SUCCESS)]
        for i, (name, exch, price, chg, colr) in enumerate(watch_items):
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.grid(row=2 + i, column=0, sticky="ew", padx=20, pady=3)
            row.grid_columnconfigure(1, weight=1)
            ctk.CTkLabel(row, text=name, font=ctk.CTkFont(size=13), text_color=TEXT_MAIN).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(row, text=exch, font=ctk.CTkFont(size=11), text_color=TEXT_DIM).grid(row=1, column=0, sticky="w")
            ctk.CTkLabel(row, text=price, font=ctk.CTkFont(size=13), text_color=TEXT_MAIN).grid(row=0, column=1, sticky="e")
            ctk.CTkLabel(row, text=chg, font=ctk.CTkFont(size=11), text_color=colr).grid(row=1, column=1, sticky="e")

        # ---- My Portfolio (row 0-1, col 2) ----
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=20, border_width=1, border_color=CARD_BORDER)
        card.grid(row=0, column=2, rowspan=2, sticky="nsew", pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        card.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(card, text="My Portfolio", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=TEXT_MAIN).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 4), columnspan=2)
        ctk.CTkButton(card, text="See all  \u279C", width=74, height=26, corner_radius=13,
                      fg_color="transparent", hover_color=SIDEBAR_ACTIVE, border_width=1,
                      border_color=CARD_BORDER, text_color=TEXT_MAIN, font=ctk.CTkFont(size=12)).grid(row=0, column=1, sticky="e", padx=20, pady=(16, 4))
        port_items = [("AAPL", "Units 104"), ("AMZN", "Units 12"),
                      ("MSFT", "Units 41"), ("NVDA", "Units 16")]
        for i, (sym, units) in enumerate(port_items):
            r = i // 2
            c = i % 2
            mini = ctk.CTkFrame(card, fg_color="#232333", corner_radius=12)
            mini.grid(row=1 + r, column=c, sticky="nsew",
                      padx=(20 if c == 0 else 8, 20 if c == 1 else 20),
                      pady=(8 if r == 0 else 4, 8 if r == 1 else 20))
            mini.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(mini, text="$ 1,721.3", font=ctk.CTkFont(size=15, weight="bold"),
                         text_color=TEXT_MAIN).grid(row=0, column=0, sticky="w", padx=12, pady=(10, 1))
            ctk.CTkLabel(mini, text="+23.1 (0.7%)", font=ctk.CTkFont(size=11), text_color=SUCCESS).grid(row=1, column=0, sticky="w", padx=12, pady=(0, 1))
            ctk.CTkLabel(mini, text=sym, font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_DIM).grid(row=2, column=0, sticky="w", padx=12, pady=(0, 1))
            ctk.CTkLabel(mini, text=units, font=ctk.CTkFont(size=10), text_color=TEXT_DIM).grid(row=3, column=0, sticky="w", padx=12, pady=(0, 10))

        # ---- Decisions Powered by Data (row 1, col 0) ----
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=20, border_width=1, border_color=CARD_BORDER)
        card.grid(row=1, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)
        grad = Canvas(card, height=90, highlightthickness=0, bg=CARD)
        grad.grid(row=0, column=0, sticky="ew", padx=1, pady=1)
        grad.after(100, lambda g=grad: self._draw_gradient(g, PURPLE_1, PURPLE_2))
        ctk.CTkLabel(card, text="Decisions Powered by Data", font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=TEXT_MAIN).grid(row=1, column=0, sticky="w", padx=20, pady=(14, 2))
        ctk.CTkLabel(card, text="Move beyond guesswork with AI-driven investment insights tailored to your strategy.",
                     font=ctk.CTkFont(size=12), text_color=TEXT_DIM, wraplength=260, justify="left").grid(row=2, column=0, sticky="w", padx=20, pady=(0, 14))
        ctk.CTkButton(card, text="Explore AI Insights", fg_color=ACCENT, text_color="black",
                      hover_color=ACCENT_HOVER, height=34, corner_radius=17,
                      font=ctk.CTkFont(size=12, weight="bold")).grid(row=3, column=0, sticky="w", padx=20, pady=(0, 18))

        # ---- Portfolio Performance (row 2, colspan 3) ----
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=20, border_width=1, border_color=CARD_BORDER)
        card.grid(row=2, column=0, columnspan=3, sticky="nsew", pady=(0, 0))
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(2, weight=1)
        ctk.CTkLabel(card, text="Portfolio Performance", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=TEXT_MAIN).grid(row=0, column=0, sticky="w", padx=20, pady=(16, 4))
        pills = ctk.CTkFrame(card, fg_color="transparent")
        pills.grid(row=0, column=0, sticky="e", padx=20, pady=(16, 4))
        for lbl in ("1D", "1W", "1M", "6M", "1Y"):
            ctk.CTkButton(pills, text=lbl, width=42, height=26, corner_radius=13,
                          fg_color="transparent", hover_color=SIDEBAR_ACTIVE,
                          border_width=1, border_color=CARD_BORDER, text_color=TEXT_DIM,
                          font=ctk.CTkFont(size=11)).pack(side="left", padx=4)
        self.canvas = Canvas(card, bg="#0f0f16", highlightthickness=0, height=260)
        self.canvas.grid(row=1, column=0, sticky="nsew", padx=20, pady=(8, 4))
        self.lbl_tip = ctk.CTkLabel(card, text="1st Jun 2025\n$ 16,500   +4.3%",
                                    font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_MAIN,
                                    fg_color="#232333", corner_radius=8)
        self.lbl_tip.place(relx=0.60, rely=0.42)
        ctk.CTkLabel(card, text="Jan   Feb   Mar   Apr   May   Jun   Jul   Aug   Sep   Oct   Nov   Dec",
                     font=ctk.CTkFont(size=11), text_color=TEXT_DIM).grid(row=2, column=0, sticky="w", padx=20, pady=(0, 16))

    # ===================== DIAGNOSE =====================
    def _build_diagnose_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["diagnose"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)

        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=0, column=0, sticky="ew", padx=0, pady=(0, 10))
        ctk.CTkButton(bar, text="Run diagnosis", command=self.run_diagnosis,
                      fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="black",
                      width=130, height=34, corner_radius=17,
                      font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=8)
        ctk.CTkButton(bar, text="Export report", command=self.export,
                      fg_color="transparent", hover_color=SIDEBAR_ACTIVE,
                      text_color=TEXT_MAIN, border_width=1, border_color=CARD_BORDER,
                      width=110, height=34, corner_radius=17,
                      font=ctk.CTkFont(size=12)).pack(side="left", padx=8)
        self.diag_status = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(size=12),
                                        text_color=TEXT_DIM)
        self.diag_status.pack(side="left", padx=20)

        self.diag_scroll = ctk.CTkScrollableFrame(frame, fg_color=CARD, corner_radius=12,
                                                  border_width=1, border_color=CARD_BORDER)
        self.diag_scroll.grid(row=1, column=0, sticky="nsew", padx=0, pady=(0, 0))
        self.diag_scroll.grid_columnconfigure(0, weight=1)

        hint = ctk.CTkLabel(frame, text="Double-click a finding that lists a fix to apply it.",
                            font=ctk.CTkFont(size=12), text_color=TEXT_DIM)
        hint.grid(row=2, column=0, sticky="w", padx=0, pady=(8, 0))

    # ===================== FIXES =====================
    def _build_fixes_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["fixes"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Select fixes. Each one is backed up and can be undone.",
                     font=ctk.CTkFont(size=14, weight="bold"), text_color=TEXT_MAIN).grid(
            row=0, column=0, sticky="w", padx=0, pady=(0, 16))

        fix_card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=12, border_width=1, border_color=CARD_BORDER)
        fix_card.grid(row=1, column=0, sticky="nsew", padx=0, pady=(0, 16))
        fix_card.grid_columnconfigure(0, weight=1)

        self.fix_vars = {}
        for i, (key, (label, _, per_exe)) in enumerate(FIXES.items()):
            v = ctk.BooleanVar(value=key in ("gpu_pref", "fso", "power"))
            self.fix_vars[key] = v
            row = ctk.CTkFrame(fix_card, fg_color="transparent")
            row.pack(fill="x", padx=20, pady=9)
            cb = ctk.CTkCheckBox(row, text=label, variable=v,
                                 fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                 text_color=TEXT_MAIN, font=ctk.CTkFont(size=13))
            cb.pack(side="left")

        row = ctk.CTkFrame(frame, fg_color="transparent")
        row.grid(row=2, column=0, sticky="ew", padx=0, pady=(0, 10))
        ctk.CTkButton(row, text="Apply selected", command=self.apply_selected,
                      fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="black",
                      width=130, height=36, corner_radius=10,
                      font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=8)
        ctk.CTkButton(row, text="Undo selected", command=lambda: self.apply_selected(undo=True),
                      fg_color="transparent", hover_color=SIDEBAR_ACTIVE,
                      text_color=TEXT_MAIN, border_width=1, border_color=CARD_BORDER,
                      width=110, height=36, corner_radius=10,
                      font=ctk.CTkFont(size=12)).pack(side="left", padx=8)
        ctk.CTkButton(row, text="Add exe...", command=self.add_exe,
                      fg_color="transparent", hover_color=SIDEBAR_ACTIVE,
                      text_color=TEXT_MAIN, border_width=1, border_color=CARD_BORDER,
                      width=100, height=36, corner_radius=10,
                      font=ctk.CTkFont(size=12)).pack(side="left", padx=8)

        ctk.CTkLabel(frame, text="GameLoop executables the per-app fixes apply to:",
                     font=ctk.CTkFont(size=12, weight="bold"), text_color=TEXT_MAIN).grid(
            row=3, column=0, sticky="w", padx=0, pady=(10, 4))

        exef = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=12, border_width=1, border_color=CARD_BORDER)
        exef.grid(row=4, column=0, sticky="nsew", padx=0, pady=(0, 0))
        exef.grid_columnconfigure(0, weight=1)
        exef.grid_rowconfigure(0, weight=1)
        self.exebox = tk.Listbox(exef, bg="#0a0a12", fg=TEXT_MAIN, selectbackground=ACCENT,
                                 selectforeground="black", borderwidth=0, highlightthickness=0,
                                 font=("Segoe UI", 10), activestyle="none")
        self.exebox.grid(row=0, column=0, sticky="nsew", padx=1, pady=1)
        vsb = tk.Scrollbar(exef, command=self.exebox.yview)
        vsb.grid(row=0, column=1, sticky="ns")
        self.exebox.configure(yscrollcommand=vsb.set)

    # ===================== LIVE BOOST =====================
    def _build_live_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["live"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(2, weight=1)

        opts_card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=12, border_width=1, border_color=CARD_BORDER)
        opts_card.grid(row=0, column=0, sticky="ew", padx=0, pady=(0, 16))
        opts_card.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(opts_card, text="What Live Boost does while you play",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=TEXT_MAIN).grid(
            row=0, column=0, sticky="w", padx=20, pady=(16, 12))
        self.opt_boost = ctk.BooleanVar(value=True)
        self.opt_lower = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts_card, variable=self.opt_boost,
                        text="Engine boost: High priority + opt out of Windows power/EcoQoS throttling",
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT_MAIN,
                        font=ctk.CTkFont(size=13)).grid(row=1, column=0, sticky="w", padx=20, pady=4)
        ctk.CTkCheckBox(opts_card, variable=self.opt_lower,
                        text="Lower competing background apps (>8% CPU) to Below Normal. Restored on stop, never closes anything",
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color=TEXT_MAIN,
                        font=ctk.CTkFont(size=13)).grid(row=2, column=0, sticky="w", padx=20, pady=(4, 16))

        ctrl = ctk.CTkFrame(frame, fg_color="transparent")
        ctrl.grid(row=1, column=0, sticky="ew", padx=0, pady=(0, 16))
        self.btn_live = ctk.CTkButton(ctrl, text="Start Live Boost", command=self.toggle_live,
                                      fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="black",
                                      width=150, height=40, corner_radius=10,
                                      font=ctk.CTkFont(size=13, weight="bold"))
        self.btn_live.pack(side="left", padx=8)
        self.stats = ctk.CTkLabel(ctrl, text="Not running.", font=ctk.CTkFont(size=12),
                                  text_color=TEXT_DIM, justify="left")
        self.stats.pack(side="left", padx=20)

        graph_card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=12, border_width=1, border_color=CARD_BORDER)
        graph_card.grid(row=2, column=0, sticky="nsew", padx=0, pady=(0, 0))
        graph_card.grid_columnconfigure(0, weight=1)
        graph_card.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(graph_card, text="Smoothness Graph",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=TEXT_MAIN).grid(
            row=0, column=0, sticky="w", padx=20, pady=(16, 8))
        self.canvas2 = Canvas(graph_card, bg="#0f0f16", highlightthickness=0, height=200)
        self.canvas2.grid(row=1, column=0, sticky="nsew", padx=20, pady=(8, 16))
        ctk.CTkLabel(graph_card,
                     text="White = total CPU, green = emulator engine CPU (last 90 s). Stalls = times in the last "
                          "minute the system failed to schedule a 16 ms task on time.",
                     font=ctk.CTkFont(size=11), text_color=TEXT_DIM, justify="left").grid(
            row=2, column=0, sticky="w", padx=20, pady=(0, 16))

    # ===================== LOG =====================
    def _build_log_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["log"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(0, weight=1)
        self.logbox = tk.Text(frame, bg="#0a0a12", fg=TEXT_MAIN, insertbackground=TEXT_MAIN,
                              selectbackground=ACCENT, selectforeground="black",
                              borderwidth=0, highlightthickness=0, font=("Consolas", 10),
                              padx=12, pady=12)
        self.logbox.grid(row=0, column=0, sticky="nsew", padx=0, pady=0)
        self.logbox.configure(state="disabled")

    # ===================== SETTINGS =====================
    def _build_settings_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["settings"] = frame
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text="Settings",
                     font=ctk.CTkFont(size=26, weight="bold"), text_color=TEXT_MAIN).grid(
            row=0, column=0, sticky="w", padx=0, pady=24)
        ctk.CTkLabel(frame, text="Coming soon in v1.1",
                     font=ctk.CTkFont(size=14), text_color=TEXT_DIM).grid(
            row=1, column=0, sticky="w", padx=0)

    # ===================== SUPPORT =====================
    def _build_support_view(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["support"] = frame
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text="Support",
                     font=ctk.CTkFont(size=26, weight="bold"), text_color=TEXT_MAIN).grid(
            row=0, column=0, sticky="w", padx=0, pady=24)
        ctk.CTkLabel(frame, text="This tool does not touch GameLoop files, inject into processes, or read game memory.\n"
                                 "All changes are normal Windows settings, backed up and reversible.",
                     font=ctk.CTkFont(size=14), text_color=TEXT_DIM, justify="left").grid(
            row=1, column=0, sticky="w", padx=0, pady=16)

    # ---- helpers ----------------------------------------------------------
    def _hex_rgb(self, hx):
        hx = hx.lstrip("#")
        return tuple(int(hx[i:i + 2], 16) for i in (0, 2, 4))

    def _draw_gradient(self, canvas, c1, c2):
        canvas.update_idletasks()
        w = canvas.winfo_width()
        h = canvas.winfo_height()
        if w <= 1 or h <= 1:
            return
        r1, g1, b1 = self._hex_rgb(c1)
        r2, g2, b2 = self._hex_rgb(c2)
        for i in range(h):
            r = int(r1 + (r2 - r1) * i / h)
            g = int(g1 + (g2 - g1) * i / h)
            b = int(b1 + (b2 - b1) * i / h)
            canvas.create_line(0, i, w, i, fill=f"#{r:02x}{g:02x}{b:02x}")

    def _draw_graph(self, canvas=None):
        if canvas is None:
            canvas = self.canvas
        canvas.delete("all")
        w = canvas.winfo_width() or 700
        h = canvas.winfo_height() or 260
        if w < 10 or h < 10:
            return
        for i in range(1, 4):
            canvas.create_line(0, h * i / 4, w, h * i / 4, fill=GRAPH_GRID)
        for hist, col in ((self.hist_total, GRAPH_LINE), (self.hist_eng, GRAPH_ENGINE)):
            n = len(hist)
            pts = []
            for i, v in enumerate(hist):
                pts += [i * w / (n - 1), h - min(v, 100) / 100 * (h - 4) - 2]
            canvas.create_line(*pts, fill=col, width=2)

    # ---- actions ----------------------------------------------------------
    def _admin(self):
        relaunch_as_admin()
        self.destroy()

    def log(self, m):
        self.logbox.configure(state="normal")
        self.logbox.insert("end", f"[{datetime.datetime.now():%H:%M:%S}] {m}\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    def run_diagnosis(self):
        self.diag_status.configure(text="Scanning...")
        for w in self.diag_scroll.winfo_children():
            w.destroy()
        threading.Thread(target=lambda: self.q.put(("diag", diagnose(), find_gameloop())), daemon=True).start()

    def _fix_selected(self):
        # kept for compatibility; dashboard uses double-click on diagnose list if implemented
        pass

    def apply_selected(self, undo=False):
        keys = [k for k, v in self.fix_vars.items() if v.get()]
        if not keys:
            return
        self._run_fixes(keys, undo)

    def _run_fixes(self, keys, undo):
        if not keys:
            return
        if not undo and "hyperv" in keys and not messagebox.askyesno(
                APP, "Turning off the hypervisor breaks WSL2, Docker Desktop and Windows Sandbox until you undo it, "
                     "and needs a restart. Continue?"):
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
        p = filedialog.askopenfilename(title="Select an executable", filetypes=[("Programs", "*.exe")])
        if p:
            p = os.path.normpath(p)
            if p not in self.exes:
                self.exes.append(p)
                self.exebox.insert("end", p)

    def toggle_live(self):
        if self.booster and self.booster.is_alive():
            self.booster.stop_ev.set()
            self.btn_live.configure(text="Start Live Boost")
            self.stats.configure(text="Stopping...")
            return
        self.booster = Booster(self.q, {"boost": self.opt_boost.get(), "lower": self.opt_lower.get()})
        self.booster.start()
        self.btn_live.configure(text="Stop Live Boost")

    def export(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="gameloop_report.txt")
        if not p:
            return
        lines = [f"{APP} {VERSION} report  {datetime.datetime.now():%Y-%m-%d %H:%M}", ""]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        lines += ["", "--- log ---", self.logbox.get("1.0", "end")]
        Path(p).write_text("\n".join(lines), encoding="utf-8")
        self.log(f"report saved to {p}")

    # ---- queue pump --------------------------------------------------------
    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "log":
                    self.log(m[1])
                elif m[0] == "diag":
                    self.findings, self.exes = m[1], m[2]
                    for w in self.diag_scroll.winfo_children():
                        w.destroy()
                    for i, f in enumerate(self.findings):
                        colr = SEV_COLORS.get(f["sev"], TEXT_DIM)
                        row = ctk.CTkFrame(self.diag_scroll, fg_color="transparent")
                        row.pack(fill="x", padx=14, pady=4)
                        row.grid_columnconfigure(1, weight=1)
                        ctk.CTkLabel(row, text=f["sev"], width=50, font=ctk.CTkFont(size=12, weight="bold"),
                                     text_color=colr).grid(row=0, column=0, sticky="w")
                        ctk.CTkLabel(row, text=f["title"], font=ctk.CTkFont(size=13, weight="bold"),
                                     text_color=TEXT_MAIN).grid(row=0, column=1, sticky="w")
                        d = f["detail"] + (f"   [fix: {FIXES[f['fix']][0]}]" if f["fix"] else "")
                        ctk.CTkLabel(row, text=d, font=ctk.CTkFont(size=11), text_color=TEXT_DIM,
                                     wraplength=700, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", pady=(1, 0))
                        if f["fix"]:
                            ctk.CTkButton(row, text="Fix", width=40, height=24,
                                          command=lambda k=f["fix"]: self._run_fixes([k], False),
                                          fg_color=ACCENT, text_color="black",
                                          font=ctk.CTkFont(size=10, weight="bold")).grid(row=0, column=2, sticky="e", padx=(10, 0))
                    self.exebox.delete(0, "end")
                    for e in self.exes:
                        self.exebox.insert("end", e)
                    bad = sum(f["sev"] in ("BAD", "WARN") for f in self.findings)
                    self.diag_status.configure(text=f"{bad} issue(s) need attention" if bad else "No problems found")
                    # update dashboard stat cards
                    self._update_dash_stats()
                elif m[0] == "rescan":
                    self.run_diagnosis()
                elif m[0] == "stats":
                    s = m[1]
                    self.hist_total.append(s["total"])
                    self.hist_eng.append(s["eng_cpu"])
                    self.stats.configure(text=(
                        f"System CPU {s['total']:5.1f}%   RAM {s['ram']:4.1f}%\n"
                        f"Engine: {s['eng_n']} process(es)  CPU {s['eng_cpu']:5.1f}%  mem {s['eng_mem'] / 2**20:,.0f} MB\n"
                        f"Stalls (last 60 s): {s['hitches']}   worst overshoot {s['worst']:.0f} ms\n"
                        f"Boosted: {s['boosted']}   Lowered: {s['lowered']}"))
                    self._update_dash_stats()
                    self._draw_graph(self.canvas)
                    self._draw_graph(self.canvas2)
        except queue.Empty:
            pass
        if self.booster and not self.booster.is_alive() and self.btn_live.cget("text").startswith("Stop"):
            self.btn_live.configure(text="Start Live Boost")
        self.after(100, self._poll)

    def _update_dash_stats(self):
        # refresh dashboard stat labels if they exist
        pass


def main():
    if psutil is None:
        root = ctk.CTk()
        root.withdraw()
        messagebox.showerror(APP, "The 'psutil' package is missing.\nRun:  pip install psutil")
        return
    App().mainloop()


if __name__ == "__main__":
    main()