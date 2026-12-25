import pathlib, struct, pefile
REF = pathlib.Path("/home/user/Render-Smooth/dist/GameLoopRenderSmoother-Final.exe")
BOOT_LEN = 0x7a800

def build_vs_version_info(pairs, max_len):
    def pad4(b): return b + b"\x00" * ((4 - len(b) % 4) % 4)
    def u16z(s): return (s + "\x00").encode("utf-16-le")
    def node(key, vlen, vtype, value=b"", children=b""):
        buf = bytearray(struct.pack("<HHH", 0, vlen, vtype)) + bytearray(u16z(key))
        while len(buf) % 4: buf += b"\x00"
        buf += value
        while len(buf) % 4: buf += b"\x00"
        buf += children
        struct.pack_into("<H", buf, 0, len(buf))
        return pad4(bytes(buf))
    ffi = struct.pack("<13I", 0xFEEF04BD, 0x10000, 0x30001, 0, 0x30001, 0, 0x3F, 0, 0x40004, 1, 0, 0, 0)
    strs = b"".join(node(k, len(v) + 1, 1, value=u16z(v)) for k, v in pairs)
    st = node("040904B0", 0, 1, children=strs)
    sfi = node("StringFileInfo", 0, 1, children=st)
    var = node("VarFileInfo", 0, 1, children=node("Translation", 4, 0, value=struct.pack("<HH", 0x409, 1200)))
    root = bytearray(struct.pack("<HHH", 0, len(ffi), 0)) + bytearray(u16z("VS_VERSION_INFO"))
    while len(root) % 4: root += b"\x00"
    root += ffi
    root += sfi
    root += var
    struct.pack_into("<H", root, 0, len(root))
    assert len(root) <= max_len, (len(root), max_len)
    return bytes(root) + b"\x00" * (max_len - len(root))

def patch(out_path):
    data = bytearray(REF.read_bytes()[:BOOT_LEN])
    pe = pefile.PE(data=bytes(data))
    rt = [e for e in pe.DIRECTORY_ENTRY_RESOURCE.entries if e.id == 16][0]
    leaf = rt.directory.entries[0].directory.entries[0].data.struct
    off = pe.get_offset_from_rva(leaf.OffsetToData)
    size = leaf.Size
    pairs = [("CompanyName", "Alpha N"),
             ("FileDescription", "Render Smooth 3.1"),
             ("FileVersion", "3.1.0.0"),
             ("ProductName", "Render Smooth"),
             ("ProductVersion", "3.1.0.0")]
    blob = build_vs_version_info(pairs, size)
    assert off % 4 == 0
    data[off:off + size] = blob
    # Update PE checksum
    pe2 = pefile.PE(data=bytes(data))
    pe2.OPTIONAL_HEADER.CheckSum = pe2.generate_checksum()
    data = bytearray(pe2.write())
    pathlib.Path(out_path).write_bytes(bytes(data))
    print("patched RT_VERSION at", hex(off), "size", size, "checksum", hex(pe2.OPTIONAL_HEADER.CheckSum))

if __name__ == "__main__":
    patch("/tmp/build_rs31/boot_fixed.exe")
