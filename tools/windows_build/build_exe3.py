#!/usr/bin/env python3
"""Build dist/RenderSmooth.exe: the Edge app-window UI (web/ + assets/) on the proven REF bootloader.

Compared with build_exe2.py:
  * the entry script is web_app.py + rs_core.py (tools/windows_build/make_app_script.py), not rendersmooth.py;
  * web/ (HTML/CSS/JS/fonts) and all 9 theme media files are bundled as-is (no themes.pak);
  * stdlib modules the new code needs that the REF PYZ lacks (http.server, socketserver, html, ...) are
    compiled with the same CPython 3.15 toolchain and appended to a new PYZ.pyz;
  * the same bootloader, CArchive cookie, RT_ICON/RT_VERSION/RT_MANIFEST handling as build_exe2 (no lief).

Run: python tools/windows_build/build_exe3.py   (needs /tmp/ref_exe, /tmp/cpy315, /tmp/pyi_win as in build_exe2)
"""
import ast
import hashlib
import pathlib
import re
import struct
import subprocess
import sys
import zipfile
import zlib
import marshal

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, "/tmp/pyi_win/extracted")

import build_exe2 as b2  # noqa: E402  (shared helpers: PE resources, PreMarshaledCArchiveWriter)
import make_app_script  # noqa: E402
import patch_boot  # noqa: E402
import pefile  # noqa: E402
from PyInstaller.archive.readers import CArchiveReader, ZlibArchiveReader  # noqa: E402

REPO = b2.REPO
REF_DIR = b2.REF_DIR
REF_EXE = b2.REF_EXE
COMP_DIR = pathlib.Path("/tmp/cpy315/compiled")
JOBS_JSON = pathlib.Path("/tmp/cpy315/compile_jobs.json")
STDLIB_ZIP = pathlib.Path("/tmp/cpy315/node_modules/@webpodjs/tool-cpython/lib/python315.zip")
BUILD = pathlib.Path("/tmp/build_rs31")
OUT_EXE = REPO / "dist" / "RenderSmooth.exe"
APP_SCRIPT = BUILD / "render_smooth_app.py"
NEW_PYZ = BUILD / "PYZ_app.pyz"

# Stdlib modules that are NOT inside the REF PYZ but are needed by web_app (http.server & friends).
# Anything else missing is discovered automatically by _closure() below.
SEED_MODULES = ["http.server", "socketserver", "html", "html.entities"]
# Modules provided by python315.dll or as .pyd files already in the bundle (never compiled into PYZ).
BUILTIN_OR_PYD = {"sys", "time", "_socket", "select", "binascii", "errno", "_struct", "math", "_io", "_thread",
                  "_signal", "_stat", "_string", "_weakref", "_warnings", "_abc", "_codecs", "_functools",
                  "_collections", "_operator", "_sre", "_locale", "nt", "winreg", "msvcrt", "_winapi",
                  "_ctypes", "_ssl", "_hashlib", "_bisect", "_heapq", "_random", "_datetime", "_json",
                  "_csv", "_statistics", "_queue", "_contextvars", "_opcode", "_tokenize", "_typing",
                  "_imp", "_symtable", "_md5", "_sha2", "_blake2", "_sha1", "_sha3", "_pickle", "_posixsubprocess",
                  "_struct", "pwd", "grp", "fcntl", "termios", "_multiprocessing", "_overlapped",
                  "_asyncio", "_pydecimal", "unicodedata", "_elementtree", "pyexpat", "_zstd", "_wmi", "_tkinter",
                  "_bz2", "_lzma", "_decimal"}


CPY_BUILTINS = {"itertools", "atexit", "gc", "_tracemalloc", "faulthandler", "_thread", "_signal", "_weakref",
                "_sre", "_codecs", "_collections", "_functools", "_operator", "_string", "_stat", "_abc"}


def _stdlib_imports(source: str):
    """Top-level module names imported by a stdlib source file (3.15 'lazy import' is read as import)."""
    text = re.sub(r"^(\s*)lazy\s+import", r"\1import", source, flags=re.M)
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return set()
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.add(node.module.split(".")[0])
    return out


def _stdlib_path(mod: str):
    """Return (zip member, is_package) for a stdlib module, or None."""
    z = zipfile.ZipFile(STDLIB_ZIP)
    names = set(z.namelist())
    base = mod.replace(".", "/")
    if base + "/__init__.py" in names:
        return base + "/__init__.py", True
    if base + ".py" in names:
        return base + ".py", False
    return None


def _closure(seed):
    """Modules to add to PYZ: the seed set plus every stdlib import they need that PYZ/base_library lacks."""
    pyz_names = set(ZlibArchiveReader(str(REF_DIR / "PYZ.pyz")).toc.keys())
    base_names = set()
    for n in zipfile.ZipFile(REF_DIR / "base_library.zip").namelist():
        if n.endswith(".pyc"):
            m = n[:-4].replace("/", ".")
            base_names.add(m[:-len(".__init__")] if m.endswith(".__init__") else m)
    have = pyz_names | base_names
    z = zipfile.ZipFile(STDLIB_ZIP)
    todo, add, seen = list(seed), {}, set()
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        if mod in have or mod in BUILTIN_OR_PYD:
            continue
        found = _stdlib_path(mod)
        if found is None:
            # C built-in or a .pyd: must already be in python315.dll or in the bundle, never compiled.
            if mod in BUILTIN_OR_PYD or (REF_DIR / (mod + ".pyd")).is_file() or mod in CPY_BUILTINS:
                print(f"   (built-in / pyd, not compiled: {mod})")
                continue
            raise RuntimeError(f"stdlib module not found in python315.zip and not built-in: {mod}")
        member, ispkg = found
        add[mod] = (member, ispkg)
        for imp in _stdlib_imports(z.read(member).decode("utf-8")):
            if imp not in seen:
                todo.append(imp)
        # submodule imports inside packages are resolved by name when they are reached above
    return add


def _compile_jobs(app_script, new_mods):
    jobs = [{"dest_name": "rendersmooth", "src_path": str(app_script), "co_filename": "render_smooth_app.py",
             "optimize": 0, "out_file": "s_rendersmooth.bin"}]
    z = zipfile.ZipFile(STDLIB_ZIP)
    BUILD.joinpath("stdlib_src").mkdir(exist_ok=True)
    for mod, (member, ispkg) in sorted(new_mods.items()):
        fname = mod.replace(".", "_") + ".py"
        dst = BUILD / "stdlib_src" / fname
        dst.write_bytes(z.read(member))
        jobs.append({"dest_name": mod, "src_path": str(dst),
                     "co_filename": member, "optimize": 0,
                     "out_file": "m_" + mod.replace(".", "_") + ".bin"})
    JOBS_JSON.write_text(__import__("json").dumps(jobs, indent=2), encoding="utf-8")
    return jobs


def _run_compile():
    p = subprocess.run(["node", str(HERE / "compile315.mjs")], cwd="/tmp/cpy315",
                       capture_output=True, text=True, timeout=1500)
    print(p.stdout.strip())
    if p.returncode != 0:
        raise RuntimeError("CPython 3.15 compile failed: " + p.stderr[-800:])


def _build_pyz(new_mods):
    """REF PYZ + new modules. PYZ layout (PyInstaller ZlibArchive): 17-byte header, zlib blobs, marshal TOC."""
    ref = (REF_DIR / "PYZ.pyz").read_bytes()
    toc_off = struct.unpack("!i", ref[8:12])[0]
    toc = marshal.loads(ref[toc_off:])
    body = bytearray(ref[:toc_off])
    for mod, (member, ispkg) in sorted(new_mods.items()):
        code_bytes = (COMP_DIR / ("m_" + mod.replace(".", "_") + ".bin")).read_bytes()
        blob = zlib.compress(code_bytes, 6)
        pos = len(body)
        body += blob
        toc.append((mod, (1 if ispkg else 0, pos, len(blob))))
    new_toc_off = len(body)
    out = bytearray(body) + marshal.dumps(toc)
    out[0:4] = b"PYZ\0"
    out[4:8] = ref[4:8]
    out[8:12] = struct.pack("!i", new_toc_off)
    NEW_PYZ.write_bytes(bytes(out))
    return toc


def _web_entries():
    entries = []
    root = REPO / "web"
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix().replace("/", "\\")
            entries.append((f"web\\{rel}", str(p), True, "b"))
    return entries


def main():
    print("1. Building the app script (web_app.py + rs_core.py)...")
    make_app_script.build(APP_SCRIPT)
    print(f"   {APP_SCRIPT} ({APP_SCRIPT.stat().st_size:,} bytes)")

    print("2. Compiling with CPython 3.15 (app script + new stdlib modules)...")
    new_mods = _closure(SEED_MODULES)
    print("   new PYZ modules:", ", ".join(sorted(new_mods)))
    _compile_jobs(APP_SCRIPT, new_mods)
    _run_compile()

    print("3. PYZ with the new stdlib modules...")
    toc = _build_pyz(new_mods)
    print(f"   {NEW_PYZ.name}: {NEW_PYZ.stat().st_size:,} bytes, {len(toc)} modules")

    print("4. Bootloader (patched REF resources, no lief)...")
    patch_boot.patch(str(BUILD / "boot_fixed.exe"))
    boot_with_res = (BUILD / "boot_fixed.exe").read_bytes()
    boot_file = BUILD / "boot_res.exe"
    boot_file.write_bytes(boot_with_res)
    boot_cache = BUILD / "boot_entries"
    if not (boot_cache / "pyimod01_archive.bin").is_file():
        boot_cache.mkdir(parents=True, exist_ok=True)
        ref_arch = CArchiveReader(str(REF_EXE))
        for nm in ("struct", "pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes",
                   "pyimod04_pywin32", "pyiboot01_bootstrap", "pyi_rth_inspect", "pyi_rth__tkinter"):
            (boot_cache / f"{nm}.bin").write_bytes(ref_arch.extract(nm))

    print("5. CArchive entries...")
    required_top = [
        "python315.dll", "python3.dll", "tcl90.dll", "tcl9tk90.dll",
        "VCRUNTIME140.dll", "VCRUNTIME140_1.dll",
        "libffi-8.dll", "libcrypto-3.dll", "libssl-3.dll", "libtommath.dll", "zlib1.dll",
        "_tkinter.pyd", "_ctypes.pyd", "_socket.pyd", "_ssl.pyd",
        "_hashlib.pyd", "_bz2.pyd", "_lzma.pyd", "_queue.pyd",
        "_decimal.pyd", "_elementtree.pyd", "_zstd.pyd",
        "pyexpat.pyd", "select.pyd", "unicodedata.pyd",
        "_wmi.pyd", "base_library.zip",
    ]
    extra_files = []
    psutil_pyd = REF_DIR / "psutil" / "_psutil_windows.pyd"
    if not psutil_pyd.is_file():
        psutil_pyd = REF_DIR / "psutil\\_psutil_windows.pyd"
    if not psutil_pyd.is_file():
        raise RuntimeError("psutil _psutil_windows.pyd not found")
    extra_files.append(("psutil\\_psutil_windows.pyd", str(psutil_pyd)))
    for p in sorted(REF_DIR.iterdir()):
        if p.is_file() and (p.name.startswith("_tcl_data\\") or p.name.startswith("_tk_data\\")):
            extra_files.append((p.name, str(p)))

    entries = []
    for nm in ("struct", "pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes", "pyimod04_pywin32"):
        entries.append((nm, str(boot_cache / f"{nm}.bin"), True, "m"))
    for nm in ("pyiboot01_bootstrap", "pyi_rth_inspect", "pyi_rth__tkinter"):
        entries.append((nm, str(boot_cache / f"{nm}.bin"), True, "s"))
    entries.append(("rendersmooth", str(COMP_DIR / "s_rendersmooth.bin"), True, "s"))
    for fn in required_top:
        fp = REF_DIR / fn
        assert fp.is_file(), f"Missing required runtime file: {fp}"
        entries.append((fn, str(fp), fn != "base_library.zip", "b"))
    for dest_nm, src_p in extra_files:
        entries.append((dest_nm, src_p, True, "b"))
    for pil_fn in ("PIL\\_imaging.cp315-win_amd64.pyd", "PIL\\_imagingtk.cp315-win_amd64.pyd"):
        entries.append((pil_fn, str(REF_DIR / pil_fn), True, "b"))

    entries.extend(_web_entries())
    assets = REPO / "assets"
    for mp4 in sorted((assets / "hd").glob("*.mp4")):
        entries.append((f"assets\\hd\\{mp4.name}", str(mp4), False, "b"))
    for pv in sorted((assets / "theme_previews").glob("*.png")):
        entries.append((f"assets\\theme_previews\\{pv.name}", str(pv), True, "b"))
    pm_exe = assets / "PresentMon.exe"
    assert pm_exe.is_file() and pm_exe.stat().st_size == 421312
    entries.append(("PresentMon.exe", str(pm_exe), True, "b"))
    entries.append(("assets\\PresentMon.exe", str(pm_exe), True, "b"))
    for fn in ["logo.ico", "logo_64.png", "logo_40.png", "header_left.png", "header_right.png",
               "header_banner_strip.png", "header_banner_card.png", "logo.png", "header banner.png"]:
        fp = assets / fn
        assert fp.is_file(), f"Missing asset: {fp}"
        entries.append((f"assets\\{fn}", str(fp), True, "b"))
    wv2 = assets / "WebView2Loader.dll"
    assert wv2.is_file() and wv2.stat().st_size == 161864, "WebView2Loader.dll (pywebview 6.2.1 win-x64) expected"
    entries.append(("WebView2Loader.dll", str(wv2), True, "b"))
    entries.append(("assets\\WebView2Loader.dll", str(wv2), True, "b"))
    entries.append(("PYZ.pyz", str(NEW_PYZ), False, "z"))

    arch_only = BUILD / "arch_only.bin"
    print(f"   writing {len(entries)} entries")
    b2.PreMarshaledCArchiveWriter(str(arch_only), entries, "python315.dll")

    print("6. Appending the archive to the bootloader (CArchive cookie pyvers=315)...")
    arch_bytes = arch_only.read_bytes()
    magic, alen, toc_off2, toc_len, pyvers, pylib = struct.unpack("!8sIIII64s", arch_bytes[-88:])
    assert magic == b"MEI\x0c\x0b\x0a\x0b\x0e", magic
    new_cookie = struct.pack("!8sIIII64s", magic, alen, toc_off2, toc_len, 315, b"python315.dll")
    OUT_EXE.write_bytes(boot_with_res + arch_bytes[:-88] + new_cookie)
    print(f"   built {OUT_EXE} ({OUT_EXE.stat().st_size:,} bytes)")

    print("7. Verifying...")
    pe = pefile.PE(str(OUT_EXE))
    assert pe.FILE_HEADER.Machine == 0x8664
    assert pe.OPTIONAL_HEADER.Subsystem == 2
    res_ids = {r.id for r in pe.DIRECTORY_ENTRY_RESOURCE.entries}
    assert {3, 14, 16, 24}.issubset(res_ids), res_ids
    man = ""
    for r in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if r.id == 24:
            for e in r.directory.entries:
                for l in e.directory.entries:
                    off, sz = l.data.struct.OffsetToData, l.data.struct.Size
                    man = pe.get_memory_mapped_image()[off:off + sz].decode("utf-8", errors="replace")
    assert 'level="requireAdministrator"' in man
    pe.close()
    arch = CArchiveReader(str(OUT_EXE))
    keys = set(arch.toc.keys())
    for key in ("rendersmooth", "PYZ.pyz", "python315.dll", "_tkinter.pyd", "psutil\\_psutil_windows.pyd",
                "PresentMon.exe", "assets\\logo.ico", "web\\index.html", "web\\app.js", "web\\app.css",
                "assets\\hd\\video_hd.mp4", "assets\\hd\\video_8_hd.mp4", "WebView2Loader.dll"):
        assert key in keys, f"missing entry: {key}"
    assert sum(1 for k in keys if k.startswith("assets\\hd\\") and k.endswith(".mp4")) == 9, "9 theme videos expected"
    assert sum(1 for k in keys if k.startswith("assets\\theme_previews\\")) == 9
    rs = arch.extract("rendersmooth")
    assert rs[:4] == b"\xe3\x00\x00\x00", rs[:4].hex()
    pm = arch.extract("PresentMon.exe")
    assert hashlib.sha256(pm).hexdigest() == "364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c"
    pyz = arch.extract("PYZ.pyz")
    assert pyz[:8] == bytes.fromhex("50595a00520e0d0a")
    print(f"   entries: {len(keys)}; rendersmooth bytecode {len(rs):,} B; PYZ {len(pyz):,} B; PresentMon verified")
    print(f"   SHA256: {hashlib.sha256(OUT_EXE.read_bytes()).hexdigest()}")
    print("=== BUILD OK (structure only: NOT launched on Windows) ===")


if __name__ == "__main__":
    main()
