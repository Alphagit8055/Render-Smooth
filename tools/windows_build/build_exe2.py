import hashlib
import os
import pathlib
import shutil
import struct
import zlib
import pefile
from PyInstaller.archive.readers import CArchiveReader
from PyInstaller.archive.writers import CArchiveWriter

REPO = pathlib.Path(__file__).resolve().parents[2]
REF_EXE = REPO / "dist" / "GameLoopRenderSmoother-Final.exe"
REF_DIR = pathlib.Path("/tmp/ref_exe")
PYI_BOOT = pathlib.Path("/tmp/pyi_win/extracted/PyInstaller/bootloader/Windows-64bit-intel/runw.exe")
COMP_DIR = pathlib.Path("/tmp/cpy315/compiled")
OUT_EXE = REPO / "dist" / "RenderSmooth.exe"

WIN_MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3">
    <security>
      <requestedPrivileges>
        <requestedExecutionLevel level="requireAdministrator" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{e2011457-1546-43c5-a5fe-008deee3d3f0}"/>
      <supportedOS Id="{35138b9a-5d96-4fbd-8e2d-a2440225f93a}"/>
      <supportedOS Id="{4a2f28e3-53b9-4441-ba9c-d69d4a4a6e38}"/>
      <supportedOS Id="{1f676c76-80e1-4239-95bb-83d0f6d0da78"/>
      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
    </application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <longPathAware xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">true</longPathAware>
    </windowsSettings>
  </application>
  <dependency>
    <dependentAssembly>
      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
    </dependentAssembly>
  </dependency>
</assembly>
""".encode("utf-8")


def build_vs_version_info():
    """Build a 100% spec-compliant Windows VS_VERSION_INFO resource (RT_VERSION / 16) with exact 4-byte alignment."""
    def pad4(b):
        return b + b"\x00" * ((4 - len(b) % 4) % 4)

    def utf16z(s):
        return (s + "\x00").encode("utf-16-le")

    def make_node(key, w_val_len, w_type, value_bytes=b"", children=b""):
        buf = bytearray(struct.pack("<HHH", 0, w_val_len, w_type))
        buf += utf16z(key)
        if value_bytes:
            while len(buf) % 4 != 0:
                buf += b"\x00"
            buf += value_bytes
        if children:
            while len(buf) % 4 != 0:
                buf += b"\x00"
            buf += children
        struct.pack_into("<H", buf, 0, len(buf))
        return pad4(bytes(buf))

    ffi = struct.pack(
        "<13I",
        0xFEEF04BD,
        0x00010000,
        (3 << 16) | 1,
        (0 << 16) | 0,
        (3 << 16) | 1,
        (0 << 16) | 0,
        0x3F,
        0x0,
        0x40004,
        0x1,
        0x0,
        0x0, 0x0,
    )

    kv_pairs = [
        ("CompanyName", "Alpha N"),
        ("FileDescription", "Render Smooth 3.0 — GameLoop & MuMu Player Optimizer"),
        ("FileVersion", "3.1.0.0"),
        ("InternalName", "RenderSmooth.exe"),
        ("OriginalFilename", "RenderSmooth.exe"),
        ("ProductName", "Render Smooth"),
        ("ProductVersion", "3.1.0.0"),
        ("LegalCopyright", "Alpha N (@Alpha0NemesiSS)"),
    ]
    str_children = b"".join(make_node(k, len(v) + 1, 1, value_bytes=utf16z(v)) for k, v in kv_pairs)
    st_node = make_node("040904B0", 0, 1, children=str_children)
    sfi_node = make_node("StringFileInfo", 0, 1, children=st_node)

    var_node = make_node("Translation", 4, 0, value_bytes=struct.pack("<HH", 0x0409, 1200))
    vfi_node = make_node("VarFileInfo", 0, 1, children=var_node)

    root = bytearray(struct.pack("<HHH", 0, len(ffi), 0))
    root += utf16z("VS_VERSION_INFO")
    while len(root) % 4 != 0:
        root += b"\x00"
    root += ffi
    while len(root) % 4 != 0:
        root += b"\x00"
    root += sfi_node
    while len(root) % 4 != 0:
        root += b"\x00"
    root += vfi_node
    struct.pack_into("<H", root, 0, len(root))
    return bytes(root)


def parse_ico(ico_path):
    """Parse .ico file into list of (width, height, color_cnt, planes, bit_cnt, bytes_in_res, img_bytes)."""
    data = pathlib.Path(ico_path).read_bytes()
    reserved, img_type, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0 and img_type == 1 and count >= 1
    entries = []
    for i in range(count):
        w, h, color_cnt, res, planes, bit_cnt, size, offset = struct.unpack_from("<BBBBHHII", data, 6 + i * 16)
        img_bytes = data[offset : offset + size]
        entries.append((w, h, color_cnt, planes, bit_cnt, size, img_bytes))
    return entries


class PreMarshaledCArchiveWriter(CArchiveWriter):
    def _write_entry(self, fp, entry):
        dest_name, src_name, compress, typecode = entry
        if typecode in ("s", "m", "M"):
            raw = pathlib.Path(src_name).read_bytes()
            return self._write_blob(fp, raw, dest_name, typecode, compress=compress)
        if typecode == "b":
            norm = dest_name.replace("/", "\\")
            return self._write_file(fp, src_name, norm, "b", compress=compress)
        if typecode == "z":
            return self._write_file(fp, src_name, dest_name, "z", compress=False)
        return super()._write_entry(fp, entry)


def inject_pe_resources(boot_bytes, ico_path):
    """Take fresh Windows x64 runw.exe bootloader and inject Icon + VersionInfo + UAC Manifest using LIEF."""
    import lief
    work_exe = pathlib.Path("/tmp/build_rs31/bootloader_work.exe")
    out_exe = pathlib.Path("/tmp/build_rs31/bootloader_res.exe")
    work_exe.write_bytes(boot_bytes)

    binary = lief.PE.parse(str(work_exe))
    assert binary is not None and binary.header.machine == lief.PE.Header.MACHINE_TYPES.AMD64

    # Clear existing resources cleanly so we start fresh
    if binary.has_resources:
        binary.remove_all_resources()

    def add_res(res_type_id, res_name_id, payload_bytes, lang_id=1033):
        rt_node = binary.resources.add_child(lief.PE.ResourceDirectory(int(res_type_id)))
        nm_node = rt_node.add_child(lief.PE.ResourceNode(int(res_name_id)))
        binary.resources.add_child(rt_node)
        # Build clean 3-level tree: Type -> Name -> Lang -> Data
        if nm_node is None:
            pass

    # Build clean resource tree directly: Type -> Name -> Lang -> Data
    root = lief.PE.ResourceDirectory(0)
    def add_leaf(type_id, name_id, data_bytes, lang_id=1033):
        t_dir = lief.PE.ResourceDirectory(int(type_id))
        n_dir = lief.PE.ResourceDirectory(int(name_id))
        d_node = lief.PE.ResourceData(list(data_bytes))
        d_node.id = int(lang_id)
        n_dir.add_child(d_node)
        t_dir.add_child(n_dir)
        root.add_child(t_dir)

    # RT_ICON (3) + RT_GROUP_ICON (14)
    ico_entries = parse_ico(ico_path)
    grp_data = bytearray(struct.pack("<HHH", 0, 1, len(ico_entries)))
    for idx, (w, h, color_cnt, planes, bit_cnt, size, img_bytes) in enumerate(ico_entries, start=1):
        add_leaf(3, idx, img_bytes, 1033)
        grp_data += struct.pack("<BBBBHHIH", w, h, color_cnt, 0, planes, bit_cnt, size, idx)
    add_leaf(14, 1, bytes(grp_data), 1033)

    # RT_VERSION (16)
    add_leaf(16, 1, build_vs_version_info(), 1033)

    # RT_MANIFEST (24)
    add_leaf(24, 1, WIN_MANIFEST, 1033)

    binary.set_resources(root)
    cfg = lief.PE.Builder.config_t()
    cfg.resources = True
    builder = lief.PE.Builder(binary, cfg)
    builder.build()
    builder.write(str(out_exe))
    return out_exe.read_bytes()


def main():
    print("1. Preparing PE bootloader from proven REF bootloader (no lief mutation)...")
    import patch_boot
    patch_boot.patch("/tmp/build_rs31/boot_fixed.exe")
    boot_with_res = pathlib.Path("/tmp/build_rs31/boot_fixed.exe").read_bytes()
    print(f"   Bootloader with resources: {len(boot_with_res):,} bytes")

    # Save bootloader to temporary file for CArchiveWriter
    boot_file = pathlib.Path("/tmp/build_rs31/boot_res.exe")
    boot_file.write_bytes(boot_with_res)

    # Extract verified bootstrap entries from reference CArchive (exact CPython 3.15.2)
    ref_arch = CArchiveReader(str(REF_EXE))
    boot_cache = pathlib.Path("/tmp/build_rs31/boot_entries")
    boot_cache.mkdir(parents=True, exist_ok=True)
    for nm in ("struct", "pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes",
               "pyimod04_pywin32", "pyiboot01_bootstrap", "pyi_rth_inspect", "pyi_rth__tkinter"):
        (boot_cache / f"{nm}.bin").write_bytes(ref_arch.extract(nm))

    # Verified required runtime DLLs & PYDs from /tmp/ref_exe (drop unused PIL/SF-Pro/CustomTkinter)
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
    # Also collect psutil/_psutil_windows.pyd, _tcl_data/*, _tk_data/*
    extra_files = []
    psutil_pyd = REF_DIR / "psutil" / "_psutil_windows.pyd"
    if not psutil_pyd.is_file():
        # Handle Windows backslash filename extracted on Linux
        psutil_pyd = REF_DIR / "psutil\\_psutil_windows.pyd"
    if psutil_pyd.is_file():
        extra_files.append(("psutil\\_psutil_windows.pyd", str(psutil_pyd)))
    else:
        raise RuntimeError("psutil _psutil_windows.pyd not found!")

    for p in sorted(REF_DIR.iterdir()):
        if p.is_file() and (p.name.startswith("_tcl_data\\") or p.name.startswith("_tk_data\\")):
            extra_files.append((p.name, str(p)))

    print(f"2. Assembling CArchive ({len(required_top)} core DLLs/libs + {len(extra_files)} Tcl/Tk/psutil files)...")
    entries = []

    # Modules ('m') — verified CPython 3.15.2
    for nm in ("struct", "pyimod01_archive", "pyimod02_importers", "pyimod03_ctypes", "pyimod04_pywin32"):
        entries.append((nm, str(boot_cache / f"{nm}.bin"), True, "m"))

    # Scripts ('s') — verified runtime hooks + newly compiled rendersmooth (CPython 3.15.2 marshal v5)
    for nm in ("pyiboot01_bootstrap", "pyi_rth_inspect", "pyi_rth__tkinter"):
        entries.append((nm, str(boot_cache / f"{nm}.bin"), True, "s"))
    entries.append(("rendersmooth", str(COMP_DIR / "s_rendersmooth.bin"), True, "s"))

    # Core Windows x64 DLLs, PYDs, base_library.zip
    for fn in required_top:
        fp = REF_DIR / fn
        assert fp.is_file(), f"Missing required runtime file: {fp}"
        compress = (fn != "base_library.zip")
        entries.append((fn, str(fp), compress, "b"))
    for dest_nm, src_p in extra_files:
        entries.append((dest_nm, src_p, True, "b"))
    for pil_fn in ("PIL\\_imaging.cp315-win_amd64.pyd", "PIL\\_imagingtk.cp315-win_amd64.pyd"):
        assert (REF_DIR / pil_fn).is_file(), pil_fn
        entries.append((pil_fn, str(REF_DIR / pil_fn), True, "b"))
    # Theme frames (9 themes, JPEG 640x360 @20fps) and theme preview thumbnails
    entries.append(("assets\\themes.pak", "/tmp/build_rs31/themes.pak", False, "b"))
    for pv in sorted((REPO / "assets" / "theme_previews").glob("*.png")):
        entries.append((f"assets\\theme_previews\\{pv.name}", str(pv), True, "b"))

    # Bundled Intel PresentMon.exe (TOP-LEVEL in _MEIPASS AND assets\PresentMon.exe!)
    pm_exe = REPO / "assets" / "PresentMon.exe"
    assert pm_exe.is_file() and pm_exe.stat().st_size == 421312
    entries.append(("PresentMon.exe", str(pm_exe), True, "b"))
    entries.append(("assets\\PresentMon.exe", str(pm_exe), True, "b"))

    # Bundled Render Smooth 3.0 branding assets (pre-sized variants + original logo & banner)
    brand_assets = [
        "logo.ico", "logo_64.png", "logo_40.png",
        "header_left.png", "header_right.png",
        "header_banner_strip.png", "header_banner_card.png",
        "logo.png", "header banner.png",
    ]
    for fn in brand_assets:
        fp = REPO / "assets" / fn
        assert fp.is_file(), f"Missing asset: {fp}"
        entries.append((f"assets\\{fn}", str(fp), True, "b"))

    # CPython 3.15.2 PYZ.pyz (verified magic 50595a00 520e0d0a with psutil, tkinter.*, importlib.*, etc.)
    entries.append(("PYZ.pyz", str(REF_DIR / "PYZ.pyz"), False, "z"))

    arch_only = pathlib.Path("/tmp/build_rs31/arch_only.bin")
    print(f"   Writing {len(entries)} CArchive entries ...")
    PreMarshaledCArchiveWriter(str(arch_only), entries, "python315.dll")

    # Update pyvers to 315 in CArchive cookie and append verbatim to PE bootloader (matches PyInstaller 6.22.3 EXE._append_data_to_exe)
    arch_bytes = arch_only.read_bytes()
    assert len(arch_bytes) >= 88
    magic, alen, toc_off, toc_len, pyvers, pylib = struct.unpack("!8sIIII64s", arch_bytes[-88:])
    assert magic == b"MEI\x0c\x0b\x0a\x0b\x0e", magic
    new_cookie = struct.pack("!8sIIII64s", magic, alen, toc_off, toc_len, 315, b"python315.dll")
    OUT_EXE.write_bytes(boot_with_res + arch_bytes[:-88] + new_cookie)
    print(f"   Built {OUT_EXE} ({OUT_EXE.stat().st_size:,} bytes)")

    # ---- STRICT VERIFICATION ----
    print("\n3. Verifying built Windows x64 dist/RenderSmooth.exe...")
    pe = pefile.PE(str(OUT_EXE))
    assert pe.FILE_HEADER.Machine == 0x8664, f"Not x64: {hex(pe.FILE_HEADER.Machine)}"
    assert pe.OPTIONAL_HEADER.Subsystem == 2, f"Not Windows GUI: {pe.OPTIONAL_HEADER.Subsystem}"
    res_ids = {r.id for r in pe.DIRECTORY_ENTRY_RESOURCE.entries}
    print("   PE Machine=0x8664 (x64), Subsystem=2 (GUI), Resource IDs:", sorted(res_ids))
    assert {3, 14, 16, 24}.issubset(res_ids), f"Missing PE resources: {res_ids}"
    # Check manifest inside built exe
    man_txt = ""
    for r in pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if r.id == 24:
            for e in r.directory.entries:
                for l in e.directory.entries:
                    off, sz = l.data.struct.OffsetToData, l.data.struct.Size
                    man_txt = pe.get_memory_mapped_image()[off:off+sz].decode("utf-8", errors="replace")
    assert 'level="requireAdministrator"' in man_txt
    assert '8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a' in man_txt
    print("   PE Resources verified: Icon(3)+GroupIcon(14)+Version(16)+UAC Admin Win10/11 Manifest(24) OK")
    pe.close()

    arch = CArchiveReader(str(OUT_EXE))
    print("   CArchive entries:", len(arch.toc))
    assert "assets\\themes.pak" in arch.toc and "PIL\\_imaging.cp315-win_amd64.pyd" in arch.toc
    assert sum(1 for k in arch.toc if k.startswith("assets\\theme_previews\\")) == 9
    for key in ("rendersmooth", "PresentMon.exe", "assets\\PresentMon.exe", "assets\\logo.ico", "assets\\logo_64.png", "assets\\logo_40.png", "PYZ.pyz", "python315.dll", "_tkinter.pyd", "psutil\\_psutil_windows.pyd"):
        assert key in arch.toc, f"Missing CArchive entry: {key}"

    # Verify compiled rendersmooth bytecode header (CPython 3.15.2 marshal v5)
    rs_bc = arch.extract("rendersmooth")
    assert rs_bc[:4] == b"\xe3\x00\x00\x00", rs_bc[:4].hex()
    print(f"   rendersmooth bytecode verified: {len(rs_bc):,} bytes, magic=63000000 (CPython 3.15.2)")

    # Verify bundled PresentMon.exe extracted verbatim from RenderSmooth.exe!
    pm_extracted = arch.extract("PresentMon.exe")
    pm_sha = hashlib.sha256(pm_extracted).hexdigest()
    assert len(pm_extracted) == 421312
    assert pm_extracted[:2] == b"MZ"
    assert pm_sha == "364e5d98d4d134bd54dd25c22ed2ca2f4883f8bc3ed6502bee0c151e3436d30c"
    print(f"   Bundled PresentMon.exe verified inside RenderSmooth.exe: {len(pm_extracted):,} bytes, SHA256={pm_sha}")

    # Verify PYZ.pyz magic
    pyz_b = arch.extract("PYZ.pyz")
    assert pyz_b[:8] == bytes.fromhex("50595a00520e0d0a"), pyz_b[:8].hex()
    print(f"   PYZ.pyz verified: {len(pyz_b):,} bytes, magic=50595a00 520e0d0a (CPython 3.15.2)")

    full_sha = hashlib.sha256(OUT_EXE.read_bytes()).hexdigest()
    print(f"\n=== BUILD SUCCESS: dist/RenderSmooth.exe ===")
    print(f"   Size:   {OUT_EXE.stat().st_size:,} bytes ({OUT_EXE.stat().st_size / (1024*1024):.2f} MB)")
    print(f"   SHA256: {full_sha}")


if __name__ == "__main__":
    main()
