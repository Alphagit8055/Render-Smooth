"""
Render Smooth  v2.0
Windows desktop tool that diagnoses and fixes the things that break emulator
rendering, and runs a Live Boost that keeps the emulator processes scheduled
smoothly while you play.

Supported emulators: GameLoop (Tencent) and MuMu Player (NetEase) - the older
Nemu-core builds (MuMu v4 / Chinese builds), MuMu 12 (v5.x builds) and MuMu 6.0,
plus any custom process names you add.

It does NOT inject into processes, hook rendering, or touch emulator files.
Every change is a normal Windows setting, backed up, and undoable.

Requires: Windows 10/11, Python 3.9+, psutil   (pip install psutil)
Run as administrator for the hypervisor and power-plan fixes.
Logo: put assets/logo.png (header + window icon) and assets/logo.ico (exe icon)
next to this file.
"""
import ctypes
import datetime
import json
import os
import queue
import re
import subprocess
import sys
import threading
import time
from collections import deque
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

try:
    import psutil
except ImportError:  # handled in main()
    psutil = None

IS_WIN = sys.platform == "win32"
if IS_WIN:
    import winreg
    HKCU, HKLM = winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE

APP = "Render Smooth"
VERSION = "2.0"
APPDATA = Path(os.environ.get("APPDATA", str(Path.home())))
DATA_DIR = APPDATA / "RenderSmooth"
BACKUP = DATA_DIR / "backup.json"
CONFIG = DATA_DIR / "config.json"
OLD_BACKUP = APPDATA / "GLRenderSmoother" / "backup.json"  # from the previous app name

# --------------------------------------------------------------------------- emulator profiles
# engine = processes that run/render the Android VM or its window (boosted)
# ui     = launchers/helpers/services (recognised, never boosted, never lowered)
# The *_rx patterns catch other builds so MuMu v4 / v5 / v6 work without a code change.
PROFILES = {
    "GameLoop": {
        "engine": {"aow_exe.exe", "androidemulatorex.exe", "androidemulatoren.exe", "androidemulator.exe"},
        "ui": {"gameloop.exe", "appmarket.exe", "gameloader.exe"},
        "engine_rx": [],
        "ui_rx": [],
        "fix_ui": True,  # per-app fixes also apply to launcher exes
        "dir_globs": ["TxGameAssistant", "Tencent/TxGameAssistant", "GameLoop"],
        "uninstall_kw": ("gameloop", "tencent gaming buddy"),
    },
    "MuMu Player": {
        "engine": {"mumuvmmheadless.exe", "nemuheadless.exe", "mumuplayer.exe", "nemuplayer.exe",
                   "mumunxdevice.exe", "mumunxmain.exe"},
        "ui": {"mumuvmmsvc.exe", "nemusvc.exe", "mumuplayerservice.exe", "mumuplayerupdater.exe",
               "mumumanager.exe", "mumumultiplayer.exe", "nemumultiplayer.exe", "mumudownloader.exe",
               "nemu-downloader.exe", "colaboxchecker.exe", "hypervtool.exe", "rendererdetector.exe",
               "adb_server.exe", "adb.exe"},
        "engine_rx": [re.compile(r"^(mumu|nemu)(?!.*(svc|service|updater|download|install|checker|manager))"
                                 r"\w*(headless|vmm|nxdevice|nxmain|player)\w*\.exe$")],
        "ui_rx": [re.compile(r"^(mumu|nemu)[\w\-]*\.exe$")],
        "fix_ui": False,
        "dir_globs": ["Netease/MuMu*", "Netease/*MuMu*", "MuMu*", "MuMu/emulator/*", "Netease/MuMuPlayer*"],
        "uninstall_kw": ("mumu", "nemu"),
    },
}

PROTECTED_HINTS = ("tersafe", "tprt", "tenprotect", "anticheat", "aceservice", "ace-", "tgpa", "msmpeng", "defender")
PROTECTED = {"system", "system idle process", "registry", "explorer.exe", "dwm.exe", "csrss.exe",
             "winlogon.exe", "audiodg.exe", "svchost.exe", "lsass.exe", "services.exe", "wininit.exe",
             "taskmgr.exe", "python.exe", "pythonw.exe", "rendersmooth.exe", "obs64.exe", "obs32.exe"}
HIGH_PERF_GUID = "8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c"


def classify(name, extra=()):
    """Return (profile, role) for a process name, or None. role is 'engine' or 'ui'."""
    n = name.lower()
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
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    return base / "assets" / name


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
        try:  # carry over backups made by the old "GameLoop Render Smoother"
            return json.loads(OLD_BACKUP.read_text())
        except Exception:
            return {}


def save_backup(d):
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    BACKUP.write_text(json.dumps(d, indent=2))


def load_config():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


def save_config(d):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG.write_text(json.dumps(d, indent=2))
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
            for hive, key in ((HKLM, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                              (HKLM, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                              (HKCU, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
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
                    dn[:] = []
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


# --------------------------------------------------------------------------- diagnosis
def diagnose():
    F = []

    def add(sev, title, detail, fix=""):
        F.append({"sev": sev, "title": title, "detail": detail, "fix": fix})

    if not IS_WIN:
        add("BAD", "Unsupported OS", "This tool only works on Windows 10/11.")
        return F, {}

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
                "Hyper-V / Virtual Machine Platform / Sandbox / VBS owns virtualization, so emulators run nested and "
                "slower, and often show black screens, hangs or 'virtualization not enabled' errors (MuMu documents "
                "this conflict too).", "hyperv")
        elif virt != "True":
            add("BAD", "CPU virtualization looks disabled",
                "Enable Intel VT-x / AMD SVM in the BIOS. This cannot be changed from Windows.")
        else:
            add("OK", "CPU virtualization", "Enabled and not blocked by the Windows hypervisor.")
    else:
        add("WARN", "Hardware query failed", out[:200])

    mi = reg_get(HKLM, r"SYSTEM\CurrentControlSet\Control\DeviceGuard\Scenarios\HypervisorEnforcedCodeIntegrity", "Enabled")
    if mi == 1:
        add("WARN", "Memory Integrity (Core Isolation) is on",
            "It runs on the hypervisor and can hurt emulator speed. Manual: Windows Security > Device security > "
            "Core isolation. Turning it off lowers protection, so it is your call.")

    rc, out = ps("Get-CimInstance Win32_VideoController | ForEach-Object { '{0}|{1}|{2}' -f $_.Name,$_.DriverVersion,"
                 "$(if($_.DriverDate){$_.DriverDate.ToString('yyyy-MM-dd')}) }")
    gpus = []
    for line in out.splitlines():
        p = line.split("|")
        if len(p) == 3:
            gpus.append(p)
            sev, extra = "INFO", ""
            try:
                age = (datetime.date.today() - datetime.datetime.strptime(p[2].strip(), "%Y-%m-%d").date()).days
                if age > 365 and not any(x in p[0].lower() for x in ("microsoft", "basic", "virtual")):
                    sev, extra = "WARN", f"  - driver is {age // 30} months old, install a clean current one"
            except ValueError:
                pass
            add(sev, "GPU", f"{p[0]}  driver {p[1]} ({p[2]}){extra}")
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

    emus = find_emulators()
    all_exes = []
    for prof, exes in emus.items():
        if not exes:
            add("INFO", f"{prof}", "not found (start it once, or use 'Add exe...' on the Fixes tab)")
            continue
        all_exes += exes
        detail = f"{len(exes)} executable(s) found"
        if prof == "MuMu Player":
            detail += "  |  " + mumu_core_label(exes)
            main = next((e for e in exes if Path(e).name.lower() in ("mumuplayer.exe", "nemuplayer.exe")), exes[0])
            rc, ver = ps(f"(Get-Item -LiteralPath '{main}').VersionInfo.ProductVersion")
            if rc == 0 and ver:
                detail += f"  |  version {ver}"
        add("OK", prof, detail)
    if all_exes:
        key = r"Software\Microsoft\DirectX\UserGpuPreferences"
        missing = [e for e in all_exes if "GpuPreference=2" not in str(reg_get(HKCU, key, e) or "")]
        if missing:
            add("WARN" if hybrid else "INFO", "GPU assignment",
                ("Hybrid graphics detected and " if hybrid else "") +
                f"{len(missing)} emulator exe(s) not forced to the high-performance GPU.", "gpu_pref")
        else:
            add("OK", "GPU assignment", "Emulators are set to the high-performance GPU.")
        lk = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers"
        nofso = [e for e in all_exes if "DISABLEDXMAXIMIZEDWINDOWEDMODE" not in str(reg_get(HKCU, lk, e) or "")]
        if nofso:
            add("INFO", "Fullscreen optimizations",
                "Still enabled for emulator exes; disabling can remove window-mode frame pacing hiccups.", "fso")
        else:
            add("OK", "Fullscreen optimizations", "Disabled for emulator exes.")
    if emus.get("MuMu Player"):
        add("INFO", "MuMu in-app settings",
            "MuMu's renderer (DirectX vs Vulkan), CPU/RAM allocation and FPS cap are set inside MuMu's own settings. "
            "Test both renderer options once the fixes above are applied.")

    if psutil:
        counts = {}
        for p in psutil.process_iter(["name"]):
            c = classify(p.info["name"] or "")
            if c and c[1] == "engine":
                counts[c[0]] = counts.get(c[0], 0) + 1
        add("INFO", "Engine processes running",
            ", ".join(f"{k}: {v}" for k, v in counts.items()) if counts else "none (start a game, then use Live Boost)")
    return F, emus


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
        return ("hypervisor disabled at boot - RESTART Windows (WSL2/Docker/Sandbox stop working until undone)"
                if rc == 0 else f"failed: {out}")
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
    "gpu_pref": ("Force emulators onto the high-performance GPU", fix_gpu_pref),
    "fso": ("Disable fullscreen optimizations for emulator exes", fix_fso),
    "power": ("Switch to the High performance power plan", fix_power),
    "hyperv": ("Turn off the Windows hypervisor at boot (needs admin + restart)", fix_hyperv),
    "cache": ("Clear GPU shader caches (fixes corrupted-cache glitches)", fix_cache),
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
        self.profiles = set(opts["profiles"])
        self.extra = {n.strip().lower() for n in opts.get("extra", []) if n.strip()}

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

    @staticmethod
    def _protected(name):
        return name in PROTECTED or any(h in name for h in PROTECTED_HINTS)

    def run(self):
        threading.Thread(target=self._jitter, daemon=True).start()
        self.log(f"Live Boost started for: {', '.join(sorted(self.profiles)) or 'custom names only'}")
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
        eng_cpu = eng_mem = 0
        counts = {}
        for p in psutil.process_iter():
            try:
                name = p.name().lower()
                c = classify(name, self.extra)
                cpu = p.cpu_percent(None) / self.cores
                if c and c[1] == "engine" and (c[0] == "Custom" or c[0] in self.profiles):
                    counts[c[0]] = counts.get(c[0], 0) + 1
                    eng_cpu += cpu
                    eng_mem += p.memory_info().rss
                    if self.opts["boost"] and p.pid not in self.boosted:
                        orig = p.nice()
                        if orig != psutil.HIGH_PRIORITY_CLASS:
                            p.nice(psutil.HIGH_PRIORITY_CLASS)
                        self.boosted[p.pid] = orig
                        thr = disable_power_throttling(p.pid)
                        self.log(f"boosted {name} [{c[0]}] pid {p.pid}: High priority, "
                                 f"power-throttling opt-out {'ok' if thr else 'n/a'}")
                elif (c is None and self.opts["lower"] and tick % 2 == 0 and cpu > 8
                      and not self._protected(name) and p.pid != os.getpid()
                      and p.pid not in self.lowered and p.nice() == psutil.NORMAL_PRIORITY_CLASS):
                    p.nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
                    self.lowered[p.pid] = psutil.NORMAL_PRIORITY_CLASS
                    self.log(f"lowered background {name} (pid {p.pid}, {cpu:.0f}% CPU)")
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        now = time.time()
        recent = [o for t, o in self.hitches if now - t < 60]
        self.q.put(("stats", {"total": psutil.cpu_percent(None), "ram": psutil.virtual_memory().percent,
                              "eng_cpu": eng_cpu, "counts": counts, "eng_mem": eng_mem,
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


# --------------------------------------------------------------------------- GUI
SEV_COLORS = {"OK": "#1a7f37", "INFO": "#555555", "WARN": "#b26a00", "BAD": "#c62828"}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP)
        self.geometry("920x680")
        self.minsize(840, 580)
        self.q = queue.Queue()
        self.cfg = load_config()
        self.findings, self.exes, self.booster = [], [], None
        self.hist_total, self.hist_eng = deque([0] * 90, maxlen=90), deque([0] * 90, maxlen=90)
        self._set_icon()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._poll)
        self.run_diagnosis()

    def _set_icon(self):
        self.logo_img = None
        try:
            ico = asset("logo.ico")
            if IS_WIN and ico.exists():
                self.iconbitmap(str(ico))
            png = asset("logo.png")
            if png.exists():
                img = tk.PhotoImage(file=str(png))
                self.iconphoto(True, img)
                f = max(1, img.height() // 34)
                self.logo_img = img.subsample(f, f)
        except Exception:
            pass

    # ---- layout
    def _build(self):
        top = ttk.Frame(self, padding=(10, 8))
        top.pack(fill="x")
        if self.logo_img:
            ttk.Label(top, image=self.logo_img).pack(side="left", padx=(0, 8))
        ttk.Label(top, text=APP, font=("Segoe UI", 15, "bold")).pack(side="left")
        ttk.Label(top, text="GameLoop + MuMu Player", foreground="#666").pack(side="left", padx=10)
        if IS_WIN and not is_admin():
            ttk.Button(top, text="Restart as administrator", command=self._admin).pack(side="right")
            ttk.Label(top, text="Limited mode (some fixes need admin)  ", foreground="#b26a00").pack(side="right")
        nb = ttk.Notebook(self)
        nb.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.t_diag, self.t_fix, self.t_live, self.t_log = (ttk.Frame(nb, padding=8) for _ in range(4))
        for f, n in ((self.t_diag, "Diagnose"), (self.t_fix, "Fixes"), (self.t_live, "Live Boost"), (self.t_log, "Log")):
            nb.add(f, text=n)
        self._build_diag()
        self._build_fix()
        self._build_live()
        self.logbox = tk.Text(self.t_log, state="disabled", wrap="word", font=("Consolas", 9))
        self.logbox.pack(fill="both", expand=True)

    def _build_diag(self):
        bar = ttk.Frame(self.t_diag)
        bar.pack(fill="x", pady=(0, 6))
        ttk.Button(bar, text="Run diagnosis", command=self.run_diagnosis).pack(side="left")
        ttk.Button(bar, text="Export report", command=self.export).pack(side="left", padx=6)
        self.diag_status = ttk.Label(bar, text="")
        self.diag_status.pack(side="left", padx=10)
        cols = ("sev", "title", "detail")
        self.tree = ttk.Treeview(self.t_diag, columns=cols, show="headings", selectmode="browse")
        for c, w in (("sev", 70), ("title", 230), ("detail", 600)):
            self.tree.heading(c, text=c.capitalize())
            self.tree.column(c, width=w, anchor="w")
        for s, c in SEV_COLORS.items():
            self.tree.tag_configure(s, foreground=c)
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self._fix_selected())
        ttk.Label(self.t_diag, text="Double-click a finding that lists a fix to apply it.",
                  foreground="#666").pack(anchor="w", pady=(4, 0))

    def _build_fix(self):
        ttk.Label(self.t_fix, text="Select fixes. Each one is backed up and can be undone.",
                  font=("Segoe UI", 10)).pack(anchor="w", pady=(0, 6))
        self.fix_vars = {}
        for key, (label, _) in FIXES.items():
            v = tk.BooleanVar(value=key in ("gpu_pref", "fso", "power"))
            self.fix_vars[key] = v
            ttk.Checkbutton(self.t_fix, text=label, variable=v).pack(anchor="w", pady=2)
        row = ttk.Frame(self.t_fix)
        row.pack(fill="x", pady=10)
        ttk.Button(row, text="Apply selected", command=self.apply_selected).pack(side="left")
        ttk.Button(row, text="Undo selected", command=lambda: self.apply_selected(undo=True)).pack(side="left", padx=6)
        ttk.Button(row, text="Add exe...", command=self.add_exe).pack(side="left", padx=6)
        ttk.Label(self.t_fix, text="Emulator executables the per-app fixes apply to (GameLoop + MuMu):").pack(anchor="w")
        self.exebox = tk.Listbox(self.t_fix, height=10)
        self.exebox.pack(fill="both", expand=True)

    def _build_live(self):
        o = ttk.LabelFrame(self.t_live, text="Live Boost", padding=8)
        o.pack(fill="x")
        saved = set(self.cfg.get("profiles", list(PROFILES)))
        self.prof_vars = {}
        row = ttk.Frame(o)
        row.pack(anchor="w")
        ttk.Label(row, text="Emulators:").pack(side="left", padx=(0, 8))
        for prof in PROFILES:
            v = tk.BooleanVar(value=prof in saved)
            self.prof_vars[prof] = v
            ttk.Checkbutton(row, text=prof, variable=v).pack(side="left", padx=6)
        self.opt_boost = tk.BooleanVar(value=self.cfg.get("boost", True))
        self.opt_lower = tk.BooleanVar(value=self.cfg.get("lower", False))
        ttk.Checkbutton(o, variable=self.opt_boost,
                        text="Engine boost: High priority + opt out of Windows power/EcoQoS throttling").pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(o, variable=self.opt_lower,
                        text="Lower competing background apps (>8% CPU) to Below Normal. Restored on stop, never closes anything").pack(anchor="w")
        xr = ttk.Frame(o)
        xr.pack(fill="x", pady=(6, 0))
        ttk.Label(xr, text="Extra process names (comma separated):").pack(side="left")
        self.extra_var = tk.StringVar(value=self.cfg.get("extra", ""))
        ttk.Entry(xr, textvariable=self.extra_var, width=44).pack(side="left", padx=6)
        ttk.Button(xr, text="Scan emulator processes", command=self.scan_procs).pack(side="left")
        row = ttk.Frame(self.t_live)
        row.pack(fill="x", pady=8)
        self.btn_live = ttk.Button(row, text="Start Live Boost", command=self.toggle_live)
        self.btn_live.pack(side="left")
        self.stats = ttk.Label(self.t_live, text="Not running.", font=("Consolas", 10), justify="left")
        self.stats.pack(anchor="w", pady=4)
        self.canvas = tk.Canvas(self.t_live, height=140, bg="#101418", highlightthickness=0)
        self.canvas.pack(fill="x", pady=6)
        ttk.Label(self.t_live, foreground="#666", wraplength=840, justify="left",
                  text="Graph: white = total CPU, green = emulator engine CPU (last 90 s). 'Stalls' counts times in the last "
                       "minute the whole system failed to schedule a 16 ms task on time. It is a smoothness indicator for "
                       "this PC, not an in-game FPS counter. If your MuMu build is not detected, press 'Scan emulator "
                       "processes' while it is running and add the names it lists.").pack(anchor="w")

    # ---- actions
    def _admin(self):
        self._save_cfg()
        relaunch_as_admin()
        self.destroy()

    def _save_cfg(self):
        save_config({"profiles": [p for p, v in self.prof_vars.items() if v.get()],
                     "boost": self.opt_boost.get(), "lower": self.opt_lower.get(),
                     "extra": self.extra_var.get()})

    def _close(self):
        self._save_cfg()
        if self.booster and self.booster.is_alive():
            self.booster.stop_ev.set()
            self.booster.join(timeout=3)
        self.destroy()

    def log(self, m):
        self.logbox.config(state="normal")
        self.logbox.insert("end", f"[{datetime.datetime.now():%H:%M:%S}] {m}\n")
        self.logbox.see("end")
        self.logbox.config(state="disabled")

    def run_diagnosis(self):
        self.diag_status.config(text="Scanning...")
        threading.Thread(target=lambda: self.q.put(("diag",) + diagnose()), daemon=True).start()

    def scan_procs(self):
        """List running processes that look like emulator processes, so unknown builds can be added."""
        known, cand = [], []
        for p in psutil.process_iter(["name", "memory_info"]):
            try:
                n = (p.info["name"] or "").lower()
                c = classify(n)
                rss = p.info["memory_info"].rss / 2**20 if p.info["memory_info"] else 0
                if c:
                    known.append(f"{n} [{c[0]}/{c[1]}]")
                elif re.search(r"(mumu|nemu|emulator|vmm|headless|aow|nx)", n) or rss > 1500:
                    cand.append(f"{n} ({rss:,.0f} MB)")
            except Exception:
                pass
        self.log("Recognised: " + (", ".join(sorted(set(known))) or "none"))
        self.log("Possible emulator processes not recognised (add to Extra names if they are yours): "
                 + (", ".join(sorted(set(cand))) or "none"))

    def _fix_selected(self):
        sel = self.tree.selection()
        if not sel:
            return
        fx = self.findings[int(sel[0])]["fix"]
        if fx:
            self._run_fixes([fx], False)

    def apply_selected(self, undo=False):
        self._run_fixes([k for k, v in self.fix_vars.items() if v.get()], undo)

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
                label, fn = FIXES[k]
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
            self.btn_live.config(text="Start Live Boost")
            self.stats.config(text="Stopping...")
            return
        self._save_cfg()
        self.booster = Booster(self.q, {
            "profiles": [p for p, v in self.prof_vars.items() if v.get()],
            "boost": self.opt_boost.get(), "lower": self.opt_lower.get(),
            "extra": self.extra_var.get().split(",")})
        self.booster.start()
        self.btn_live.config(text="Stop Live Boost")

    def export(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt", initialfile="render_smooth_report.txt")
        if not p:
            return
        lines = [f"{APP} {VERSION} report  {datetime.datetime.now():%Y-%m-%d %H:%M}", ""]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        lines += ["", "--- log ---", self.logbox.get("1.0", "end")]
        Path(p).write_text("\n".join(lines), encoding="utf-8")
        self.log(f"report saved to {p}")

    # ---- queue pump
    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "log":
                    self.log(m[1])
                elif m[0] == "diag":
                    self.findings = m[1]
                    self.exes = [e for v in m[2].values() for e in v]
                    self.tree.delete(*self.tree.get_children())
                    for i, f in enumerate(self.findings):
                        d = f["detail"] + (f"   [fix: {FIXES[f['fix']][0]}]" if f["fix"] else "")
                        self.tree.insert("", "end", iid=str(i), values=(f["sev"], f["title"], d), tags=(f["sev"],))
                    self.exebox.delete(0, "end")
                    for e in self.exes:
                        self.exebox.insert("end", e)
                    bad = sum(f["sev"] in ("BAD", "WARN") for f in self.findings)
                    self.diag_status.config(text=f"{bad} issue(s) need attention" if bad else "No problems found")
                elif m[0] == "rescan":
                    self.run_diagnosis()
                elif m[0] == "stats":
                    s = m[1]
                    self.hist_total.append(s["total"])
                    self.hist_eng.append(s["eng_cpu"])
                    per = "  ".join(f"{k}: {v}" for k, v in s["counts"].items()) or "none running"
                    self.stats.config(text=(
                        f"System CPU {s['total']:5.1f}%   RAM {s['ram']:4.1f}%\n"
                        f"Engine processes: {per}\n"
                        f"Engine CPU {s['eng_cpu']:5.1f}%  mem {s['eng_mem'] / 2**20:,.0f} MB\n"
                        f"Stalls (last 60 s): {s['hitches']}   worst overshoot {s['worst']:.0f} ms\n"
                        f"Boosted: {s['boosted']}   Lowered: {s['lowered']}"))
                    self._draw()
        except queue.Empty:
            pass
        if self.booster and not self.booster.is_alive() and self.btn_live["text"].startswith("Stop"):
            self.btn_live.config(text="Start Live Boost")
        self.after(100, self._poll)

    def _draw(self):
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), c.winfo_height()
        for i in range(1, 4):
            c.create_line(0, h * i / 4, w, h * i / 4, fill="#1e262e")
        for hist, col in ((self.hist_total, "#e8e8e8"), (self.hist_eng, "#3ddc84")):
            n = len(hist)
            pts = []
            for i, v in enumerate(hist):
                pts += [i * w / (n - 1), h - min(v, 100) / 100 * (h - 4) - 2]
            c.create_line(*pts, fill=col, width=2)


def main():
    if psutil is None:
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror(APP, "The 'psutil' package is missing.\nRun:  pip install psutil")
        return
    App().mainloop()


if __name__ == "__main__":
    main()
