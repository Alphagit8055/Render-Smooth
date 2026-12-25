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
