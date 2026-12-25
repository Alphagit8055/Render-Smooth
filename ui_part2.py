# --------------------------------------------------------------------------- custom nav item
class NavItem(tk.Canvas):
    def __init__(self, master, key, label, icon, command, scale=1.0):
        self._h = max(38, int(46 * scale))
        super().__init__(master, width=220, height=self._h, bg=SIDEBAR,
                         highlightthickness=0, bd=0)
        self.key, self.label, self.icon, self.command = key, label, icon, command
        self.scale = scale
        self.active = False
        self.hover = False
        self._pills = {}
        self._i_dim = icon_photo(icon, max(14, int(17 * scale)), TEXT_DIM)
        self._i_bright = icon_photo(icon, max(14, int(17 * scale)), TEXT_MAIN)
        self.bind("<Button-1>", lambda e: self.command())
        self.bind("<Enter>", self._enter)
        self.bind("<Leave>", self._leave)
        self.bind("<Configure>", lambda e: self.redraw())
        self.redraw()

    def _enter(self, _e=None):
        self.hover = True
        self.configure(cursor="hand2")
        self.redraw()

    def _leave(self, _e=None):
        self.hover = False
        self.configure(cursor="")
        self.redraw()

    def _pill(self, w, h, state):
        key = (w, h, state)
        if key not in self._pills:
            r = max(8, int(14 * self.scale))
            if state == "active":
                img = make_pill(w, h, r, "#4b3d5e", "#33283f", "#6b5680")
            else:
                img = make_pill(w, h, r, SIDEBAR_HOVER, SIDEBAR_HOVER, "#211a2b")
            self._pills[key] = ImageTk.PhotoImage(img)
        return self._pills[key]

    def set_active(self, on):
        if self.active != on:
            self.active = on
            self.redraw()

    def redraw(self):
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 4:
            w = 220
        if h <= 4:
            h = self._h
        self.delete("all")
        if self.active or self.hover:
            self.create_image(0, 0, anchor="nw",
                              image=self._pill(w, h, "active" if self.active else "hover"))
        icon = self._i_bright if (self.active or self.hover) else self._i_dim
        self.create_image(int(18 * self.scale), h // 2, anchor="w", image=icon)
        self.create_text(int(44 * self.scale), h // 2,
                         anchor="w", text=self.label,
                         fill=TEXT_MAIN if self.active else (TEXT_MAIN if self.hover else TEXT_DIM),
                         font=_cf(10.5, self.active))


def _asset_dir():
    """Return bundled assets in the frozen app or beside source files."""
    base = getattr(sys, "_MEIPASS", None)
    return Path(base) / "assets" if base else Path(__file__).resolve().parent / "assets"


BANNER_PATH = _asset_dir() / "header-banner.webp"
BANNER_W = 2172.0
BANNER_H = 724.0
_BANNER_CACHE = {}
_BANNER_SOURCE = None


def _banner_image(w, h):
    global _BANNER_SOURCE
    key = (int(round(w)), int(round(h)))
    cached = _BANNER_CACHE.get(key)
    if cached is not None:
        return cached
    if _BANNER_SOURCE is None:
        _BANNER_SOURCE = Image.open(BANNER_PATH).convert("RGBA")
    img = _BANNER_SOURCE.resize((key[0], key[1]), Image.LANCZOS)
    fh = key[1]
    fade_h = max(6, int(round(fh * 0.2)))
    if fade_h < fh:
        grad = Image.new("RGBA", (key[0], fh), (0, 0, 0, 0))
        d = ImageDraw.Draw(grad)
        for y in range(fh):
            a = int(255 * max(0.0, 1.0 - y / float(max(1, fh - fade_h))))
            d.line([(0, y), (key[0], y)], fill=(0, 0, 0, a))
        img = Image.alpha_composite(img, grad)
    out = Image.new("RGB", (key[0], key[1]), (13, 10, 18))
    out.paste(img, (0, 0))
    out = out.convert("RGB")
    _BANNER_CACHE[key] = out
    return out


# --------------------------------------------------------------------------- GUI
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        _resolve_fonts()
        self.title(f"{APP} {VERSION}  ·  by {DEV}")
        self.geometry("1310x870")
        self.minsize(1180, 800)
        self.configure(fg_color=BG_OUTER)

        try:
            self.scale = ctk.ScalingTracker.get_window_scaling(self)
        except Exception:
            self.scale = 1.0

        self.q = queue.Queue()
        self.findings, self.exes, self.booster = [], [], None
        self.hist_total = deque(maxlen=300)
        self.hist_eng = deque(maxlen=300)
        self.live = {"total": 0.0, "ram": 0.0, "eng_cpu": 0.0, "eng_n": 0,
                     "eng_mem": 0, "hitches": 0, "worst": 0, "boosted": 0, "lowered": 0}
        self._seeded = False
        self._ui_ready = False
        self._boosting = False
        self._closing = False
        self._stop = threading.Event()
        self._health_photo = None
        self._health_size = None
        self._health_job = None
        self._bg_job = None
        self._bg_photo = None
        self._bg_rendering = False
        self._bg_size = None
        self._banner_job = None
        self._banner_photo = None
        self._smooth_job = None
        self._scroll_vel = 0.0
        self._scroll_pos = 0.0
        self._chart_geom = None
        self._chart_mouse = None
        self._chart_job = None
        self._reco_job = None
        self._reco_canvas = None
        self._reco_photo = None
        self._reco_btn = None
        self._reco_hover = False
        self._range_job = None
        self.chart_range = 60
        self.check_tab = "all"
        self.auto_boost_var = ctk.BooleanVar(value=False)
        self.fix_vars = {}
        self.nav_items = {}
        self.views = {}
        self.settings = _load_settings()
        self.auto_boost_var.set(bool(self.settings.get("auto_boost", False)))

        user = os.environ.get("USERNAME", "Alpha").split("\\")[-1] or "Alpha"
        self.user = user.title() if user.isupper() else user

        self._build()
        self.update_idletasks()
        apply_window_chrome(self)
        ico = ensure_app_icon()
        if ico:
            try:
                self.iconbitmap(default=str(ico))
            except Exception:
                try:
                    self.iconbitmap(str(ico))
                except Exception:
                    pass
            try:
                icon_image = Image.open(ico).convert("RGBA")
                icon_image.thumbnail((64, 64), Image.Resampling.LANCZOS)
                self._window_icon = ImageTk.PhotoImage(icon_image)
                self.iconphoto(True, self._window_icon)
            except Exception:
                pass

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(80, self._initial)
        self.after(120, self._poll)
        self.run_diagnosis()
        threading.Thread(target=self._sampler, daemon=True).start()
        if self.settings.get("auto_boost"):
            self.after(1800, self._auto_boost)

    # ---- shell ------------------------------------------------------------
    def _build(self):
        self.bg_canvas = tk.Canvas(self, bg=BG_OUTER, highlightthickness=0, bd=0)
        self.bg_canvas.place(x=0, y=0, relwidth=1, relheight=1)
        self.bg_canvas.bind("<Configure>", self._on_bg_resize)

        self.container = ctk.CTkFrame(self, fg_color=CONTAINER, corner_radius=0,
                                      border_width=0)
        self.container.pack(padx=FRAME_INSET, pady=FRAME_INSET,
                            fill="both", expand=True)
        self.container.grid_columnconfigure(0, minsize=256, weight=0)
        self.container.grid_columnconfigure(1, weight=1)
        self.container.grid_rowconfigure(0, weight=1)

        self._build_sidebar()
        self._build_content()

    def _on_bg_resize(self, _e=None):
        if self._bg_job:
            try:
                self.after_cancel(self._bg_job)
            except Exception:
                pass
        self._bg_job = self.after(180, self._draw_backdrop)

    def _draw_backdrop(self):
        self._bg_job = None
        w, h = self.bg_canvas.winfo_width(), self.bg_canvas.winfo_height()
        if w < 40 or h < 40:
            return
        if self._bg_size == (w, h) and self._bg_photo is not None:
            return
        if self._bg_rendering:
            return
        self._bg_rendering = True
        threading.Thread(target=self._render_backdrop, args=(w, h), daemon=True).start()

    def _render_backdrop(self, w, h):
        """Render the expensive backdrop off the UI thread."""
        try:
            self.q.put(("backdrop", w, h, make_backdrop(w, h)))
        except Exception as exc:
            self.q.put(("backdrop_error", str(exc)))

    def _on_banner_resize(self, _e=None):
        if self._banner_job:
            try:
                self.after_cancel(self._banner_job)
            except Exception:
                pass
        self._banner_job = self.after(320, self._banner_tick)

    def _banner_tick(self):
        self._banner_job = None
        try:
            w = self.banner_canvas.winfo_width()
            if w < 60:
                return
            self._draw_banner(int(w))
        except Exception:
            pass

    def _draw_banner(self, w=None):
        try:
            if w is None:
                w = self.banner_canvas.winfo_width()
            w = int(w)
            if w < 60:
                return
            h = max(40, int(round(w * BANNER_H / BANNER_W * self.scale)))
            img = _banner_image(w, h)
            self._banner_photo = ImageTk.PhotoImage(img)
            self.banner_canvas.delete("all")
            self.banner_canvas.create_image(0, 0, anchor="nw", image=self._banner_photo)
        except Exception:
            pass

    # ---- smooth scrolling ------------------------------------------------------
    def _on_smooth_scroll(self, e, scrollable=None):
        try:
            target = scrollable or self.diag_scroll
            cv = target._parent_canvas
            delta = int(getattr(e, "delta", 0))
            # Match Windows' conventional 20-line wheel step per 120-delta notch.
            units = -int(delta / 6)
            if units == 0 and delta:
                units = -1 if delta > 0 else 1
            if units:
                cv.yview_scroll(units, "units")
        except Exception:
            return None
        return "break"

    def _bind_scroll_tree(self, widget, scrollable):
        """Route wheel input from nested labels and cards to their scroll canvas."""
        try:
            if not getattr(widget, "_glrs_wheel_bound", False):
                widget.bind(
                    "<MouseWheel>",
                    lambda event, target=scrollable: self._on_smooth_scroll(event, target),
                    add="+",
                )
                widget._glrs_wheel_bound = True
        except Exception:
            pass
        for child in widget.winfo_children():
            self._bind_scroll_tree(child, scrollable)

    def _build_sidebar(self):
        sb = ctk.CTkFrame(self.container, fg_color=SIDEBAR, corner_radius=22)
        sb.grid(row=0, column=0, sticky="nsew", padx=(14, 0), pady=14)

        logo = ctk.CTkFrame(sb, fg_color="transparent")
        logo.pack(fill="x", padx=20, pady=(24, 26))
        mark = ctk.CTkLabel(logo, text="", image=ctk.CTkImage(
            light_image=make_logo(38), dark_image=make_logo(38), size=(38, 38)))
        mark.pack(side="left")
        ltxt = ctk.CTkFrame(logo, fg_color="transparent")
        ltxt.pack(side="left", padx=(10, 0))
        ShinyLabel(ltxt, "GameLoop", 14, SIDEBAR, weight="bold").pack(anchor="w")
        ctk.CTkLabel(ltxt, text="Render Smoother", font=_font(8.5),
                     text_color=TEXT_DIM).pack(anchor="w")

        nav = [("dashboard", "Dashboard", "home"),
               ("diagnose", "Diagnosis", "pulse"),
               ("fixes", "Fixes", "sliders"),
               ("live", "Live Boost", "bolt"),
               ("log", "Activity Log", "terminal")]
        for key, label, icon in nav:
            item = NavItem(sb, key, label, icon, lambda k=key: self._switch_view(k), self.scale)
            item.pack(fill="x", padx=14, pady=1)
            self.nav_items[key] = item

        bottom = ctk.CTkFrame(sb, fg_color="transparent")
        bottom.pack(side="bottom", fill="x", padx=14, pady=(0, 14))

        if IS_WIN and not is_admin():
            notice = ctk.CTkFrame(bottom, fg_color="#171020", corner_radius=14,
                                  border_width=1, border_color="#33273f")
            notice.pack(fill="x", pady=(0, 12))
            ctk.CTkLabel(notice, text="LIMITED MODE", font=_font(8, True),
                         text_color=WARN).pack(anchor="w", padx=12, pady=(10, 1))
            ctk.CTkLabel(notice, text="Some fixes need admin rights.",
                         font=_font(8.5), text_color=TEXT_DIM,
                         wraplength=170, justify="left").pack(anchor="w", padx=12)
            ctk.CTkButton(notice, text="Restart as administrator", command=self._admin,
                          fg_color="transparent", hover_color="#221a2b", text_color=ACCENT,
                          height=24, corner_radius=8, anchor="w",
                          font=_font(8.5, True)).pack(fill="x", padx=8, pady=(2, 7))

        for key, label, icon in (("settings", "Settings", "gear"),
                                 ("support", "Support", "info")):
            item = NavItem(bottom, key, label, icon, lambda k=key: self._switch_view(k), self.scale)
            item.pack(fill="x", pady=1)
            self.nav_items[key] = item

        ctk.CTkLabel(bottom, text=f"Version {VERSION}", font=_font(8),
                     text_color=TEXT_FAINT).pack(anchor="w", padx=20, pady=(10, 0))
        credit = ctk.CTkFrame(bottom, fg_color="transparent")
        credit.pack(fill="x", padx=20, pady=(3, 0))
        ctk.CTkLabel(credit, text="", image=icon_ctk("send", 11, TEXT_FAINT)).pack(
            side="left")
        ctk.CTkLabel(credit, text=f" {DEV}", font=_font(8),
                     text_color=TEXT_FAINT).pack(side="left")
        link = ctk.CTkLabel(credit, text=TELEGRAM, font=_font(8),
                            text_color=TEXT_DIM, cursor="hand2")
        link.pack(side="left", padx=(6, 0))
        link.bind("<Button-1>", self._open_telegram)

    def _build_content(self):
        content = ctk.CTkFrame(self.container, fg_color="transparent")
        content.grid(row=0, column=1, sticky="nsew", padx=(20, 24), pady=(0, 20))

        # header
        header = ctk.CTkFrame(content, fg_color="transparent")
        header.pack(fill="x", pady=(22, 6))
        left = ctk.CTkFrame(header, fg_color="transparent")
        left.pack(side="left", anchor="n")
        wl = ctk.CTkFrame(left, fg_color="transparent")
        wl.pack(anchor="w")
        ShinyLabel(wl, [("Welcome, ", "#b3a4c6", "#8a7c9f"),
                        (self.user, "#ffffff", "#e3ccff")],
                   22, CONTAINER, weight="semibold").pack(anchor="w")
        ctk.CTkLabel(left, text="Here's your GameLoop render overview",
                     font=_font(9.5), text_color=TEXT_DIM).pack(anchor="w", pady=(1, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.pack(side="right", anchor="n", pady=(2, 0))

        def icon_btn(name, cmd, tip):
            b = ctk.CTkButton(right, text="", image=icon_ctk(name, 16, TEXT_MAIN),
                              command=cmd, width=38, height=38, corner_radius=19,
                              fg_color="#17111f", hover_color="#201827",
                              border_width=1, border_color=BORDER)
            b.pack(side="left", padx=4)
            return b

        self.btn_bell = icon_btn("bell", lambda: self._switch_view("diagnose"), "Issues")
        icon_btn("gear", lambda: self._switch_view("settings"), "Settings")
        av = ctk.CTkLabel(right, text="", image=ctk.CTkImage(
            light_image=make_avatar(42, self.user[:1]),
            dark_image=make_avatar(42, self.user[:1]), size=(42, 42)))
        av.pack(side="left", padx=(10, 8))
        ut = ctk.CTkFrame(right, fg_color="transparent")
        ut.pack(side="left")
        ctk.CTkLabel(ut, text=self.user, font=_font(9.5, True),
                     text_color=TEXT_MAIN).pack(anchor="w")
        ctk.CTkLabel(ut, text=("Administrator" if is_admin() else "Standard user") +
                     "  ·  Windows", font=_font(8), text_color=TEXT_FAINT).pack(anchor="w")

        # header banner
        self.banner_canvas = tk.Canvas(content, bg="#0d0a12", highlightthickness=0, bd=0)
        self.banner_canvas.pack(fill="x", pady=(12, 2))
        self.banner_canvas.bind("<Configure>", self._on_banner_resize)
        self._draw_banner()

        self.view_area = ctk.CTkFrame(content, fg_color="transparent")
        self.view_area.pack(fill="both", expand=True)
        self.view_area.grid_columnconfigure(0, weight=1)
        self.view_area.grid_rowconfigure(0, weight=1)

        self._build_dashboard()
        self._build_diagnose()
        self._build_fixes()
        self._build_live()
        self._build_log()
        self._build_settings()
        self._build_support()
        self._switch_view("dashboard")

    # ---- common bits ------------------------------------------------------
    def _card(self, parent, **kw):
        kw.setdefault("fg_color", CARD)
        kw.setdefault("corner_radius", 20)
        kw.setdefault("border_width", 1)
        kw.setdefault("border_color", BORDER)
        return ctk.CTkFrame(parent, **kw)

    def _primary(self, parent, text, cmd, width=140, height=38):
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=height,
                             corner_radius=height // 2, fg_color=ACCENT,
                             hover_color="#f7edff", text_color=DARK_TEXT,
                             font=_font(9, True))

    def _ghost(self, parent, text, cmd, width=120, height=38):
        return ctk.CTkButton(parent, text=text, command=cmd, width=width, height=height,
                             corner_radius=height // 2, fg_color="transparent",
                             hover_color="#191121", border_width=1,
                             border_color=BORDER, text_color=TEXT_MAIN, font=_font(9))

    def _nav_active(self, key):
        for k, item in self.nav_items.items():
            item.set_active(k == key)

    def _switch_view(self, key):
        if key not in self.views:
            return
        self._nav_active(key)
        for v in self.views.values():
            v.grid_remove()
        self.views[key].grid(row=0, column=0, sticky="nsew")
        # header banner only on the dashboard section
        if key == "dashboard":
            try:
                self.banner_canvas.pack(fill="x", pady=(12, 2), before=self.view_area)
                self.after_idle(self._draw_banner)
            except Exception:
                pass
        else:
            try:
                self.banner_canvas.pack_forget()
            except Exception:
                pass
        if key == "dashboard" and self._ui_ready:
            self.after(120, self._draw_health)
            self.after(180, self._draw_chart)
            self.after(240, self._draw_live_graph)
        elif key == "live":
            self.after(30, lambda: self._draw_live_graph())
