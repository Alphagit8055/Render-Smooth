Render Smooth 3.0
by Alpha N (@Alpha0NemesiSS)

What's New in This Build
------------------------
- Render Smooth 3.0 Dark Violet UI matching the exact Render Smooth 3.0 design
  tokens (#0B0714 surface, #110B1E sidebar, #171028 cards, #7C3AED primary,
  #A855F7 glow, #C084FC lavender, #34D399 success, #FBBF24 warning, #FB7185 error).
- Added a dedicated Home landing page with Render Health score, 4 live overview
  cards (Diagnostics, Fixes Working, Live Boost, Bundled PresentMon FPS), and
  one-click interactive quick controls.
- Replaced dark Windows 'clam' checkboxes with custom high-contrast interactive
  checkboxes (SmoothCheckBox) everywhere — clicking any fix or option checkbox
  immediately applies/toggles it, queries live Windows Registry / powercfg /
  bcdedit state, and clearly shows a live badge:
    ● APPLIED · WORKING  |  ● WORKING (N boosted)  |  ● WORKING (NN.N FPS)
    ○ NOT APPLIED        |  ○ OFF                  |  ⚠ NEEDS ADMIN / ADD EXE
- Intel PresentMon 2.3.1 x64 (signed by Intel Corporation) is now BUNDLED
  directly inside RenderSmooth.exe (and assets/PresentMon.exe) — zero separate
  download required! It automatically extracts to %APPDATA%\RenderSmooth\bin\PresentMon.exe
  on launch so FPS & frame-time monitoring works out of the box offline.

Pages & Features
----------------
- Home: landing dashboard, live Render Health score, overview cards, and quick
  interactive checkboxes with live working status indicators.
- Diagnose: inspects Windows build, CPU, RAM, Hyper-V/VBS, Memory Integrity,
  GPUs/drivers, power plan, Game Bar background capture, GameLoop & MuMu Player
  (Nemu core v4 / Chinese builds, MuMuVMM core 12 / v5.x, MuMu 6.0) with quick
  one-click fix buttons and report export.
- FPS & Frame Time: built-in Intel PresentMon 2.3.1 read-only Windows ETW
  telemetry — Live FPS, Avg FPS, 1% Low, 0.1% Low, Avg / P95 / P99 frame times
  (ms), jitter, stutters, smoothness score (0-100), dual live frame-time & FPS
  graphs, frame-time distribution histogram, Present Mode & GPU Busy readout,
  and CSV export.
- Fixes: 6 reversible Windows & emulator fixes with live verified working status
  badges, per-row Apply/Undo buttons, batch Apply/Undo, target exe manager, and
  automatic backup in %APPDATA%\RenderSmooth\backup.json.
- Live Boost: background engine scheduler that raises GameLoop & MuMu Player
  engine processes to High priority and opts them out of Windows EcoQoS /
  power throttling, optionally lowers competing background apps (>8% CPU) to
  Below Normal (restored on stop, never closes anything), tracks live stats &
  scheduler stalls, and mirrors live PresentMon FPS telemetry.
- Activity Log & Settings: color-coded event log (copy/save/clear), auto-start
  preferences, backup folder shortcut, and one-click Undo Every Applied Fix.

Usage
-----
1. Run RenderSmooth.exe as Administrator (or run: pip install psutil && python rendersmooth.py).
   Administrator rights are required for the hypervisor fix and PresentMon ETW capture.
2. Home page: see system health, live status cards, and toggle quick controls
   with instant working-status feedback.
3. Fixes page: click any checkbox or Apply button to apply immediately — the
   green "● APPLIED · WORKING" badge verifies live Windows state.
4. FPS & Frame Time page: click the PresentMon checkbox or "Start Monitor" —
   Intel PresentMon 2.3.1 is already bundled inside RenderSmooth.exe.
5. Live Boost page: check GameLoop / MuMu Player and click "Start Live Boost".

Hard Safety Rules
-----------------
- No DLL injection
- No render hooks
- No reading or writing emulator memory or files
- Never touches anti-cheat or protected processes
- Every system change is backed up and undoable

Logo & Branding
---------------
- Preserves assets/logo.png, assets/header banner.png, assets/logo.ico untouched.
