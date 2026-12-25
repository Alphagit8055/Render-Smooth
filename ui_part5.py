    # ===================== ACTIONS / LIFECYCLE =====================
    def _initial(self):
        self._ui_ready = True
        self._draw_backdrop()
        # Spread image and chart work across several idle frames so the window
        # becomes interactive before the decorative canvases finish rendering.
        self.after_idle(self._draw_health)
        self.after(80, self._draw_reco)
        self.after(160, self._draw_chart)
        self.after(240, self._draw_live_graph)
        self.after(300, self._refresh_metrics)
        self.after(420, lambda: apply_window_chrome(self))

    def _admin(self):
        relaunch_as_admin()
        self._on_close()

    def log(self, m):
        try:
            self.logbox.configure(state="normal")
            self.logbox.insert("end", f"[{datetime.datetime.now():%H:%M:%S}] {m}\n")
            self.logbox.see("end")
            self.logbox.configure(state="disabled")
        except Exception:
            pass

    def run_diagnosis(self):
        if hasattr(self, "diag_status"):
            self.diag_status.configure(text="Scanning hardware, power and GameLoop...")
        threading.Thread(target=lambda: self.q.put(
            ("diag", diagnose(), find_gameloop())), daemon=True).start()

    def apply_selected(self, undo=False):
        keys = [k for k, v in self.fix_vars.items() if v.get()]
        if keys:
            self._run_fixes(keys, undo)

    def _run_fixes(self, keys, undo):
        if not keys:
            return
        if not undo and "hyperv" in keys and not messagebox.askyesno(
                APP, "Turning off the hypervisor breaks WSL2, Docker Desktop and Windows "
                     "Sandbox until you undo it, and needs a restart. Continue?"):
            keys = [k for k in keys if k != "hyperv"]
        exes = list(self.exes)

        def work():
            for k in keys:
                label, fn, _ = FIXES[k]
                try:
                    res = fn(exes, undo=undo)
                except Exception as e:  # noqa
                    res = f"error: {e}"
                self.q.put(("log", f"{'UNDO' if undo else 'FIX'} {label}: {res}"))
            self.q.put(("rescan",))

        threading.Thread(target=work, daemon=True).start()

    def add_exe(self):
        p = filedialog.askopenfilename(title="Select an executable",
                                       filetypes=[("Programs", "*.exe")])
        if p:
            p = os.path.normpath(p)
            if p not in self.exes:
                self.exes.append(p)
                self.exebox.insert("end", "   " + p)
                self._refresh_fix_count()

    def _refresh_fix_count(self):
        if hasattr(self, "fix_count"):
            n = len(self.exes)
            self.fix_count.configure(text=f"{n} exe{'s' if n != 1 else ''} targeted")

    def toggle_live(self):
        if self.booster and self.booster.is_alive():
            self.booster.stop_ev.set()
            self._boosting = False
            self._update_live_ui()
            self.log("Live Boost stopping...")
            return
        self.booster = Booster(self.q, {"boost": self.opt_boost.get(),
                                       "lower": self.opt_lower.get()})
        self.booster.start()
        self._boosting = True
        self._update_live_ui()

    def _auto_boost(self):
        if not (self.booster and self.booster.is_alive()):
            self.toggle_live()

    def _update_live_ui(self):
        if not hasattr(self, "btn_live"):
            return
        on = self._boosting
        self.btn_live.configure(
            text="Stop Live Boost" if on else "Start Live Boost",
            fg_color="#3a2430" if on else ACCENT,
            hover_color="#4a2c3a" if on else "#f7edff",
            text_color=DANGER if on else DARK_TEXT)
        self.live_badge.configure(
            text="ACTIVE" if on else "IDLE",
            fg_color="#14261f" if on else "#1d1726",
            text_color=SUCCESS if on else TEXT_DIM)

    def _refresh_live_tiles(self):
        labels = getattr(self, "live_tiles", {})
        if not labels:
            return
        s = self.live
        vals = {"cpu": f"{s['total']:.0f}%", "ram": f"{s['ram']:.0f}%",
                "eng": str(s["eng_n"]), "stalls": str(s["hitches"])}
        for k, v in vals.items():
            if k in labels:
                labels[k].configure(text=v)
        try:
            if self._boosting:
                self.live_detail.configure(
                    text=f"Boosted {s['boosted']} · lowered {s['lowered']} · "
                         f"{s['hitches']} stall(s) in the last minute.")
            else:
                self.live_detail.configure(
                    text="Not running. Engine priorities are untouched.")
        except Exception:
            pass

    def export(self):
        p = filedialog.asksaveasfilename(defaultextension=".txt",
                                         initialfile="gameloop_report.txt")
        if not p:
            return
        lines = [f"{APP} {VERSION} report  {datetime.datetime.now():%Y-%m-%d %H:%M}", ""]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        lines += ["", "--- executables ---"] + list(self.exes)
        lines += ["", "--- log ---", self.logbox.get("1.0", "end")]
        Path(p).write_text("\n".join(lines), encoding="utf-8")
        self.log(f"report saved to {p}")

    def _open_data(self):
        try:
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            os.startfile(str(DATA_DIR))
        except Exception as e:
            self.log(f"could not open data folder: {e}")

    def _open_telegram(self, _e=None):
        try:
            webbrowser.open(TELEGRAM_URL)
        except Exception as e:
            self.log(f"could not open Telegram: {e}")

    def _undo_all(self):
        if not messagebox.askyesno(APP, "Undo every fix this tool has ever applied?"):
            return
        self._run_fixes(list(FIXES), True)

    def _copy_info(self):
        lines = [f"{APP} {VERSION}", f"Windows build: {sys.getwindowsversion().build}",
                 f"Admin: {is_admin()}", f"Python: {sys.version.split()[0]}", ""]
        lines += [f"[{f['sev']}] {f['title']}: {f['detail']}" for f in self.findings]
        try:
            self.clipboard_clear()
            self.clipboard_append("\n".join(lines))
            self.log("system info copied to clipboard")
        except Exception as e:
            self.log(f"copy failed: {e}")

    def _save_auto_boost(self):
        self.settings["auto_boost"] = bool(self.auto_boost_var.get())
        _save_settings(self.settings)
        self.log(f"auto-start Live Boost {'enabled' if self.settings['auto_boost'] else 'disabled'}")

    def _on_close(self):
        self._closing = True
        self._stop.set()
        if self.booster and self.booster.is_alive():
            self.booster.stop_ev.set()
        try:
            self.destroy()
        except Exception:
            pass

    # ===================== QUEUE / LIVE SAMPLER =====================
    def _poll(self):
        if self._closing:
            return
        try:
            while True:
                m = self.q.get_nowait()
                kind = m[0]
                if kind == "log":
                    self.log(m[1])
                elif kind == "backdrop":
                    self._bg_rendering = False
                    _, width, height, img = m
                    current_size = (self.bg_canvas.winfo_width(), self.bg_canvas.winfo_height())
                    if current_size == (width, height):
                        self._bg_photo = ImageTk.PhotoImage(img)
                        self._bg_size = (width, height)
                        self.bg_canvas.delete("all")
                        self.bg_canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)
                    else:
                        self._bg_size = None
                        self._bg_job = self.after(50, self._draw_backdrop)
                elif kind == "backdrop_error":
                    self._bg_rendering = False
                elif kind == "diag":
                    self.findings, self.exes = m[1], m[2]
                    self._render_diagnosis()
                    self._refresh_checks()
                    self._refresh_health()
                    self._refresh_reco()
                    self._update_counts()
                    self.exebox.delete(0, "end")
                    for e in self.exes:
                        self.exebox.insert("end", "   " + e)
                    self._refresh_fix_count()
                    self.log("diagnosis complete")
                elif kind == "rescan":
                    self.run_diagnosis()
                elif kind in ("stats", "live"):
                    self._apply_stats(m[1])
        except queue.Empty:
            pass
        if self.booster and not self.booster.is_alive() and self._boosting:
            self._boosting = False
            self._update_live_ui()
        self.after(120, self._poll)

    def _apply_stats(self, s):
        self.live.update(s)
        if not self._seeded:
            self.hist_total.extend([s["total"]] * self.hist_total.maxlen)
            self.hist_eng.extend([s["eng_cpu"]] * self.hist_eng.maxlen)
            self._seeded = True
        else:
            self.hist_total.append(s["total"])
            self.hist_eng.append(s["eng_cpu"])
        self._refresh_metrics()
        self._refresh_live_tiles()
        try:
            if self.views["dashboard"].winfo_ismapped():
                self._draw_chart()
            if self.views["live"].winfo_ismapped():
                self._draw_live_graph()
        except Exception:
            pass

    def _sampler(self):
        try:
            psutil.cpu_percent(None)
        except Exception:
            pass
        while not self._stop.wait(1.0):
            if self._closing:
                return
            if self.booster and self.booster.is_alive():
                continue
            try:
                total = psutil.cpu_percent(None)
                vm = psutil.virtual_memory()
                cores = psutil.cpu_count() or 1
                eng_n = 0
                eng_cpu = 0.0
                eng_mem = 0
                for p in psutil.process_iter(["name"]):
                    try:
                        if (p.info["name"] or "").lower() in ENGINE_EXES:
                            eng_n += 1
                            eng_cpu += p.cpu_percent(None) / cores
                            eng_mem += p.memory_info().rss
                    except Exception:
                        pass
                self.q.put(("live", {
                    "total": total, "ram": vm.percent, "eng_cpu": eng_cpu,
                    "eng_n": eng_n, "eng_mem": eng_mem, "hitches": 0,
                    "worst": 0, "boosted": 0, "lowered": 0}))
            except Exception:
                pass


# --------------------------------------------------------------------------- misc helpers
def _finding_icon(title):
    t = title.lower()
    if "cpu" in t or "processor" in t:
        return "cpu"
    if "ram" in t or "memory" in t:
        return "memory"
    if "gpu" in t or "graphics" in t or "driver" in t:
        return "monitor"
    if "power" in t or "plan" in t:
        return "bolt"
    if "hypervisor" in t or "virtual" in t:
        return "shield"
    if "gameloop" in t:
        return "gamepad"
    if "fullscreen" in t:
        return "monitor"
    return "pulse"


def _load_settings():
    try:
        return json.loads((DATA_DIR / "settings.json").read_text())
    except Exception:
        return {}


def _save_settings(d):
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        (DATA_DIR / "settings.json").write_text(json.dumps(d, indent=2))
    except Exception:
        pass
