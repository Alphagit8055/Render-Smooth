"""Build the Windows PE bootloader for RenderSmooth.exe WITHOUT lief.

Starts from the bootloader bytes of dist/GameLoopRenderSmoother-Final.exe (proven to launch on Windows,
PyInstaller 6.22.3 runw.exe) and rewrites ONLY its .rsrc section:
  * RT_ICON (3) + RT_GROUP_ICON (14): the 7 sizes of assets/logo.ico  -> app icon in Explorer / taskbar / title bar
  * RT_VERSION (16): Render Smooth version info
  * RT_MANIFEST (24): copied byte-for-byte from the proven reference (requireAdministrator, Common-Controls 6)
The resource tree keeps the standard layout: type -> name(id) -> language(0) -> data, IDs sorted ascending,
CodePage 1252, language 0 (same as the reference). Section offsets, sizes and every other PE header
field are unchanged; only the PE checksum is recomputed.
"""
import pathlib
import struct

import pefile

REPO = pathlib.Path(__import__("os").environ.get("RENDERSMOOTH_REPO", pathlib.Path(__file__).resolve().parents[2]))
REF = REPO / "dist" / "GameLoopRenderSmoother-Final.exe"
ICO = REPO / "assets" / "logo.ico"
BOOT_LEN = 0x7A800      # bootloader = first 501,760 bytes of the reference exe (CArchive starts here)
RSRC_RAW = 0x4A600      # .rsrc PointerToRawData in the reference bootloader
RSRC_RAW_SIZE = 0x2FA00  # .rsrc SizeOfRawData
RSRC_RVA = 0x51000      # .rsrc VirtualAddress
FILE_VERSION = "3.1.1.0"


def _pad(b, n=4):
    return b + b"\x00" * ((n - len(b) % n) % n)


def build_version_info(pairs):
    """VS_VERSION_INFO blob (UTF-16LE, every node 4-byte aligned)."""
    def u16z(s):
        return (s + "\x00").encode("utf-16-le")

    def node(key, vlen, vtype, value=b"", children=b""):
        buf = bytearray(struct.pack("<HHH", 0, vlen, vtype)) + bytearray(u16z(key))
        buf = bytearray(_pad(bytes(buf)))
        buf += value
        buf = bytearray(_pad(bytes(buf)))
        buf += children
        struct.pack_into("<H", buf, 0, len(buf))
        return _pad(bytes(buf))

    # VS_FIXEDFILEINFO: 3.1.1.0 (MS=(3<<16)|1, LS=(1<<16)|0)
    ffi = struct.pack("<13I", 0xFEEF04BD, 0x10000, 0x30001, 0x10000, 0x30001, 0x10000, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    strs = b"".join(node(k, len(v) + 1, 1, value=u16z(v)) for k, v in pairs)
    st = node("040904B0", 0, 1, children=strs)
    sfi = node("StringFileInfo", 0, 1, children=st)
    var = node("VarFileInfo", 0, 1, children=node("Translation", 4, 0, value=struct.pack("<HH", 0x409, 1200)))
    root = bytearray(struct.pack("<HHH", 0, len(ffi), 0)) + bytearray(u16z("VS_VERSION_INFO"))
    root = bytearray(_pad(bytes(root)))
    root += ffi
    root += sfi
    root += var
    struct.pack_into("<H", root, 0, len(root))
    return bytes(root)


def parse_ico(path):
    data = path.read_bytes()
    reserved, img_type, count = struct.unpack_from("<HHH", data, 0)
    assert reserved == 0 and img_type == 1 and count >= 1, "not an .ico"
    out = []
    for i in range(count):
        w, h, cc, _res, planes, bits, size, off = struct.unpack_from("<BBBBHHII", data, 6 + i * 16)
        out.append((w, h, cc, planes, bits, data[off:off + size]))
    return out


def build_rsrc(icons, manifest, version):
    """Return the complete .rsrc section bytes (RVA-based offsets relative to RSRC_RVA)."""
    grp = bytearray(struct.pack("<HHH", 0, 1, len(icons)))
    for idx, (w, h, cc, planes, bits, img) in enumerate(icons, start=1):
        grp += struct.pack("<BBBBHHIH", w, h, cc, 0, planes, bits, len(img), idx)

    leaves = [(3, idx, img) for idx, (_w, _h, _c, _p, _b, img) in enumerate(icons, start=1)]
    leaves.append((14, 1, bytes(grp)))
    leaves.append((16, 1, version))
    leaves.append((24, 1, manifest))
    types = sorted({t for t, _n, _d in leaves})

    # --- layout ---------------------------------------------------------------
    pos = 16 + 8 * len(types)                     # root directory
    type_off, name_count = {}, {}
    for t in types:
        names = [n for tt, n, _d in leaves if tt == t]
        assert names == sorted(names)
        type_off[t] = pos
        name_count[t] = len(names)
        pos += 16 + 8 * len(names)
    name_off, data_entry_off = [], []
    for _ in leaves:
        name_off.append(pos); pos += 16 + 8          # name directory with one language entry
    for _ in leaves:
        data_entry_off.append(pos); pos += 16        # IMAGE_RESOURCE_DATA_ENTRY
    data_off = []
    for _t, _n, d in leaves:
        pos = (pos + 7) & ~7
        data_off.append(pos); pos += len(d)
    total = (pos + 7) & ~7
    assert total <= RSRC_RAW_SIZE, f".rsrc needs {total} bytes, raw slot is {RSRC_RAW_SIZE}"

    # --- emit -------------------------------------------------------------------
    out = bytearray(total)

    def dir_hdr(n_id):
        return struct.pack("<IIHHHH", 0, 0, 0, 0, 0, n_id)

    out[0:16] = dir_hdr(len(types))
    for i, t in enumerate(types):
        out[16 + 8 * i: 24 + 8 * i] = struct.pack("<II", t, 0x80000000 | type_off[t])
    for t in types:
        at = type_off[t]
        out[at:at + 16] = dir_hdr(name_count[t])
        k = 0
        for li, (tt, nid, _d) in enumerate(leaves):
            if tt != t:
                continue
            out[at + 16 + 8 * k: at + 24 + 8 * k] = struct.pack("<II", nid, 0x80000000 | name_off[li])
            k += 1
    for li, (_t, _n, d) in enumerate(leaves):
        at = name_off[li]
        out[at:at + 24] = dir_hdr(1) + struct.pack("<II", 0, data_entry_off[li])  # language 0 (neutral)
        out[data_entry_off[li]: data_entry_off[li] + 16] = struct.pack(
            "<IIII", RSRC_RVA + data_off[li], len(d), 1252, 0)
        out[data_off[li]: data_off[li] + len(d)] = d
    return bytes(out), total


def patch(out_path):
    ref_boot = bytearray(REF.read_bytes()[:BOOT_LEN])
    ref_pe = pefile.PE(data=bytes(ref_boot))
    ref_man = None
    for e in ref_pe.DIRECTORY_ENTRY_RESOURCE.entries:
        if e.id == 24:
            leaf = e.directory.entries[0].directory.entries[0].data.struct
            ref_man = ref_pe.get_data(leaf.OffsetToData, leaf.Size)
    assert ref_man and b'requireAdministrator' in ref_man, "reference manifest not found"

    icons = parse_ico(ICO)
    version = build_version_info([
        ("CompanyName", "Alpha N"),
        ("FileDescription", "Render Smooth 3.1"),
        ("FileVersion", FILE_VERSION),
        ("InternalName", "RenderSmooth"),
        ("OriginalFilename", "RenderSmooth.exe"),
        ("ProductName", "Render Smooth"),
        ("ProductVersion", FILE_VERSION),
        ("LegalCopyright", "Alpha N (@Alpha0NemesiSS)"),
    ])
    rsrc, total = build_rsrc(icons, ref_man, version)

    data = bytearray(ref_boot)
    data[RSRC_RAW:RSRC_RAW + RSRC_RAW_SIZE] = rsrc.ljust(RSRC_RAW_SIZE, b"\x00")

    pe = pefile.PE(data=bytes(data))
    # resource directory data-dir size -> new tree size; keep VA
    dd = pe.OPTIONAL_HEADER.DATA_DIRECTORY[2]
    dd.Size = total
    pe.OPTIONAL_HEADER.CheckSum = pe.generate_checksum()
    out = pe.write()
    pathlib.Path(out_path).write_bytes(bytes(out))
    print(f"bootloader rebuilt: .rsrc {total:,} B (slot {RSRC_RAW_SIZE:,} B), icons={len(icons)}, "
          f"checksum=0x{pe.OPTIONAL_HEADER.CheckSum:x}")
    return out_path


if __name__ == "__main__":
    import sys
    patch(sys.argv[1] if len(sys.argv) > 1 else "boot_fixed.exe")
