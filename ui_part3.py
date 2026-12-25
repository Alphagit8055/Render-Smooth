    # ===================== DASHBOARD =====================
    def _build_dashboard(self):
        frame = ctk.CTkScrollableFrame(
            self.view_area, fg_color="transparent",
            scrollbar_button_color="#2a2134", scrollbar_button_hover_color="#3a2e48")
        self.views["dashboard"] = frame
        for c in range(3):
            frame.grid_columnconfigure(c, weight=1, uniform="dash")
        frame.grid_rowconfigure(0, weight=1, minsize=150)
        frame.grid_rowconfigure(1, weight=1, minsize=170)
        frame.grid_rowconfigure(2, weight=2, minsize=160)

        self.health_canvas = tk.Canvas(frame, bg=CONTAINER, highlightthickness=0, bd=0,
                                       width=300, height=160)
        self.health_canvas.grid(row=0, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        self.health_canvas.bind("<Configure>", self._on_health_config)

        self._build_checks(frame)
        self._build_metrics(frame)
        self._build_reco(frame)
        self._build_chart(frame)
        self._bind_scroll_tree(frame, frame)

    # ---- glass health card ------------------------------------------------
    def _on_health_config(self, _e=None):
        if self._health_job:
            try:
                self.after_cancel(self._health_job)
            except Exception:
                pass
        self._health_job = self.after(80, self._draw_health)

    def _health_values(self):
        if not self.findings:
            return "--", "Running first scan...", TEXT_FAINT
        bad = sum(f["sev"] == "BAD" for f in self.findings)
        warn = sum(f["sev"] == "WARN" for f in self.findings)
        score = max(35, 100 - 18 * bad - 7 * warn)
        if score >= 85:
            col = SUCCESS
        elif score >= 65:
            col = WARN
        else:
            col = DANGER
        n = bad + warn
        cap = (f"{n} check{'s' if n != 1 else ''} need attention" if n
               else "All checks passed")
        return str(score), cap, col

    def _refresh_health(self):
        self._health_vals = self._health_values()
        self._draw_health()

    def _draw_health(self):
        self._health_job = None
        c = getattr(self, "health_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40 or h < 40:
            return
        if (w, h) != self._health_size or self._health_photo is None:
            self._health_photo = ImageTk.PhotoImage(make_glass(w, h, 20))
            self._health_size = (w, h)
        score, cap, col = getattr(self, "_health_vals", self._health_values())
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._health_photo)
        if not hasattr(self, "_health_title_photo"):
            self._health_title_photo = ImageTk.PhotoImage(text_image(
                [("Render Health", "#ffffff", "#d9bdff")], _sz(10.5),
                weight="bold", glow_alpha=72, pad=3))
        c.create_image(22, 18, anchor="nw", image=self._health_title_photo)
        round_rect(c, w - 78, 15, w - 16, 39, 12,
                   fill="#2b2135", outline="#4b3c5c")
        c.create_oval(w - 66, 25, w - 60, 31, fill=col, outline="")
        c.create_text(w - 55, 27, text="Live", anchor="w", fill=TEXT_MAIN,
                      font=_cf(8.5))
        if score != "--":
            key = ("score", score)
            if getattr(self, "_score_key", None) != key:
                self._score_photo = ImageTk.PhotoImage(text_image(
                    [(score, "#ffffff", "#e8d3ff")], _sz(28),
                    display=True, weight="xbold", glow_alpha=85, pad=4))
                self._score_key = key
            c.create_image(19, h - 29, anchor="sw", image=self._score_photo)
            c.create_text(20 + self._score_photo.width(), h - 30,
                          text="%", anchor="sw", fill=TEXT_DIM,
                          font=_cf(12, True))
        else:
            c.create_text(22, h - 30, text=score, anchor="sw",
                          fill=TEXT_MAIN, font=_cf(28, True, True))
        c.create_text(23, h - 12, text=cap, anchor="sw", fill=TEXT_DIM,
                      font=_cf(8.5, weight="medium"))

    # ---- top checks (watchlist) ------------------------------------------
    def _build_checks(self, parent):
        card = self._card(parent)
        card.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(0, 12), pady=(0, 12))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 8))
        ShinyLabel(head, "Top Checks", 11, CARD, weight="bold").pack(side="left")
        self.checks_count = ctk.CTkLabel(head, text="scanning", font=_font(8),
                                         text_color=TEXT_FAINT)
        self.checks_count.pack(side="right")

        tabs = ctk.CTkFrame(card, fg_color="transparent")
        tabs.pack(fill="x", padx=14, pady=(0, 8))
        self.check_tabs = {}
        for key, label in (("all", "All"), ("issues", "Issues"), ("passed", "Passed")):
            b = ctk.CTkButton(tabs, text=label, width=62, height=28, corner_radius=14,
                              fg_color="transparent", hover_color="#1c1424",
                              border_width=1, border_color=BORDER,
                              text_color=TEXT_DIM, font=_font(8.5),
                              command=lambda k=key: self._set_check_tab(k))
            b.pack(side="left", padx=(0, 6))
            self.check_tabs[key] = b

        self.checks_body = ctk.CTkFrame(card, fg_color="transparent")
        ctk.CTkButton(card, text="View full report", image=icon_ctk("arrow_ur", 10, TEXT_DIM),
                      compound="right", command=lambda: self._switch_view("diagnose"),
                      fg_color="transparent", hover_color="#160f1e", anchor="w",
                      text_color=TEXT_DIM, height=28, corner_radius=8,
                      font=_font(8.5)).pack(side="bottom", fill="x", padx=14, pady=(0, 8))
        self.checks_body.pack(fill="both", expand=True, padx=10, pady=(0, 2))
        self._set_check_tab("all")

    def _set_check_tab(self, key):
        self.check_tab = key
        for k, b in self.check_tabs.items():
            on = (k == key)
            b.configure(fg_color="#e9dcf5" if on else "transparent",
                        text_color=DARK_TEXT if on else TEXT_DIM,
                        hover_color="#f4eaff" if on else "#1c1424",
                        border_width=0 if on else 1, border_color=BORDER,
                        font=_font(8.5, on))
        self._refresh_checks()

    def _refresh_checks(self):
        body = getattr(self, "checks_body", None)
        if body is None:
            return
        for w in body.winfo_children():
            w.destroy()
        order = {"BAD": 0, "WARN": 1, "OK": 2, "INFO": 3}
        items = list(self.findings)
        if self.check_tab == "issues":
            items = [f for f in items if f["sev"] in ("BAD", "WARN")]
        elif self.check_tab == "passed":
            items = [f for f in items if f["sev"] == "OK"]
        items = [f for f in items if f["title"].lower() != "windows"]
        items.sort(key=lambda f: order.get(f["sev"], 9))
        items = items[:5]
        try:
            self.checks_count.configure(text=f"{len(items)} shown")
        except Exception:
            pass
        if not items:
            ctk.CTkLabel(body, text="Nothing here yet.\nRun a scan to fill this list.",
                         font=_font(9), text_color=TEXT_FAINT, justify="left").pack(
                anchor="w", padx=10, pady=18)
            self._bind_scroll_tree(self.views["dashboard"], self.views["dashboard"])
            return
        for f in items:
            sev = f["sev"]
            short, fg, bg = SEV_META.get(sev, SEV_META["INFO"])
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", pady=2)
            ctk.CTkButton(row, text=short, command=lambda: self._switch_view("diagnose"),
                          width=52, height=23, corner_radius=11, fg_color=bg,
                          hover_color=bg, text_color=fg, font=_font(7.5, True)).pack(
                side="right", padx=(4, 6))
            tile = ctk.CTkLabel(row, text="", image=ctk.CTkImage(
                light_image=make_tile(_finding_icon(f["title"]), 34),
                dark_image=make_tile(_finding_icon(f["title"]), 34), size=(34, 34)))
            tile.pack(side="left", padx=(4, 9))
            txt = ctk.CTkFrame(row, fg_color="transparent")
            txt.pack(side="left", fill="x", expand=True)
            title = f["title"]
            ctk.CTkLabel(txt, text=(title[:24] + "…") if len(title) > 25 else title,
                         font=_font(9, True), text_color=TEXT_MAIN,
                         anchor="w").pack(fill="x")
            detail = f["detail"].replace("\n", " ")
            ctk.CTkLabel(txt, text=(detail[:30] + "…") if len(detail) > 31 else detail,
                         font=_font(7.5), text_color=TEXT_FAINT,
                         anchor="w").pack(fill="x")
        self._bind_scroll_tree(self.views["dashboard"], self.views["dashboard"])

    # ---- live metrics (portfolio) ----------------------------------------
    def _build_metrics(self, parent):
        card = self._card(parent)
        card.grid(row=0, column=2, rowspan=2, sticky="nsew", pady=(0, 12))
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 8))
        ShinyLabel(head, "Live Metrics", 11, CARD, weight="bold").pack(side="left")
        ctk.CTkButton(head, text="See all", command=lambda: self._switch_view("live"),
                      width=62, height=26, corner_radius=13, fg_color="transparent",
                      hover_color="#1c1424", border_width=1, border_color=BORDER,
                      text_color=TEXT_MAIN, font=_font(8)).pack(side="right")

        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(fill="both", expand=True, padx=12, pady=(0, 12))
        for i in (0, 1):
            grid.grid_rowconfigure(i, weight=1, uniform="m")
            grid.grid_columnconfigure(i, weight=1, uniform="m")

        self.metric_labels = {}
        specs = (("cpu", "cpu", "CPU LOAD", "now"),
                 ("ram", "memory", "MEMORY", "used"),
                 ("eng", "gamepad", "ENGINE", "proc"),
                 ("stalls", "bolt", "STALLS", "60 s"))
        for i, (key, icon, label, unit) in enumerate(specs):
            mini = ctk.CTkFrame(grid, fg_color=MINI, corner_radius=14,
                                border_width=1, border_color=BORDER_SOFT)
            mini.grid(row=i // 2, column=i % 2, sticky="nsew",
                      padx=(0 if i % 2 == 0 else 5, 0),
                      pady=(0 if i < 2 else 5, 0))
            val = ctk.CTkLabel(mini, text="--", font=_font(15, True, True),
                               text_color=TEXT_MAIN, anchor="w")
            val.pack(anchor="w", padx=11, pady=(11, 0))
            sub = ctk.CTkLabel(mini, text="waiting", font=_font(7.5),
                               text_color=TEXT_FAINT, anchor="w")
            sub.pack(anchor="w", padx=11, pady=(0, 2))
            foot = ctk.CTkFrame(mini, fg_color="transparent")
            foot.pack(side="bottom", fill="x", padx=10, pady=(4, 9))
            ctk.CTkLabel(foot, text="", image=icon_ctk(icon, 12, TEXT_DIM)).pack(side="left")
            ctk.CTkLabel(foot, text=label, font=_font(7, True),
                         text_color=TEXT_DIM).pack(side="left", padx=(5, 0))
            ctk.CTkLabel(foot, text=unit, font=_font(7),
                         text_color=TEXT_FAINT).pack(side="right")
            self.metric_labels[key] = {"value": val, "sub": sub}

    def _refresh_metrics(self):
        labels = getattr(self, "metric_labels", {})
        if not labels:
            return
        s = self.live
        try:
            vm = psutil.virtual_memory()
            used = vm.used / 2 ** 30
            total = vm.total / 2 ** 30
        except Exception:
            used, total = 0, 0
        vals = {
            "cpu": (f"{s['total']:.0f}%", "system load"),
            "ram": (f"{s['ram']:.0f}%", f"{used:.1f} / {total:.1f} GB"),
            "eng": (str(s["eng_n"]), "engine process" + ("es" if s["eng_n"] != 1 else "")),
            "stalls": (str(s["hitches"]), f"worst {s['worst']:.0f} ms"),
        }
        for key, (v, sub) in vals.items():
            if key in labels:
                labels[key]["value"].configure(text=v)
                labels[key]["sub"].configure(text=sub)

    # ---- recommended actions (decisions) ---------------------------------
    def _build_reco(self, parent):
        card = self._card(parent)
        card.grid(row=1, column=0, sticky="nsew", padx=(0, 12), pady=(0, 12))
        ctk.CTkLabel(card, text="Recommended Actions",
                     font=_font(10.5, True), text_color=TEXT_MAIN,
                     anchor="w").pack(fill="x", padx=18, pady=(13, 2))
        self.reco_desc = ctk.CTkLabel(
            card, text="These fixes are normal Windows settings, backed up and reversible. "
                       "Apply them in one click.",
            font=_font(8.5), text_color=TEXT_DIM, justify="left",
            wraplength=250, anchor="w")
        self.reco_desc.pack(fill="x", padx=18, pady=(0, 0))
        self._reco_canvas = tk.Canvas(card, bg=CARD, highlightthickness=0, bd=0,
                                      width=250, height=96)
        self._reco_canvas.pack(fill="both", expand=True, pady=(0, 0))
        self._reco_canvas.bind("<Configure>", lambda e: self._draw_reco())
        self._reco_canvas.bind("<Motion>", self._reco_motion)
        self._reco_canvas.bind("<Leave>", lambda e: self._reco_hover_set(False))
        self._reco_canvas.bind("<Button-1>", self._reco_click)
        self._reco_action = self.run_diagnosis
        self._reco_text = "Run a new scan"
        self._reco_rect = None

    def _recommended(self):
        seen = []
        for f in self.findings:
            k = f.get("fix")
            if k in FIXES and k not in seen:
                seen.append(k)
        return seen

    def _draw_reco(self):
        c = getattr(self, "_reco_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40 or h < 30:
            return
        sig = (w, h)
        if getattr(self, "_reco_sig", None) != sig:
            base = _vgrad(w, h, CARD, "#2a1840")
            _glow(base, w * 0.55, h * 1.16, max(w, h) * 0.62,
                  (186, 110, 205), 0.55)
            _glow(base, w * 0.14, h * 1.26, max(w, h) * 0.46,
                  (120, 62, 170), 0.45)
            # Ease the top of the canvas into the card so there is no seam.
            fade = max(26, int(h * 0.32))
            row = Image.new("RGB", (w, 1), CARD)
            for yy in range(min(fade, h)):
                t = (yy / fade) ** 1.7
                strip = base.crop((0, yy, w, yy + 1))
                base.paste(Image.blend(row, strip, t), (0, yy))
            mask = Image.new("L", (w, h), 0)
            ImageDraw.Draw(mask).rounded_rectangle(
                [0, 0, w - 1, h - 1], radius=19, fill=255)
            img = Image.new("RGB", (w, h), CARD)
            img.paste(base, (0, 0), mask)
            self._reco_photo = ImageTk.PhotoImage(img)
            self._reco_sig = sig
        c.delete("all")
        c.create_image(0, 0, anchor="nw", image=self._reco_photo)
        self._draw_reco_btn()

    def _draw_reco_btn(self):
        c = getattr(self, "_reco_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 40:
            return
        c.delete("cta")
        cx, cy = w / 2, h * 0.60
        x1, y1, x2, y2 = cx - 100, cy - 19, cx + 100, cy + 19
        fill = "#fbf2ff" if self._reco_hover else "#f0e1ff"
        round_rect(c, x1, y1, x2, y2, 19, fill=fill, outline="#ffffff",
                   width=1, tags=("cta",))
        c.create_text(cx, cy, text=self._reco_text, fill=DARK_TEXT,
                      font=_cf(9, True), tags=("cta",))
        self._reco_rect = (x1, y1, x2, y2)

    def _reco_hover_set(self, on):
        if self._reco_hover == on:
            return
        self._reco_hover = on
        try:
            self._reco_canvas.configure(cursor="hand2" if on else "")
        except Exception:
            pass
        self._draw_reco_btn()

    def _reco_motion(self, e):
        r = getattr(self, "_reco_rect", None)
        inside = bool(r and r[0] <= e.x <= r[2] and r[1] <= e.y <= r[3])
        self._reco_hover_set(inside)

    def _reco_click(self, e):
        r = getattr(self, "_reco_rect", None)
        if r and r[0] <= e.x <= r[2] and r[1] <= e.y <= r[3]:
            self._reco_action()

    def _refresh_reco(self):
        fixes = self._recommended()
        if fixes:
            self.reco_desc.configure(
                text=f"{len(fixes)} safe, reversible fix{'es' if len(fixes) != 1 else ''} "
                     "ready from your latest scan. Apply them in one click.")
            self._reco_text = f"Apply {len(fixes)} recommended"
            self._reco_action = self._apply_recommended
        elif self.findings:
            self.reco_desc.configure(
                text="No fixes are needed right now. Re-scan after launching GameLoop "
                     "or installing a new GPU driver.")
            self._reco_text = "Run a new scan"
            self._reco_action = self.run_diagnosis
        else:
            self.reco_desc.configure(
                text="Reading your hardware, power plan and GameLoop install to find "
                     "anything that can hurt frame pacing.")
            self._reco_text = "Scanning..."
            self._reco_action = self.run_diagnosis
        self._draw_reco()

    def _apply_recommended(self):
        fixes = self._recommended()
        if fixes:
            self._run_fixes(fixes, False)
        else:
            self.run_diagnosis()

    # ---- performance chart ------------------------------------------------
    def _build_chart(self, parent):
        card = self._card(parent)
        card.grid(row=2, column=0, columnspan=3, sticky="nsew")
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(13, 2))
        ShinyLabel(head, "Render Performance", 11, CARD, weight="bold").pack(side="left")
        pills = ctk.CTkFrame(head, fg_color="transparent")
        pills.pack(side="right")
        self.range_buttons = {}
        for label, sec in (("15s", 15), ("30s", 30), ("60s", 60), ("2m", 120), ("5m", 300)):
            b = ctk.CTkButton(pills, text=label, width=44, height=26, corner_radius=13,
                              fg_color="transparent", hover_color="#1c1424",
                              border_width=1, border_color=BORDER, text_color=TEXT_DIM,
                              font=_font(8), command=lambda s=sec: self._set_chart_range(s))
            b.pack(side="left", padx=(0, 6))
            self.range_buttons[sec] = b
        self.chart_canvas = tk.Canvas(card, bg=CARD, highlightthickness=0, bd=0,
                                      width=600, height=140)
        self.chart_canvas.pack(fill="both", expand=True, padx=18, pady=(2, 12))
        self.chart_canvas.bind("<Configure>", self._on_chart_config)
        self.chart_canvas.bind("<Motion>", self._chart_motion)
        self.chart_canvas.bind("<Leave>", self._chart_leave)
        self._style_ranges()

    def _style_ranges(self):
        for sec, b in self.range_buttons.items():
            on = (sec == self.chart_range)
            b.configure(fg_color="#e9dcf5" if on else "transparent",
                        text_color=DARK_TEXT if on else TEXT_DIM,
                        hover_color="#f4eaff" if on else "#1c1424",
                        border_width=0 if on else 1, border_color=BORDER,
                        font=_font(8, on))

    def _set_chart_range(self, sec):
        self.chart_range = sec
        self._style_ranges()
        self._draw_chart()

    def _on_chart_config(self, _e=None):
        if self._chart_job:
            try:
                self.after_cancel(self._chart_job)
            except Exception:
                pass
        self._chart_job = self.after(70, self._draw_chart)

    def _draw_chart(self):
        c = getattr(self, "chart_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 90 or h < 90:
            return
        c.delete("all")
        pl, pt, pr, pb = 42, 12, w - 16, h - 28
        top_col, bot_col = "#2a1b38", CARD
        for y in range(pt, pb + 1, 1):
            t = (y - pt) / max(1, pb - pt)
            c.create_line(pl, y, pr, y, fill=_hex(_mix(top_col, bot_col, t)))
        for i in range(5):
            y = pt + (pb - pt) * i / 4
            val = 100 - 25 * i
            c.create_text(pl - 9, y, text=f"{val}%", anchor="e",
                          fill=TEXT_FAINT, font=_cf(7.5))
        vals = list(self.hist_total)[-self.chart_range:]
        if len(vals) < 2:
            c.create_text((pl + pr) / 2, (pt + pb) / 2,
                          text="Collecting live samples...", fill=TEXT_FAINT,
                          font=_cf(9))
            self._chart_geom = None
            return
        n = len(vals)
        pts = []
        for i, v in enumerate(vals):
            x = pl + (pr - pl) * i / (n - 1)
            y = pb - (max(0.0, min(100.0, v)) / 100) * (pb - pt)
            pts.append((x, y))
        flat = [p for pt2 in pts for p in pt2]
        fill_poly = [pl, pt, pr, pt] + [q for p in reversed(pts) for q in p]
        c.create_polygon(*fill_poly, fill=CARD, outline="")
        for i in range(5):
            y = pt + (pb - pt) * i / 4
            c.create_line(pl, y, pr, y, fill=GRAPH_GRID)
        c.create_line(pl, pt, pl, pb, fill="#171020")
        c.create_line(pl, pb, pr, pb, fill="#171020")
        sec = self.chart_range
        for i in range(5):
            x = pl + (pr - pl) * i / 4
            lab = "now" if i == 4 else f"-{int(sec * (1 - i / 4))}s"
            c.create_text(x, pb + 12, text=lab, fill=TEXT_FAINT, font=_cf(7.5),
                          anchor="center")
        eng = list(self.hist_eng)[-sec:]
        if len(eng) >= 2 and max(eng) > 0.4:
            epts = []
            for i, v in enumerate(eng):
                x = pl + (pr - pl) * i / (len(eng) - 1)
                y = pb - (max(0.0, min(100.0, v)) / 100) * (pb - pt)
                epts.append((x, y))
            c.create_line(*[q for p in epts for q in p], fill="#7e4c72",
                          width=1, smooth=True)
        c.create_line(*flat, fill="#33203f", width=9, joinstyle="round")
        c.create_line(*flat, fill="#4c2d60", width=5, joinstyle="round")
        c.create_line(*flat, fill=GRAPH_MAIN, width=2, joinstyle="round", smooth=True)
        self._chart_geom = {"pl": pl, "pt": pt, "pr": pr, "pb": pb,
                            "pts": pts, "vals": vals,
                            "eng": list(self.hist_eng)[-sec:]}
        if self._chart_mouse:
            self._draw_hover_at(self._chart_mouse[0])

    def _chart_motion(self, e):
        self._chart_mouse = (e.x, e.y)
        g = self._chart_geom
        c = getattr(self, "chart_canvas", None)
        if not g or c is None:
            return
        if not (g["pl"] - 4 <= e.x <= g["pr"] + 4 and g["pt"] - 8 <= e.y <= g["pb"] + 10):
            c.delete("hover")
            return
        self._draw_hover_at(e.x)

    def _chart_leave(self, _e=None):
        self._chart_mouse = None
        c = getattr(self, "chart_canvas", None)
        if c is not None:
            c.delete("hover")

    def _draw_hover_at(self, x):
        g = self._chart_geom
        c = getattr(self, "chart_canvas", None)
        if not g or c is None:
            return
        n = len(g["pts"])
        idx = int(round((x - g["pl"]) / max(1, (g["pr"] - g["pl"])) * (n - 1)))
        idx = max(0, min(n - 1, idx))
        px, py = g["pts"][idx]
        c.delete("hover")
        c.create_line(px, g["pt"] + 2, px, g["pb"], fill="#6b5680", dash=(4, 4),
                      tags=("hover",))
        c.create_oval(px - 9, py - 9, px + 9, py + 9, fill="#3a2450",
                      outline="#765a91", tags=("hover",))
        c.create_oval(px - 4, py - 4, px + 4, py + 4, fill="#f6ecff",
                      outline="", tags=("hover",))
        tw, th = 138, 66
        tx = px + 16
        if tx + tw > g["pr"]:
            tx = px - 16 - tw
        ty = max(g["pt"] + 4, min(g["pb"] - th, py - th - 12))
        round_rect(c, tx + 2, ty + 3, tx + tw + 2, ty + th + 3, 10,
                   fill="#040208", tags=("hover",))
        round_rect(c, tx, ty, tx + tw, ty + th, 10,
                   fill="#1a1223", outline="#3d2d4d", tags=("hover",))
        t = datetime.datetime.now() - datetime.timedelta(seconds=n - 1 - idx)
        c.create_text(tx + 12, ty + 11, text=t.strftime("%H:%M:%S"), anchor="nw",
                      fill=TEXT_FAINT, font=_cf(7.5), tags=("hover",))
        c.create_text(tx + 12, ty + 25, text=f"CPU {g['vals'][idx]:.0f}%", anchor="nw",
                      fill=TEXT_MAIN, font=_cf(11, True), tags=("hover",))
        eng = g.get("eng") or []
        ev = eng[idx] if idx < len(eng) else 0
        c.create_text(tx + 12, ty + 47, text=f"Engine {ev:.0f}%  ·  live",
                      anchor="nw", fill=GRAPH_ENGINE, font=_cf(7.5),
                      tags=("hover",))

    def _draw_live_graph(self):
        c = getattr(self, "live_canvas", None)
        if c is None:
            return
        w, h = c.winfo_width(), c.winfo_height()
        if w < 90 or h < 80:
            return
        c.delete("all")
        c.configure(bg=CARD)
        pl, pt, pr, pb = 40, 10, w - 14, h - 24
        for y in range(pt, pb + 1):
            t = (y - pt) / max(1, pb - pt)
            c.create_line(pl, y, pr, y, fill=_hex(_mix("#241731", CARD, t)))
        vals = list(self.hist_total)[-120:]
        if len(vals) >= 2:
            pts = []
            for i, v in enumerate(vals):
                pts.append((pl + (pr - pl) * i / (len(vals) - 1),
                            pb - (max(0, min(100, v)) / 100) * (pb - pt)))
            poly = [pl, pt, pr, pt] + [q for p in reversed(pts) for q in p]
            c.create_polygon(*poly, fill=CARD, outline="")
            for i in range(4):
                y = pt + (pb - pt) * i / 3
                c.create_line(pl, y, pr, y, fill=GRAPH_GRID)
            flat = [q for p in pts for q in p]
            c.create_line(*flat, fill="#33203f", width=8, joinstyle="round")
            c.create_line(*flat, fill=GRAPH_MAIN, width=2, smooth=True)
            eng = list(self.hist_eng)[-120:]
            if len(eng) >= 2 and max(eng) > 0.4:
                epts = []
                for i, v in enumerate(eng):
                    epts.append((pl + (pr - pl) * i / (len(eng) - 1),
                                 pb - (max(0, min(100, v)) / 100) * (pb - pt)))
                c.create_line(*[q for p in epts for q in p], fill=GRAPH_ENGINE,
                              width=1, smooth=True)
        else:
            c.create_text((pl + pr) / 2, (pt + pb) / 2, text="No samples yet",
                          fill=TEXT_FAINT, font=_cf(9))
        for i in range(4):
            y = pt + (pb - pt) * i / 3
            c.create_text(pl - 8, y, text=f"{100 - i * 33}%", anchor="e",
                          fill=TEXT_FAINT, font=_cf(7.5))
        c.create_text(pr, pb + 11, text="now", anchor="e", fill=TEXT_FAINT, font=_cf(7.5))
        c.create_text(pl, pb + 11, text="-2m", anchor="w", fill=TEXT_FAINT, font=_cf(7.5))
