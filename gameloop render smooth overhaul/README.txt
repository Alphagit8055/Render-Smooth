Render Smooth v3.0
by Alpha N (@Alpha0NemesiSS)

What it does
------------
- Diagnoses and fixes Windows settings that hurt GameLoop and MuMu Player
  (Nemu core v4 / Chinese builds, MuMuVMM core 12 / v5.x, MuMu 6.0).
- Live Boost: runs in the background while you play. Raises the emulator engine
  process to High priority and opts it out of Windows power / EcoQoS throttling,
  optionally lowers competing background apps (>8% CPU) to Below Normal
  (restored on stop, never closes anything), and tracks live stats plus a
  scheduler-stall counter.
- PresentMon FPS & Frame-Time Panel: live read-only Windows ETW frame telemetry
  powered by Intel PresentMon (v1.x and v2.x compatible) — Live FPS, Avg FPS,
  1% Low, 0.1% Low, Avg / P95 / P99 frame times (ms), jitter, stutters,
  smoothness score (0-100), dual live frame-time/FPS graphs, frame-time
  distribution histogram, Present Mode & GPU Busy readout, and CSV export.
  Includes built-in one-click official PresentMon downloader and manual picker.
- Reversible fixes: GPU preference (high-performance GPU), fullscreen
  optimizations, High performance power plan, Windows Game Bar background
  capture toggle, optional hypervisor toggle, and Windows GPU driver shader
  cache clearing. Every registry/system change is backed up in
  %APPDATA%\RenderSmooth\backup.json and can be undone at any time.

Usage
-----
1. Run RenderSmooth.exe as Administrator (or run: pip install psutil && python rendersmooth.py).
   Administrator rights are required for the hypervisor fix and PresentMon ETW capture.
2. Diagnose tab: click "Run Diagnosis" to inspect your PC and emulators.
3. FPS & Frame Time tab: click "Download Official PresentMon" (or browse to
   PresentMon.exe), select your target emulator (Auto or specific PID), and click
   "Start FPS Monitor".
4. Fixes tab: apply or undo reversible fixes for detected emulator executables.
5. Live Boost tab: select GameLoop and/or MuMu Player and click "Start Live Boost".

Hard Safety Rules
-----------------
- No DLL injection
- No render hooks
- No reading or writing emulator memory or files
- Never touches anti-cheat or protected processes
- Every system change is backed up and undoable

Logo & Branding
---------------
- Uses assets/logo.png, assets/logo.ico, and assets/header banner.png automatically.
