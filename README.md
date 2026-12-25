# Render Smooth

[![License: MIT](https://img.shields.io/badge/license-MIT-7C3AED.svg)](LICENSE)
[![Platform: Windows 10/11](https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4.svg)](#requirements)
[![Latest release](https://img.shields.io/github/v/release/Alphagit8055/Render-Smooth?label=latest%20release)](https://github.com/Alphagit8055/Render-Smooth/releases/latest)

**Render Smooth** is a Windows desktop tool that finds and fixes the settings that cause stutter and
uneven frame pacing in the **GameLoop** and **MuMu Player** Android emulators. It can also run a
reversible *Live Boost* while you play, and it shows live FPS and frame-time telemetry from Intel
PresentMon, which is bundled in the app.

[![Download latest release](https://img.shields.io/badge/Download-Latest%20Release-22C55E?style=for-the-badge&logo=github&logoColor=white)](https://github.com/Alphagit8055/Render-Smooth/releases/latest)
[![Direct download RenderSmooth.exe](https://img.shields.io/badge/Direct%20Download-RenderSmooth.exe-0078D4?style=for-the-badge&logo=windows&logoColor=white)](https://github.com/Alphagit8055/Render-Smooth/releases/latest/download/RenderSmooth.exe)
[![Source code](https://img.shields.io/badge/Source%20Code-GitHub-181717?style=for-the-badge&logo=github&logoColor=white)](https://github.com/Alphagit8055/Render-Smooth)

![Render Smooth home page with the Main theme](docs/screenshots/home-hero-1280.png)

---

## ⬇️ Download and install (for everyday users)

You don't need to know anything about programming. Follow these steps.

1. **Check your PC.** You need Windows 10 or Windows 11, 64-bit. Press `Win + Pause`, or open *Settings → System → About*, and look for "64-bit operating system".
2. **Open the [latest release page](https://github.com/Alphagit8055/Render-Smooth/releases/latest).** Or click the **Download Latest Release** button above.
3. **Under *Assets*, click `RenderSmooth.exe`.** The file saves to your *Downloads* folder.
4. **Open the file.** If Windows shows *"Windows protected your PC"*, click **More info**, then **Run anyway**. This happens because the app isn't code-signed yet. Only download it from this page.
5. **(Optional) Run as Administrator.** Right-click `RenderSmooth.exe` → **Run as administrator**. You only need this for the hypervisor fix and full frame-time capture. Everything else works without it.
6. **If the Edge WebView2 Runtime is missing,** the app will tell you. Install it from [Microsoft's WebView2 page](https://developer.microsoft.com/microsoft-edge/webview2/). Most Windows 11 PCs already have it.
7. **First run:** open **Diagnose** and click **Run Diagnosis**. It shows a *Render Health* score and the fixes it recommends. Apply the ones you want from the **Fixes** page. Every change can be undone with **Settings → Undo all fixes**.

**Tip:** Start your emulator first, then open **Live Boost** or **FPS & Frame Time**. Both need the emulator running to show anything.

---

## 💬 Community and files

[![Telegram channel](https://img.shields.io/badge/Telegram-Channel-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/alphantechlabs)
[![Telegram chat](https://img.shields.io/badge/Telegram-Discussion%20Chat-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/alphantechlabschat)
[![Telegram DM](https://img.shields.io/badge/Telegram-DM%20for%20Help-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/Alpha0NemesiSS)
[![Telegram files](https://img.shields.io/badge/Telegram-Get%20All%20Files-26A5E4?style=for-the-badge&logo=telegram&logoColor=white)](https://t.me/alphantechlabsfiles)

- 📢 **Channel:** [@alphantechlabs](https://t.me/alphantechlabs): news and updates.
- 💬 **Discussion chat:** [@alphantechlabschat](https://t.me/alphantechlabschat): questions, tips and feedback.
- 🆘 **Help or private questions:** DM [@Alpha0NemesiSS](https://t.me/Alpha0NemesiSS).
- 📁 **All files:** [@alphantechlabsfiles](https://t.me/alphantechlabsfiles): downloads and extra files.

---

## ✨ Key features

- 🔍 **Diagnose:** checks Windows version, GPU, Hyper-V, the power plan and your emulator installs, then gives a Render Health score.
- 🛠 **Fixes:** switchable, reversible Windows settings for GPU routing, fullscreen optimisations, power plan, Game Bar, hypervisor and shader caches.
- 📊 **FPS & Frame Time:** live FPS, 1% lows, P99 frame time and stutter spikes, with live graphs and CSV export.
- 🚀 **Live Boost:** raises the emulator's priority, opts it out of EcoQoS throttling and can lower noisy background apps while you play.
- 🎨 **9 themes** with animated home-page backgrounds.
- 🪟 **Window glass:** Windows' own blur and Mica/Acrylic backdrops (Windows 10 and 11).
- 📜 **Activity Log:** colour-coded events with copy, save and clear.

---

## 📈 Performance results

These are the results from the maintainer's own test on one PC, comparing before and after applying Render Smooth:

- ✅ **~8% FPS Boost:** Even while pushing more frames, the system handled it perfectly.
- ✅ **22% FEWER STUTTERS:** The stutter rate dropped from **4.9%** down to **3.8%**!
- ✅ **Tighter Frame Pacing:** The graph went from a jagged mess to a smooth, dense line.
- ✅ **Stabilized 1% Lows:** No more sudden freezes when enemies push or grenades go off.

*Your results will depend on your hardware, emulator and game settings. To measure your own PC, use the **FPS & Frame Time** page before and after applying the fixes.*

---

## 🎯 What does this mean for you?

It means steadier aim, better hit registration, and a buttery-smooth experience when it matters most. 🎮💨

---

## 🛡 Why it's safe

- ✔️ Checks Virtualization, GPU Routing & Power settings
- ✔️ Applies backed-up fixes you can easily UNDO
- ✔️ Includes Live Boost monitoring

Every change is an ordinary Windows setting. The original value is saved first, and the details are in [What it changes, and how to undo it](#what-it-changes-and-how-to-undo-it).

---

## 🖼 Screenshots

<table>
  <tr>
    <td><a href="docs/screenshots/ui-home.png"><img src="docs/screenshots/ui-home.png" alt="Home page"></a><br><sub><b>Home</b></sub></td>
    <td><a href="docs/screenshots/ui-diagnose.png"><img src="docs/screenshots/ui-diagnose.png" alt="Diagnose page"></a><br><sub><b>Diagnose</b>: Render Health score and checks</sub></td>
  </tr>
  <tr>
    <td><a href="docs/screenshots/ui-fps-frame-time.png"><img src="docs/screenshots/ui-fps-frame-time.png" alt="FPS and Frame Time page"></a><br><sub><b>FPS &amp; Frame Time</b>: live PresentMon telemetry</sub></td>
    <td><a href="docs/screenshots/ui-fixes.png"><img src="docs/screenshots/ui-fixes.png" alt="Fixes page"></a><br><sub><b>Fixes</b>: reversible, with real applied status</sub></td>
  </tr>
  <tr>
    <td><a href="docs/screenshots/ui-live-boost.png"><img src="docs/screenshots/ui-live-boost.png" alt="Live Boost page"></a><br><sub><b>Live Boost</b>: engine priority and monitoring</sub></td>
    <td><a href="docs/screenshots/ui-activity-log.png"><img src="docs/screenshots/ui-activity-log.png" alt="Activity Log page"></a><br><sub><b>Activity Log</b>: every change, recorded</sub></td>
  </tr>
  <tr>
    <td><a href="docs/screenshots/ui-themes.png"><img src="docs/screenshots/ui-themes.png" alt="Themes page"></a><br><sub><b>Themes</b>: nine home-page themes</sub></td>
    <td><a href="docs/screenshots/ui-settings.png"><img src="docs/screenshots/ui-settings.png" alt="Settings page"></a><br><sub><b>Settings</b>: preferences, window glass and custom executables</sub></td>
  </tr>
</table>

---

## 🎯 Games you can run on the supported emulators

Render Smooth tunes the emulator, not the game. These games run on the emulators above and benefit from the fixes:

<p align="center">
  <img src="docs/logos/pubg-mobile-logo.png" alt="PUBG Mobile" height="110">&nbsp;&nbsp;&nbsp;&nbsp;
  <img src="docs/logos/bgmi-logo.png" alt="Battlegrounds Mobile India (BGMI)" height="110">
</p>

- **PUBG Mobile**
- **Battlegrounds Mobile India (BGMI)**

Game logos are trademarks of their owners (see the disclaimer below). Check your emulator's
own app store or game-support page to confirm a title runs on your build.

---

## 🎮 Supported emulators

| Emulator | Status |
| --- | --- |
| **GameLoop** (Tencent) | ✅ Detected automatically |
| **MuMu Player** (NetEase), NEMU core v4 and Chinese builds | ✅ Detected automatically |
| **MuMu Player**, MuMuVMM core 12 / v5.x | ✅ Detected automatically |
| **MuMu Player 6.0** | ✅ Detected automatically |
| **Custom emulators** | ➕ Add the process names or executables yourself in Settings. Protected and anti-cheat executables are refused. |

---

Render Smooth is a Windows desktop tool built around three promises:

- **No DLL injection. No render hooks.**
- **No reading or writing emulator memory or files.**
- **Anti-cheat and protected processes are never touched.**

> Render Smooth is an independent project. It is not affiliated with, endorsed by, or sponsored by
> Tencent (GameLoop), NetEase (MuMu Player), or Intel (PresentMon). All product names are trademarks
> of their owners.

---

## Contents

- [Features](#features)
- [Themes](#themes)
- [What it changes, and how to undo it](#what-it-changes-and-how-to-undo-it)
- [Safety rules](#safety-rules)
- [Window glass](#window-glass)
- [Requirements](#requirements)
- [Install and run](#install-and-run)
- [Build from source](#build-from-source)
- [Data and log files](#data-and-log-files)
- [Project layout](#project-layout)
- [Tests](#tests)
- [Known limitations](#known-limitations)
- [Legacy Tk version](#legacy-tk-version)
- [Contributing](#contributing)
- [Security](#security)
- [Credits](#credits)
- [License](#license)

---

## Features

The interface has these pages:

| Page | What it does |
| --- | --- |
| **Home** | Full-window theme video behind the hero, quick actions, and the module shortcuts. |
| **Diagnose** | Checks Windows version, GPU, Hyper-V, the power plan, and the GameLoop / MuMu installs. Produces a Render Health score and quick fixes. |
| **FPS & Frame Time** | Live FPS, 1% lows, P99 frame time, jitter and stutter spikes from the bundled PresentMon 2.3.1. Live graphs and CSV export. |
| **Fixes** | Working checkboxes for each reversible system fix, with the real applied / not-applied status from Windows. |
| **Live Boost** | Raises the emulator engine priority and opts it out of EcoQoS throttling, and can lower noisy background apps while the emulator runs. Has a live status and CPU graph. |
| **Activity Log** | Colour-coded event stream with copy, save and clear. |
| **Themes** | Pick one of nine home-page themes. Shows a preview of each. |
| **Settings** | Auto-start options, extra process names, custom emulator executables, window glass, undo all fixes, and the safety reference. |

### Frame-time telemetry

Intel PresentMon 2.3.1 (x64) is bundled inside the release, so there is no separate download. Full
ETW capture needs Administrator rights.

---

## Themes

There are nine home-page themes. Each one is a looping video, shown full-window behind the hero text
with a dim layer so the text stays readable.

| # | Theme | Source |
| --- | --- | --- |
| 1 | Render Smooth Main (default) | `assets/main.mp4` |
| 2 | Shadow Protocol | `assets/video.mp4` |
| 3 | Six Eyes Limitless | `assets/video 2.mp4` |
| 4 | Venom Eclipse | `assets/video 3.mp4` |
| 5 | Crimson Ronin | `assets/video 4.mp4` |
| 6 | Violet Eclipse Blade | `assets/video 5.mp4` |
| 7 | Golden Dragon Archer | `assets/video 6.mp4` |
| 8 | Void Sovereign | `assets/video 7.mp4` |
| 9 | Ember Crown | `assets/video 8.mp4` |

The app plays the upscaled 1920×1080 copies in `assets/hd/`. Those were made from the
736×414 originals with a Lanczos filter (`tools/windows_build/upscale_themes.py`). Upscaling
removes some blocking, but it can't add detail the source doesn't have.

The theme changes the accent colours only. The black dim and the bottom fade stay the same for every theme.

---

## What it changes, and how to undo it

Each fix is a normal Windows setting. Before a fix changes anything, Render Smooth writes the old
value to `%APPDATA%\RenderSmooth\backup.json`. **Undo all fixes** restores those values.

| Fix | What it does | Needs admin | Default |
| --- | --- | --- | --- |
| Force high-performance GPU | Sets the Windows Graphics preference to *High performance* for emulator executables. | No | On |
| Disable fullscreen optimisations | Sets `DISABLEDXMAXIMIZEDWINDOWEDMODE` on emulator executables to reduce window-mode frame-pacing stutter. | No | On |
| High performance power plan | Switches Windows to the High performance power plan. | No | Off |
| Disable Game Bar background capture | Turns off GameDVR background recording. | No | Off |
| Turn off the hypervisor at boot | Sets `hypervisorlaunchtype` off for native VT-x / SVM speed. **Affects WSL2 and Docker until you undo it. Needs a restart.** | Yes | Off |
| Clear GPU shader caches | Deletes stale DirectX / NVIDIA / AMD shader caches. They rebuild on the next launch. | No | Off (run it when needed) |

**Live Boost** changes process priority and EcoQoS state while the emulator runs. It undoes those
changes when you stop it.

---

## Safety rules

These rules are enforced in the code and are meant to hold for every change, including future ones:

1. **No DLL injection.** Nothing is loaded into another process.
2. **No render hooks.** Nothing intercepts the graphics API of another process.
3. **No reading or writing emulator memory or files.** The app never opens emulator data.
4. **Anti-cheat and protected processes are never touched.** The protected list is in `rs_core.py`.
   Custom executables are checked against it, and protected ones are refused.
5. **Every system change is backed up and fully undoable** in `backup.json`.

If you find a change that breaks one of these rules, see [SECURITY.md](SECURITY.md).

---

## Window glass

The app window can use Windows' own backdrop effect, so the desktop blurs through the window body
and panels. This is off on Home, where the video stays sharp. Settings → **Window glass** controls it:

| Mode | Windows version | Effect |
| --- | --- | --- |
| **Auto** | Chooses the best mode for your build | |
| **Acrylic (Windows 11 22H2+)** | Windows 11 build 22621 and later | Live Acrylic with a tint |
| **Mica (Windows 11)** | Windows 11 build 22000 and later | Mica backdrop |
| **Acrylic (Windows 10 1803+)** | Windows 10 1803 (build 17134) and later | Accent-policy acrylic with a tint |
| **Blur** | Older builds | Plain blur behind the window |
| **Off** | Any | Solid window, as before |

Each mode change is written to the Activity Log with the resolved mode and the Windows build number.
Tint strength sets how dark the tint over the glass is. Windows fixes the blur amount itself.

Window glass is new and still being verified across Windows builds. If it doesn't show on your PC,
choose **Off**, and please open an issue with the Windows build number and the `webview2.log` lines
that start with `window glass:`.

---

## Requirements

- **Windows 10 or 11, 64-bit.**
- **Microsoft Edge WebView2 Runtime.** Render Smooth uses the WebView2 Runtime, not the full Edge
  browser. The maintainer has tested it with runtime 159.0.4402.78. Install it from
  <https://developer.microsoft.com/microsoft-edge/webview2/> if it's missing.
- **Administrator rights** for the hypervisor fix and for full PresentMon ETW capture. Everything else
  works without them.
- **To run from source:** Python 3.9 or newer on Windows, with `psutil` (`pip install psutil`). The app
  refuses to start without it.
- **To build from source:** the packages in `requirements.txt` plus PyInstaller (see
  [Build from source](#build-from-source)).

---

## Install and run

### From a release (recommended)

1. Download `RenderSmooth.exe` from the [latest release](https://github.com/Alphagit8055/Render-Smooth/releases/latest).
2. Run it. Accept the Administrator prompt if you want the hypervisor fix or full PresentMon capture.

The release exe is **not code-signed yet**, so Windows SmartScreen may warn you the first time. If the release
notes list a SHA256 for the exe, check it before you run the file.

### From source

```bat
git clone https://github.com/Alphagit8055/Render-Smooth.git
cd Render-Smooth
python web_app.py
```

`web_app.py` opens the same window the release uses, with the web UI in `web/` and the assets in `assets/`.
Running from source needs `psutil` installed (see [Requirements](#requirements)).

---

## Build from source

Two ways are available.

**Simple build (PyInstaller): `build.bat`.** Put the official Intel PresentMon 2.3.1 x64 executable at
`assets\PresentMon.exe`, then run `build.bat`. It produces `dist\RenderSmooth\RenderSmooth.exe`. Pass `onefile` as an argument to also get a single
file, `dist\RenderSmooth-onefile.exe`. Use this for local builds.

**Release build: `tools/windows_build/build_exe3.py`.** This is the pipeline the maintainer uses for
the published release. It needs prebuilt toolchain artifacts in `/tmp` (a reference bootloader, a
CPython 3.15 compiler, and a PyInstaller tree) that are not part of this repository, so it is not
expected to run from a fresh clone. It's kept here for transparency.

---

## Data and log files

Everything the app writes lives under `%APPDATA%\RenderSmooth\`:

| File | Contents |
| --- | --- |
| `backup.json` | The original value of every changed Windows setting. Used by *Undo all fixes*. |
| `config.json` | Settings: profiles, theme, window glass, custom executables. |
| `webview2.log` | Startup and window log. Useful for bug reports. |
| `crash.log` | Full traceback if the app fails to start. |
| `webui\` | WebView2 user data (browser cache, local storage). |

---

## Project layout

```
web_app.py            Window host (ctypes WebView2), local web server, RPC bridge, app entry point
rs_core.py            Backend: diagnostics, fixes, backups, Live Boost, PresentMon, themes, config
glass.py              Windows window glass (DWM backdrop and accent policy), stdlib ctypes only
web/                  The UI: index.html, app.css (design tokens), glass.css, app.js, header.*
assets/               Logo, PresentMon, WebView2Loader.dll, theme videos (assets/hd/ = 1080p copies),
                      theme previews
docs/screenshots/     Screenshots of the home page
tests/web/            UI smoke test (jsdom) and its boot-file generator
tools/windows_build/  Build scripts (PyInstaller pipeline, theme upscaling, script joining)
build.bat             Simple PyInstaller build
```

Legacy files from the original Tk version are still in the repository. They are not used by the web
app. See [Legacy Tk version](#legacy-tk-version).

---

## Tests

The web UI has a headless smoke test that runs in Node with jsdom.

```bash
npm install --prefix /tmp/jsdom jsdom                # any folder outside the repo works
python tests/web/make_boot.py /tmp/jsdom/boot.json    # writes the bootstrap data the test loads
NODE_PATH=/tmp/jsdom/node_modules BOOT_JSON=/tmp/jsdom/boot.json node tests/web/ui_smoke.js
```

Run these from the repository root. The test checks Home navigation, theme switching, the fix and
Live Boost calls, the PresentMon start, and the Activity Log. It fails on any uncaught JavaScript error.

Python modules can be checked with `python -m py_compile web_app.py rs_core.py glass.py`.
Window glass can't be exercised outside Windows. `glass.glass_resolve()` is pure and can be tested anywhere.

---

## Known limitations

- **Windows only.** The fixes and the window host use Windows APIs.
- **Unsigned release.** There is no code-signing certificate yet, so SmartScreen warnings are expected.
- **Theme video quality.** The source videos are 736×414. The 1080p copies are upscaled, so they are
  cleaner but not truly sharper.
- **Window glass** is new and not yet verified on every Windows build. See [Window glass](#window-glass).
- **Live Boost and PresentMon need the emulator running.** Without it, there is nothing to measure or boost.
- **Repository size.** Earlier release binaries remain in the git history, so a clone is large.
  Release exes are attached to GitHub releases, not committed.

---

## Legacy Tk version

The first version of Render Smooth used Tkinter. Its files are still in the repository:
`rendersmooth.py`, `glrs.py`, `glrs_new.py`, `glrs_v1_backup.py`, `ui_part1.py` to `ui_part5.py`,
`assemble.py`, `glrs.spec`, `GameLoopRenderSmoother.spec`, `prepare_tk_runtime.py`, and `prep_fonts.py`.
The current app is the web UI. `requirements.txt` lists `customtkinter` for the legacy version only.

---

## Contributing

Bug reports, feature ideas and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md)
first. Please keep the safety rules above intact in every change.

---

## Security

To report a vulnerability, follow [SECURITY.md](SECURITY.md). Please don't open a public issue for a
security problem.

---

## Credits

- **Intel PresentMon**: the frame-time telemetry engine, bundled as `assets/PresentMon.exe`.
  Source and licence: <https://github.com/GameTechDev/PresentMon>.
- **Microsoft Edge WebView2**: the window host runtime.
- **Inter** and **JetBrains Mono** fonts, from Fontsource (see `fonts/`).
- **Render Smooth 3.0 design system**: the colour tokens and layout in `web/app.css`.

Created by **Alpha N** (Telegram [@Alpha0NemesiSS](https://t.me/Alpha0NemesiSS)).

---

## License

Render Smooth is released under the [MIT License](LICENSE). Copyright (c) 2026 Alpha N.
