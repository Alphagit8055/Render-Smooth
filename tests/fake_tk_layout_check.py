"""Headless layout check for rendersmooth.py.

Tk is not available in the Linux sandbox, so this installs a stand-in `tkinter`
that records widget creation and enforces Tk's geometry-manager rule: a master
may use pack OR grid for its children, never both (Tk raises TclError
"cannot use geometry manager X inside ...: Y is already managing its content windows").
Running App() against this stand-in catches the os-independent layout crashes
seen on Windows (e.g. the Settings page error).

Usage:  python tests/fake_tk_layout_check.py   (needs psutil; run from repo root)
"""
import importlib
import os
import sys
import types

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TclError(Exception):
    pass


class _Var:
    def __init__(self, master=None, value=None, name=None):
        self._v = value

    def get(self):
        return self._v

    def set(self, v):
        self._v = v


class Widget:
    def __init__(self, master=None, cnf=None, **kw):
        self.master = master
        self._children = []
        self._mgrs = set()        # geometry managers used by this widget's *slaves*
        self._slot = None         # manager used for this widget inside its master
        self._opts = dict(cnf) if isinstance(cnf, dict) else {}
        self._opts.update(kw)
        if master is not None and hasattr(master, "_children"):
            master._children.append(self)

    # ---- geometry managers -------------------------------------------------
    def _use(self, mgr):
        m = self.master
        if m is None or not isinstance(m, Widget):
            return
        other = m._mgrs - {mgr}
        if other:
            raise TclError(
                f"cannot use geometry manager {mgr} inside {m._path()}: "
                f"{sorted(other)[0]} is already managing its content windows")
        m._mgrs.add(mgr)
        self._slot = mgr

    def pack(self, cnf=None, **kw):
        self._use("pack")

    pack_configure = pack

    def grid(self, cnf=None, **kw):
        self._use("grid")

    grid_configure = grid

    def place(self, cnf=None, **kw):
        pass

    def pack_forget(self):
        pass

    def grid_remove(self):
        pass

    def grid_forget(self):
        pass

    def winfo_children(self):
        return list(self._children)

    def winfo_ismapped(self):
        return bool(self._slot)

    def winfo_exists(self):
        return True

    def winfo_width(self):
        return 1000

    winfo_reqwidth = winfo_width
    winfo_height = winfo_width
    winfo_reqheight = winfo_width
    winfo_x = winfo_y = lambda self: 0
    winfo_screenwidth = winfo_width
    winfo_screenheight = winfo_width

    def winfo_toplevel(self):
        w = self
        while isinstance(w.master, Widget):
            w = w.master
        return w

    def _path(self):
        names = []
        w = self
        while w is not None and getattr(w, "master", None) is not None:
            names.append(type(w).__name__.lower())
            w = w.master
        return "." + ".".join(reversed(names or ["root"]))

    # ---- config / bindings / misc -----------------------------------------
    def config(self, cnf=None, **kw):
        if isinstance(cnf, dict):
            self._opts.update(cnf)
        self._opts.update(kw)

    configure = config

    def cget(self, key):
        return self._opts.get(key, "")

    def __getitem__(self, key):
        return self._opts.get(key, "")

    def __setitem__(self, key, value):
        self._opts[key] = value

    def bind(self, *a, **k):
        return "0"

    bind_all = bind

    def unbind(self, *a, **k):
        pass

    def after(self, ms, func=None, *args):
        return "after#0"

    def after_cancel(self, _id):
        pass

    def destroy(self):
        if isinstance(self.master, Widget) and self in self.master._children:
            self.master._children.remove(self)

    def __getattr__(self, name):
        # Any other Tk method (focus_set, title, geometry, yview, create_*, ...) is a no-op.
        if name.startswith("__"):
            raise AttributeError(name)
        if name.startswith("create_"):
            return lambda *a, **k: 1
        return lambda *a, **k: None


def _mk(name, base=Widget):
    return type(name, (base,), {})


Tk = _mk("Tk")
Tk.__init__ = lambda self, *a, **k: (setattr(self, "master", None), setattr(self, "_children", []),
                                     setattr(self, "_mgrs", set()), setattr(self, "_opts", {}),
                                     setattr(self, "_slot", None))[0] and None
Toplevel = _mk("Toplevel")
Frame = _mk("Frame")
Label = _mk("Label")
Button = _mk("Button")
Canvas = _mk("Canvas")
Entry = _mk("Entry")
Text = _mk("Text")
Listbox = _mk("Listbox")
Checkbutton = _mk("Checkbutton")
Radiobutton = _mk("Radiobutton")
Scale = _mk("Scale")
Scrollbar = _mk("Scrollbar")
Menu = _mk("Menu")
LabelFrame = _mk("LabelFrame")
PanedWindow = _mk("PanedWindow")
Spinbox = _mk("Spinbox")
OptionMenu = _mk("OptionMenu")
PhotoImage = _mk("PhotoImage")
PhotoImage.width = lambda self: 64
PhotoImage.height = lambda self: 64
PhotoImage.subsample = lambda self, *a: self
StringVar = IntVar = DoubleVar = BooleanVar = _Var
END = "end"
LEFT, RIGHT, TOP, BOTTOM, BOTH, X, Y, N, S, E, W, NW, NE, SW, SE = (
    "left", "right", "top", "bottom", "both", "x", "y", "n", "s", "e", "w", "nw", "ne", "sw", "se")
NSEW, NS, EW, NONE, HORIZONTAL, VERTICAL = "nsew", "ns", "ew", "none", "horizontal", "vertical"
DISABLED, NORMAL, ACTIVE, HIDDEN = "disabled", "normal", "active", "hidden"
INSERT, SEL, WORD, CHAR, ALL = "insert", "sel", "word", "char", "all"
CENTER, RAISED, SUNKEN, FLAT, RIDGE, GROOVE, SOLID = "center", "raised", "sunken", "flat", "ridge", "groove", "solid"
YES, NO = True, False


def _font_families():
    return ["Segoe UI", "Consolas"]


tkinter = types.ModuleType("tkinter")
for _n, _v in list(globals().items()):
    if not _n.startswith("_") and _n not in ("os", "sys", "types", "importlib", "REPO", "importlib"):
        setattr(tkinter, _n, _v)
tkinter.TclError = TclError
tkinter.Widget = Widget

font_mod = types.ModuleType("tkinter.font")
font_mod.families = _font_families
font_mod.Font = lambda *a, **k: types.SimpleNamespace(measure=lambda s: 8, metrics=lambda *a: 10)
ttk_mod = types.ModuleType("tkinter.ttk")
for _n in ("Frame", "Label", "Button", "Scrollbar", "Style", "Combobox", "Progressbar",
           "Treeview", "Checkbutton", "Entry", "Notebook", "Separator", "Scale"):
    setattr(ttk_mod, _n, _mk("ttk_" + _n))
ttk_mod.Style = _mk("ttk_Style")
fd_mod = types.ModuleType("tkinter.filedialog")
for _n in ("askopenfilename", "asksaveasfilename", "askdirectory"):
    setattr(fd_mod, _n, lambda *a, **k: "")
mb_mod = types.ModuleType("tkinter.messagebox")
for _n in ("showerror", "showinfo", "showwarning", "askyesno", "askokcancel"):
    setattr(mb_mod, _n, lambda *a, **k: True)
tkinter.font, tkinter.ttk, tkinter.filedialog, tkinter.messagebox = font_mod, ttk_mod, fd_mod, mb_mod
sys.modules.update({"tkinter": tkinter, "tkinter.font": font_mod, "tkinter.ttk": ttk_mod,
                    "tkinter.filedialog": fd_mod, "tkinter.messagebox": mb_mod})


def build_app():
    sys.path.insert(0, REPO)
    rs = importlib.import_module("rendersmooth")
    app = rs.App()  # runs the full UI construction (every page builder)
    return rs, app


if __name__ == "__main__":
    try:
        rs, app = build_app()
    except TclError as e:
        print("LAYOUT FAILURE:", e)
        sys.exit(1)
    except Exception as e:  # other startup errors
        import traceback
        traceback.print_exc()
        print("STARTUP FAILURE:", type(e).__name__, e)
        sys.exit(2)
    pages = sorted(getattr(app, "pages", {}).keys())
    print("LAYOUT OK. pages built:", pages)
