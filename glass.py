"""Windows window glass for Render Smooth (stdlib ctypes only, no third-party packages).

Inlined into the frozen script by tools/windows_build/make_app_script.py together with web_app.py and
rs_core.py. No future-import line here (it is inlined mid-script), and import only standard-library modules that
the build bundles (ctypes, ctypes.wintypes, sys).

Modes:
  acrylic-system  Windows 11 22H2+ (build 22621+): DWM system backdrop, transient window (Acrylic).
  mica            Windows 11 22000+: DWM system backdrop, main window (Mica).
  acrylic         Windows 10 1803+ (17134+): undocumented accent policy, acrylic blur with tint.
  blur            Any older build with accent policy: plain blur behind the window.
  off             No backdrop; the window keeps its solid look.
"""
import ctypes
import sys
from ctypes import wintypes as _wt

GLASS_MODES = ("auto", "mica", "acrylic-system", "acrylic", "blur", "off")
GLASS_DEFAULT_MODE = "auto"
GLASS_DEFAULT_TINT = (8, 5, 12)   # RGB of the tint over the glass (near-black)
GLASS_DEFAULT_ALPHA = 0.55        # tint strength, 0..1

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_WINDOW_CORNER_PREFERENCE = 33
_DWMWA_SYSTEMBACKDROP_TYPE = 38
_DWMSBT_NONE, _DWMSBT_MAINWINDOW, _DWMSBT_TRANSIENTWINDOW = 1, 2, 3
_DWMWCP_ROUND = 2
_WCA_ACCENT_POLICY = 19
_ACCENT_DISABLED, _ACCENT_BLUR, _ACCENT_ACRYLIC = 0, 3, 4
_WM_ACTIVATE = 0x0006
_WM_ERASEBKGND = 0x0014
_GWLP_WNDPROC = -4
_GCLP_HBRBACKGROUND = -10


class _Margins(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


class _AccentPolicy(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class _WindowCompositionData(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


# IID_ICoreWebView2Controller2 {c979903e-d4ca-4228-92eb-47ee3fa96eab} in GUID byte order.
_CTRL2_IID = (ctypes.c_ubyte * 16)(0x3e, 0x90, 0x79, 0xc9, 0xca, 0xd4, 0x28, 0x42,
                                   0x92, 0xeb, 0x47, 0xee, 0x3f, 0xa9, 0x6e, 0xab)
_CTRL2_PUT_DEFAULT_BACKGROUND_COLOR = 27  # ICoreWebView2Controller2 (QueryInterface first), verified in WebView2.h


def glass_build():
    """Windows build number, or 0 when this is not Windows."""
    try:
        return int(sys.getwindowsversion().build)
    except AttributeError:
        return 0


def glass_resolve(mode, build):
    """The mode that will actually run on `build`. Pure: makes no Windows calls, so it can be tested anywhere."""
    if mode not in GLASS_MODES:
        mode = GLASS_DEFAULT_MODE
    if build <= 0 or mode == "off":
        return "off"
    if mode == "auto":
        mode = "acrylic-system" if build >= 22621 else "acrylic"
    if mode == "mica":
        if build >= 22000:
            return "mica"
        mode = "acrylic"
    if mode == "acrylic-system":
        if build >= 22621:
            return "acrylic-system"
        mode = "acrylic"
    if mode == "acrylic":
        return "acrylic" if build >= 17134 else "blur"
    return "blur"


def _ftype(ctypes_mod):
    return getattr(ctypes_mod, "WINFUNCTYPE", ctypes_mod.CFUNCTYPE)


def _com_call(ptr, index, restype, argtypes, *args):
    """Call COM method `index` of the object at `ptr`."""
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    proto = _ftype(ctypes)(restype, ctypes.c_void_p, *argtypes)
    return proto(vtbl[index])(ptr, *args)


def _webview_colour(transparent):
    """COREWEBVIEW2_COLOR is {BYTE A, R, G, B} in memory. As a little-endian uint32 that is A | R<<8 | G<<16 | B<<24.
    (The GradientColor of the accent policy is a different layout: AABBGGRR, see _argb.)"""
    if transparent:
        return 0x00000000
    a, r, g, b = 0xFF, 0x0B, 0x07, 0x14  # opaque page colour #0B0714
    return a | (r << 8) | (g << 16) | (b << 24)


def _argb(alpha, tint):
    """GradientColor is AABBGGRR."""
    a = max(0, min(255, int(round(float(alpha) * 255))))
    r, g, b = (max(0, min(255, int(c))) for c in tint)
    return (a << 24) | (b << 16) | (g << 8) | r


class WindowGlass:
    """Owns the window's backdrop state. Create it on the UI thread (the thread that owns the window)."""

    def __init__(self, hwnd, controller_ptr, build=None):
        self.hwnd = hwnd
        self.controller = controller_ptr
        self.build = glass_build() if build is None else int(build)
        self.mode = "off"
        self.tint = GLASS_DEFAULT_TINT
        self.alpha = GLASS_DEFAULT_ALPHA
        self.last = {}                  # last HRESULTs, for the log
        self._keep = []                 # ctypes callbacks and structs must stay referenced
        self._orig_proc = None
        self._orig_brush = None
        self._ctrl2 = None
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._dwm = ctypes.WinDLL("dwmapi")
        u = self._user32
        u.SetWindowCompositionAttribute.argtypes = [_wt.HWND, ctypes.c_void_p]
        u.SetWindowCompositionAttribute.restype = ctypes.c_int
        self._set_long = getattr(u, "SetWindowLongPtrW", None) or u.SetWindowLongW
        self._set_long.restype = ctypes.c_void_p
        self._set_long.argtypes = [_wt.HWND, ctypes.c_int, ctypes.c_void_p]
        self._get_class = getattr(u, "GetClassLongPtrW", None) or u.GetClassLongW
        self._get_class.restype = ctypes.c_void_p
        self._get_class.argtypes = [_wt.HWND, ctypes.c_int]
        self._set_class = getattr(u, "SetClassLongPtrW", None) or u.SetClassLongW
        self._set_class.restype = ctypes.c_void_p
        self._set_class.argtypes = [_wt.HWND, ctypes.c_int, ctypes.c_void_p]
        u.CallWindowProcW.argtypes = [ctypes.c_void_p, _wt.HWND, ctypes.c_uint, _wt.WPARAM, _wt.LPARAM]
        u.CallWindowProcW.restype = ctypes.c_ssize_t
        self._dwm.DwmSetWindowAttribute.argtypes = [_wt.HWND, _wt.DWORD, ctypes.c_void_p, _wt.DWORD]
        self._dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        self._dwm.DwmExtendFrameIntoClientArea.argtypes = [_wt.HWND, ctypes.c_void_p]
        self._dwm.DwmExtendFrameIntoClientArea.restype = ctypes.c_long

    # ---- low level
    def _dwm_set(self, attr, value):
        v = ctypes.c_int(value)
        return self._dwm.DwmSetWindowAttribute(self.hwnd, attr, ctypes.addressof(v), ctypes.sizeof(v))

    def _extend(self, on):
        m = _Margins(-1, -1, -1, -1) if on else _Margins(0, 0, 0, 0)
        return self._dwm.DwmExtendFrameIntoClientArea(self.hwnd, ctypes.addressof(m))

    def _accent(self, state):
        policy = _AccentPolicy(state, 0, _argb(self.alpha, self.tint), 0)
        data = _WindowCompositionData(_WCA_ACCENT_POLICY, ctypes.addressof(policy), ctypes.sizeof(policy))
        return self._user32.SetWindowCompositionAttribute(self.hwnd, ctypes.addressof(data))

    def _subclass(self):
        if self._orig_proc is not None:
            return
        proto = _ftype(ctypes)(ctypes.c_ssize_t, _wt.HWND, ctypes.c_uint, _wt.WPARAM, _wt.LPARAM)

        def wndproc(hwnd, msg, wp, lp):
            try:
                if msg == _WM_ERASEBKGND and self.mode != "off":
                    return 1  # the glass paints the background
                result = self._user32.CallWindowProcW(self._orig_proc, hwnd, msg, wp, lp)
                if msg == _WM_ACTIVATE and self.mode in ("acrylic", "blur"):
                    self._accent(_ACCENT_ACRYLIC if self.mode == "acrylic" else _ACCENT_BLUR)  # Win10 freezes on deactivate
                return result
            except Exception:
                return self._user32.DefWindowProcW(hwnd, msg, wp, lp)

        cb = proto(wndproc)
        self._keep.append(cb)
        self._orig_proc = self._set_long(self.hwnd, _GWLP_WNDPROC, ctypes.cast(cb, ctypes.c_void_p).value)
        self._orig_brush = self._get_class(self.hwnd, _GCLP_HBRBACKGROUND)
        self._set_class(self.hwnd, _GCLP_HBRBACKGROUND, None)  # no class brush: nothing opaque is painted

    def _unsubclass(self):
        if self._orig_proc is None:
            return
        self._set_long(self.hwnd, _GWLP_WNDPROC, self._orig_proc)
        self._set_class(self.hwnd, _GCLP_HBRBACKGROUND, self._orig_brush)
        self._orig_proc = None

    # ---- public
    def set_tint(self, tint, alpha):
        self.tint = tuple(int(c) for c in tint)
        self.alpha = max(0.0, min(1.0, float(alpha)))

    def apply(self, mode):
        """Turn the requested mode on (or off). Returns the resolved mode."""
        resolved = glass_resolve(mode, self.build)
        if resolved == "off":
            return self.disable()
        self._subclass()
        self.last = {}
        self.last["extend"] = self._extend(True)
        self.last["dark"] = self._dwm_set(_DWMWA_USE_IMMERSIVE_DARK_MODE, 1)
        self.last["corner"] = self._dwm_set(_DWMWA_WINDOW_CORNER_PREFERENCE, _DWMWCP_ROUND)
        if resolved in ("acrylic-system", "mica"):
            self._accent(_ACCENT_DISABLED)
            self.last["backdrop"] = self._dwm_set(_DWMWA_SYSTEMBACKDROP_TYPE,
                                                  _DWMSBT_TRANSIENTWINDOW if resolved == "acrylic-system"
                                                  else _DWMSBT_MAINWINDOW)
            if any(hr < 0 for hr in (self.last["extend"], self.last["dark"],
                                     self.last["corner"], self.last["backdrop"])):
                self._dwm_set(_DWMWA_SYSTEMBACKDROP_TYPE, _DWMSBT_NONE)
                resolved = "acrylic"
                self.last["accent_fallback"] = self._accent(_ACCENT_ACRYLIC)
        else:
            self._dwm_set(_DWMWA_SYSTEMBACKDROP_TYPE, _DWMSBT_NONE)
            self.last["accent"] = self._accent(_ACCENT_ACRYLIC if resolved == "acrylic" else _ACCENT_BLUR)
        self.mode = resolved
        return resolved

    def set_web_transparent(self, transparent):
        """WebView2 default background alpha 0 (transparent) or the opaque page colour. Returns the HRESULT."""
        if self._ctrl2 is None:
            out = ctypes.c_void_p()
            hr = _com_call(self.controller, 0, ctypes.c_long, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                           ctypes.addressof(_CTRL2_IID), ctypes.byref(out))  # QueryInterface
            self.last["qi_ctrl2"] = hr
            if hr < 0 or not out.value:
                return hr
            self._ctrl2 = out.value
        colour = _webview_colour(transparent)
        hr = _com_call(self._ctrl2, _CTRL2_PUT_DEFAULT_BACKGROUND_COLOR, ctypes.c_long, [ctypes.c_uint32], colour)
        self.last["web_bg"] = hr
        return hr

    def disable(self):
        """Restore the solid look: no accent, no backdrop, zero margins, original class brush and window proc."""
        self._accent(_ACCENT_DISABLED)
        self._dwm_set(_DWMWA_SYSTEMBACKDROP_TYPE, _DWMSBT_NONE)
        self._extend(False)
        self._unsubclass()
        self.mode = "off"
        return "off"


def enable_glass(hwnd, controller_ptr, mode, tint=GLASS_DEFAULT_TINT, alpha=GLASS_DEFAULT_ALPHA, build=None):
    """Create the glass object for a window and apply `mode`. Call apply()/disable() later to change it."""
    g = WindowGlass(hwnd, controller_ptr, build)
    g.set_tint(tint, alpha)
    g.apply(mode)
    return g
