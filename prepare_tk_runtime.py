"""Locate Tcl/Tk data for PyInstaller, including Python's zipped Tcl 9 files."""

from __future__ import annotations

import sys
import zipfile
from pathlib import Path


def main() -> int:
    """Print TCL_LIBRARY and TK_LIBRARY values for the caller's build shell."""
    prefix = Path(sys.prefix)
    tcl_root = prefix / "tcl"
    output_root = Path(__file__).resolve().parent / ".tk_runtime"

    tcl_archives = sorted(tcl_root.glob("libtcl*.zip"))
    tk_archives = sorted(tcl_root.glob("libtk*.zip"))
    if tcl_archives and tk_archives:
        output_root.mkdir(parents=True, exist_ok=True)
        for archive in (*tcl_archives, *tk_archives):
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(output_root)
        tcl_library = output_root / "tcl_library"
        tk_library = output_root / "tk_library"
    else:
        tcl_matches = list(tcl_root.glob("tcl*/init.tcl"))
        tk_matches = list(tcl_root.glob("tk*/tk.tcl"))
        if not tcl_matches or not tk_matches:
            print("Could not locate Tcl/Tk script libraries under " + str(tcl_root), file=sys.stderr)
            return 1
        tcl_library = tcl_matches[0].parent
        tk_library = tk_matches[0].parent

    if not (tcl_library / "init.tcl").is_file() or not (tk_library / "tk.tcl").is_file():
        print("Tcl/Tk data files are incomplete.", file=sys.stderr)
        return 1

    print(f"TCL_LIBRARY={tcl_library.resolve()}")
    print(f"TK_LIBRARY={tk_library.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
