    # ===================== DIAGNOSE =====================
    def _build_diagnose(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["diagnose"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        top = ctk.CTkFrame(frame, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        ShinyLabel(top, "Diagnostics", 16, CONTAINER, weight="bold").pack(anchor="w")
        ctk.CTkLabel(top, text="Every setting that affects emulator frame pacing, checked live.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").pack(anchor="w")

        stats = ctk.CTkFrame(frame, fg_color="transparent")
        stats.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        for i in range(3):
            stats.grid_columnconfigure(i, weight=1, uniform="s")
        self.diag_stat = {}
        for i, (key, label, col) in enumerate((("bad", "Critical", DANGER),
                                               ("warn", "Warnings", WARN),
                                               ("ok", "Passed", SUCCESS))):
            c = ctk.CTkFrame(stats, fg_color=CARD, corner_radius=16,
                             border_width=1, border_color=BORDER_SOFT)
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5,
                                                      0 if i == 2 else 5))
            v = ctk.CTkLabel(c, text="0", font=_font(18, True, True), text_color=col)
            v.pack(side="left", padx=(16, 8), pady=10)
            ctk.CTkLabel(c, text=label, font=_font(8), text_color=TEXT_DIM).pack(
                side="left", pady=10)
            self.diag_stat[key] = v

        bar = ctk.CTkFrame(frame, fg_color="transparent")
        bar.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        self._primary(bar, "Run diagnosis", self.run_diagnosis, width=132,
                      height=36).pack(side="left", padx=(0, 8))
        self._ghost(bar, "Export report", self.export, width=122,
                    height=36).pack(side="left", padx=(0, 8))
        self.diag_status = ctk.CTkLabel(bar, text="", font=_font(8.5),
                                        text_color=TEXT_DIM)
        self.diag_status.pack(side="left", padx=14)

        self.diag_scroll = ctk.CTkScrollableFrame(
            frame, fg_color="transparent",
            scrollbar_button_color="#2a2134", scrollbar_button_hover_color="#3a2e48")
        self.diag_scroll.grid(row=3, column=0, sticky="nsew")
        self._bind_scroll_tree(self.diag_scroll, self.diag_scroll)

        ctk.CTkLabel(frame, text="Every change is a normal Windows setting and is backed up. "
                                "Use Undo on the Fixes tab to restore it.",
                     font=_font(8), text_color=TEXT_FAINT, anchor="w").grid(
            row=4, column=0, sticky="w", pady=(8, 0))

    def _render_diagnosis(self):
        scroll = getattr(self, "diag_scroll", None)
        if scroll is None:
            return
        for w in scroll.winfo_children():
            w.destroy()
        items = self.findings
        if not items:
            ctk.CTkLabel(scroll, text="Scanning your system. Results appear here.",
                         font=_font(9), text_color=TEXT_FAINT).pack(anchor="w",
                                                                   padx=8, pady=20)
            self._bind_scroll_tree(scroll, scroll)
            return
        for f in items:
            sev = f["sev"]
            short, fg, bg = SEV_META.get(sev, SEV_META["INFO"])
            card = ctk.CTkFrame(scroll, fg_color=CARD, corner_radius=16,
                                border_width=1, border_color=BORDER_SOFT)
            card.pack(fill="x", padx=2, pady=4)
            inner = ctk.CTkFrame(card, fg_color="transparent")
            inner.pack(fill="x", padx=15, pady=12)
            head = ctk.CTkFrame(inner, fg_color="transparent")
            head.pack(fill="x")
            ctk.CTkLabel(head, text=short, width=52, height=23, corner_radius=8,
                         fg_color=bg, text_color=fg,
                         font=_font(7.5, True)).pack(side="left")
            ctk.CTkLabel(head, text=f["title"], font=_font(9.5, True),
                         text_color=TEXT_MAIN, anchor="w").pack(side="left", padx=10)
            if f.get("fix") in FIXES:
                ctk.CTkButton(head, text="Fix", command=lambda k=f["fix"]: self._run_fixes([k], False),
                              width=54, height=26, corner_radius=13, fg_color=ACCENT,
                              hover_color="#f7edff", text_color=DARK_TEXT,
                              font=_font(8, True)).pack(side="right")
            ctk.CTkLabel(inner, text=f["detail"], font=_font(8.5),
                         text_color=TEXT_DIM, justify="left", anchor="w",
                         wraplength=640).pack(fill="x", pady=(6, 0))
        self._bind_scroll_tree(scroll, scroll)

    def _update_counts(self):
        bad = sum(f["sev"] == "BAD" for f in self.findings)
        warn = sum(f["sev"] == "WARN" for f in self.findings)
        ok = sum(f["sev"] == "OK" for f in self.findings)
        for key, val in (("bad", bad), ("warn", warn), ("ok", ok)):
            if key in self.diag_stat:
                self.diag_stat[key].configure(text=str(val))
        if hasattr(self, "diag_status"):
            n = bad + warn
            self.diag_status.configure(
                text=(f"{n} issue{'s' if n != 1 else ''} need attention" if n
                      else "All clear" if self.findings else "Scanning..."))

    # ===================== FIXES =====================
    def _build_fixes(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["fixes"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(4, weight=1)

        ShinyLabel(frame, "Fixes", 16, CONTAINER, weight="bold").grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(frame, text="Each fix is backed up first, so it can always be undone.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").grid(
            row=1, column=0, sticky="w", pady=(0, 10))

        box = ctk.CTkFrame(frame, fg_color="transparent")
        box.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        box.grid_columnconfigure(0, weight=1)
        for i, (key, (label, _, per_exe)) in enumerate(FIXES.items()):
            v = ctk.BooleanVar(value=key in ("gpu_pref", "fso", "power"))
            self.fix_vars[key] = v
            row = ctk.CTkFrame(box, fg_color=CARD, corner_radius=14,
                               border_width=1, border_color=BORDER_SOFT)
            row.grid(row=i, column=0, sticky="ew", pady=3)
            ctk.CTkCheckBox(row, text=label, variable=v, corner_radius=5,
                            checkbox_width=19, checkbox_height=19,
                            fg_color=ACCENT_DEEP, hover_color=ACCENT,
                            border_color="#4a3c58", checkmark_color=DARK_TEXT,
                            text_color=TEXT_MAIN, font=_font(9)).pack(
                side="left", padx=15, pady=11)
            ctk.CTkLabel(row, text=("per-app" if per_exe else "system"),
                         font=_font(7.5), text_color=TEXT_FAINT).pack(
                side="right", padx=15)

        actions = ctk.CTkFrame(frame, fg_color="transparent")
        actions.grid(row=3, column=0, sticky="ew", pady=(4, 10))
        self._primary(actions, "Apply selected", self.apply_selected, width=132,
                      height=36).pack(side="left", padx=(0, 8))
        self._ghost(actions, "Undo selected", lambda: self.apply_selected(undo=True),
                    width=122, height=36).pack(side="left", padx=(0, 8))
        self._ghost(actions, "Add exe...", self.add_exe, width=96,
                    height=36).pack(side="left", padx=(0, 8))
        self.fix_count = ctk.CTkLabel(actions, text="", font=_font(8.5),
                                      text_color=TEXT_DIM)
        self.fix_count.pack(side="left", padx=12)

        exe_head = ctk.CTkFrame(frame, fg_color="transparent")
        exe_head.grid(row=4, column=0, sticky="new")
        ctk.CTkLabel(exe_head, text="GameLoop executables", font=_font(9, True),
                     text_color=TEXT_MAIN).pack(side="left")
        ctk.CTkLabel(exe_head, text="  per-app fixes apply to these",
                     font=_font(8), text_color=TEXT_FAINT).pack(side="left")

        exef = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=14,
                            border_width=1, border_color=BORDER_SOFT)
        exef.grid(row=5, column=0, sticky="nsew", pady=(6, 0))
        frame.grid_rowconfigure(5, weight=1)
        exef.grid_columnconfigure(0, weight=1)
        exef.grid_rowconfigure(0, weight=1)
        self.exebox = tk.Listbox(exef, bg="#0a0710", fg=TEXT_MAIN, selectbackground="#3d2b51",
                                 selectforeground=TEXT_MAIN, borderwidth=0,
                                 highlightthickness=0, font=_cf(8.5),
                                 activestyle="none")
        self.exebox.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=6)
        vsb = ctk.CTkScrollbar(exef, command=self.exebox.yview, width=9,
                               fg_color="transparent", button_color="#2c2338",
                               button_hover_color="#433552")
        vsb.grid(row=0, column=1, sticky="ns", pady=8, padx=(0, 8))
        self.exebox.configure(yscrollcommand=vsb.set)

    # ===================== LIVE BOOST =====================
    def _build_live(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["live"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(3, weight=1)

        ShinyLabel(frame, "Live Boost", 16, CONTAINER, weight="bold").grid(
            row=0, column=0, sticky="w")
        ctk.CTkLabel(frame, text="Keeps the emulator engine scheduled smoothly while you play.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").grid(
            row=1, column=0, sticky="w", pady=(0, 10))

        hero = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                            border_width=1, border_color=BORDER)
        hero.grid(row=2, column=0, sticky="ew", pady=(0, 10))
        hleft = ctk.CTkFrame(hero, fg_color="transparent")
        hleft.pack(side="left", fill="both", expand=True, padx=18, pady=14)
        hrow = ctk.CTkFrame(hleft, fg_color="transparent")
        hrow.pack(fill="x")
        ctk.CTkLabel(hrow, text="Engine scheduler", font=_font(10, True),
                     text_color=TEXT_MAIN).pack(side="left")
        self.live_badge = ctk.CTkLabel(hrow, text="IDLE", width=54, height=22,
                                       corner_radius=11, fg_color="#1d1726",
                                       text_color=TEXT_DIM, font=_font(7, True))
        self.live_badge.pack(side="left", padx=10)
        self.live_detail = ctk.CTkLabel(hleft, text="Not running. Engine priorities are untouched.",
                                        font=_font(8.5), text_color=TEXT_DIM, anchor="w")
        self.live_detail.pack(anchor="w", pady=(4, 10))
        self.btn_live = self._primary(hleft, "Start Live Boost", self.toggle_live,
                                      width=164, height=38)
        self.btn_live.pack(anchor="w")

        hright = ctk.CTkFrame(hero, fg_color="transparent")
        hright.pack(side="right", fill="y", padx=(10, 18), pady=14)
        self.opt_boost = ctk.BooleanVar(value=True)
        self.opt_lower = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(hright, variable=self.opt_boost,
                        text="High priority + no power throttling for the engine",
                        fg_color=ACCENT_DEEP, hover_color=ACCENT, corner_radius=5,
                        checkbox_width=18, checkbox_height=18, border_color="#4a3c58",
                        checkmark_color=DARK_TEXT, text_color=TEXT_MAIN,
                        font=_font(8.5)).pack(anchor="w", pady=(0, 8))
        ctk.CTkCheckBox(hright, variable=self.opt_lower,
                        text="Lower background apps above 8% CPU (restored on stop)",
                        fg_color=ACCENT_DEEP, hover_color=ACCENT, corner_radius=5,
                        checkbox_width=18, checkbox_height=18, border_color="#4a3c58",
                        checkmark_color=DARK_TEXT, text_color=TEXT_MAIN,
                        font=_font(8.5)).pack(anchor="w")

        strip = ctk.CTkFrame(frame, fg_color="transparent")
        strip.grid(row=3, column=0, sticky="ew", pady=(0, 10))
        for i in range(4):
            strip.grid_columnconfigure(i, weight=1, uniform="l")
        self.live_tiles = {}
        for i, (key, title, icon) in enumerate((("cpu", "SYSTEM CPU", "cpu"),
                                                ("ram", "RAM", "memory"),
                                                ("eng", "ENGINE", "gamepad"),
                                                ("stalls", "STALLS / MIN", "bolt"))):
            tile = ctk.CTkFrame(strip, fg_color=CARD, corner_radius=14,
                                border_width=1, border_color=BORDER_SOFT)
            tile.grid(row=0, column=i, sticky="nsew",
                      padx=(0 if i == 0 else 5, 0 if i == 3 else 5))
            ctk.CTkLabel(tile, text="", image=icon_ctk(icon, 14, TEXT_DIM)).pack(
                anchor="w", padx=12, pady=(10, 0))
            val = ctk.CTkLabel(tile, text="--", font=_font(16, True, True),
                               text_color=TEXT_MAIN)
            val.pack(anchor="w", padx=12, pady=(1, 0))
            ctk.CTkLabel(tile, text=title, font=_font(7, True),
                         text_color=TEXT_FAINT).pack(anchor="w", padx=12, pady=(0, 10))
            self.live_tiles[key] = val

        graph = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                             border_width=1, border_color=BORDER)
        graph.grid(row=4, column=0, sticky="nsew")
        frame.grid_rowconfigure(4, weight=1)
        ghead = ctk.CTkFrame(graph, fg_color="transparent")
        ghead.pack(fill="x", padx=18, pady=(12, 0))
        ctk.CTkLabel(ghead, text="Smoothness Graph", font=_font(10, True),
                     text_color=TEXT_MAIN).pack(side="left")
        leg = ctk.CTkFrame(ghead, fg_color="transparent")
        leg.pack(side="right")
        ctk.CTkLabel(leg, text="●  System CPU", font=_font(7.5),
                     text_color=GRAPH_MAIN).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(leg, text="●  Engine", font=_font(7.5),
                     text_color=GRAPH_ENGINE).pack(side="left")
        self.live_canvas = tk.Canvas(graph, bg=CARD, highlightthickness=0, bd=0,
                                     width=600, height=180)
        self.live_canvas.pack(fill="both", expand=True, padx=16, pady=(4, 4))
        self.live_canvas.bind("<Configure>", lambda e: self._draw_live_graph())
        ctk.CTkLabel(graph, text="Stalls are 16 ms scheduling misses in the last minute. "
                                "Lowering background apps never closes them.",
                     font=_font(7.5), text_color=TEXT_FAINT, anchor="w").pack(
            fill="x", padx=18, pady=(0, 10))

    # ===================== LOG =====================
    def _build_log(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["log"] = frame
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)
        head = ctk.CTkFrame(frame, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ShinyLabel(head, "Activity Log", 16, CONTAINER, weight="bold").pack(side="left")
        self._ghost(head, "Clear", self._clear_log, width=76, height=32).pack(side="right")
        box = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                           border_width=1, border_color=BORDER)
        box.grid(row=1, column=0, sticky="nsew")
        box.grid_columnconfigure(0, weight=1)
        box.grid_rowconfigure(0, weight=1)
        self.logbox = tk.Text(box, bg="#08060c", fg="#cfc4dc", insertbackground=TEXT_MAIN,
                              selectbackground="#3d2b51", selectforeground=TEXT_MAIN,
                              borderwidth=0, highlightthickness=0, font=_mono(8.5),
                              padx=16, pady=14, spacing1=2, spacing3=1, wrap="word")
        self.logbox.grid(row=0, column=0, sticky="nsew", padx=(1, 0), pady=1)
        vsb = ctk.CTkScrollbar(box, command=self.logbox.yview, width=9,
                               fg_color="transparent", button_color="#2c2338",
                               button_hover_color="#433552")
        vsb.grid(row=0, column=1, sticky="ns", pady=8, padx=(0, 8))
        self.logbox.configure(yscrollcommand=vsb.set, state="disabled")

    def _clear_log(self):
        self.logbox.configure(state="normal")
        self.logbox.delete("1.0", "end")
        self.logbox.configure(state="disabled")

    # ===================== SETTINGS =====================
    def _build_settings(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["settings"] = frame
        ShinyLabel(frame, "Settings", 16, CONTAINER, weight="bold").pack(anchor="w")
        ctk.CTkLabel(frame, text="Preferences are stored locally for this Windows user.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").pack(anchor="w",
                                                                         pady=(0, 12))
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x")
        rows = ctk.CTkFrame(card, fg_color="transparent")
        rows.pack(fill="x", padx=18, pady=16)
        r1 = ctk.CTkFrame(rows, fg_color="transparent")
        r1.pack(fill="x", pady=6)
        t1 = ctk.CTkFrame(r1, fg_color="transparent")
        t1.pack(side="left")
        ctk.CTkLabel(t1, text="Start Live Boost with the app", font=_font(9.5, True),
                     text_color=TEXT_MAIN).pack(anchor="w")
        ctk.CTkLabel(t1, text="Useful when you always launch GameLoop right after this tool.",
                     font=_font(8), text_color=TEXT_DIM).pack(anchor="w")
        ctk.CTkSwitch(r1, text="", variable=self.auto_boost_var,
                      command=self._save_auto_boost, width=44,
                      progress_color=ACCENT_DEEP, button_color=TEXT_MAIN,
                      button_hover_color="#ffffff").pack(side="right", pady=6)
        r2 = ctk.CTkFrame(rows, fg_color="transparent")
        r2.pack(fill="x", pady=(12, 6))
        self._ghost(r2, "Open data folder", self._open_data, width=140,
                    height=34).pack(side="left", padx=(0, 8))
        self._ghost(r2, "Undo every fix", self._undo_all, width=130,
                    height=34).pack(side="left")
        r3 = ctk.CTkFrame(rows, fg_color="transparent")
        r3.pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(r3, text="", image=icon_ctk("send", 13, TEXT_DIM)).pack(side="left")
        ctk.CTkLabel(r3, text=f"  Designed & built by {DEV}", font=_font(8.5),
                     text_color=TEXT_MAIN).pack(side="left")
        lnk = ctk.CTkLabel(r3, text=TELEGRAM, font=_font(8.5), text_color=ACCENT,
                           cursor="hand2")
        lnk.pack(side="left", padx=(8, 0))
        lnk.bind("<Button-1>", self._open_telegram)
        ctk.CTkLabel(rows, text=f"Data folder:  {DATA_DIR}", font=_font(8),
                     text_color=TEXT_FAINT, anchor="w").pack(anchor="w", pady=(10, 0))
        ctk.CTkLabel(rows, text=f"{APP} v{VERSION}",
                     font=_font(8), text_color=TEXT_FAINT, anchor="w").pack(anchor="w")

    def _build_support(self):
        frame = ctk.CTkFrame(self.view_area, fg_color="transparent")
        self.views["support"] = frame
        ShinyLabel(frame, "Support", 16, CONTAINER, weight="bold").pack(anchor="w")
        ctk.CTkLabel(frame, text="A quick reference for what this tool does — and does not do.",
                     font=_font(9), text_color=TEXT_DIM, anchor="w").pack(anchor="w",
                                                                         pady=(0, 12))
        card = ctk.CTkFrame(frame, fg_color=CARD, corner_radius=18,
                            border_width=1, border_color=BORDER)
        card.pack(fill="x")
        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=18)
        ctk.CTkLabel(inner, text="Safe by design", font=_font(10.5, True),
                     text_color=TEXT_MAIN, anchor="w").pack(anchor="w")
        ctk.CTkLabel(inner, text=(
            "This tool does not touch GameLoop files, inject into processes, or read game "
            "memory. Every change is a normal Windows setting — power plan, GPU preference, "
            "fullscreen-optimization flags — and is backed up so it can be undone.\n\n"
            "Live Boost temporarily raises the emulator engine priority and lowers busy "
            "background apps. Priorities are restored when you press Stop or close the app. "
            "Nothing is ever closed automatically."),
            font=_font(8.5), text_color=TEXT_DIM, justify="left", anchor="w",
            wraplength=760).pack(anchor="w", pady=(6, 14))
        btns = ctk.CTkFrame(inner, fg_color="transparent")
        btns.pack(fill="x")
        self._primary(btns, "Copy system info", self._copy_info, width=132,
                      height=34).pack(side="left", padx=(0, 8))
        self._ghost(btns, "Export report", self.export, width=122,
                    height=34).pack(side="left")
        foot = ctk.CTkFrame(inner, fg_color="transparent")
        foot.pack(fill="x", pady=(16, 0))
        ctk.CTkLabel(foot, text=f"GameLoop Render Smoother  ·  designed & built by {DEV}",
                     font=_font(8), text_color=TEXT_FAINT).pack(side="left")
        fl = ctk.CTkLabel(foot, text=TELEGRAM, font=_font(8),
                          text_color=TEXT_DIM, cursor="hand2")
        fl.pack(side="left", padx=(8, 0))
        fl.bind("<Button-1>", self._open_telegram)
