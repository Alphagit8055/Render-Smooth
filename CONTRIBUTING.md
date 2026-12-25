# Contributing to Render Smooth

Thanks for helping. Render Smooth is a small Windows tool, so changes should stay small, reversible
and easy to review.

## Ground rules

These rules are part of the design. A change that breaks one of them will not be merged:

1. **No DLL injection and no render hooks.**
2. **No reading or writing emulator memory or files.**
3. **Never touch anti-cheat or protected processes.** Do not add a way around the protected list in
   `rs_core.py`, including through custom executables.
4. **Every system change must be backed up** in `backup.json` and fully undoable.
5. **Use only the WebView2 Runtime.** Do not add a dependency on the full Edge browser.
6. **Standard library first.** The window host and the glass code use only `ctypes` and the standard
   library. Discuss before adding a package.

## Getting started

1. Fork the repository and create a branch from `main`.
2. Run the app from source: `python web_app.py` (Windows, Python 3.9+, `pip install psutil`).
3. Make the change. Keep the diff focused: one fix or feature per pull request.
4. Check it:
   - `python -m py_compile web_app.py rs_core.py glass.py`
   - the UI smoke test (see the README, [Tests](README.md#tests))
   - for Windows-only behaviour (fixes, window glass, WebView2), test on a real Windows 10 or 11 PC
     and say which build you used.
5. Open a pull request with a clear description, what you tested, and a screenshot for UI changes.

## Style

- Python: follow the code around your change. Keep functions short and comment only the non-obvious
  parts (Windows API quirks, COM vtable indices, byte layouts).
- Web UI (`web/`): use the design tokens in `web/app.css`. Keep the theme system intact: themes change
  the accent colours and video only.
- Do not commit build output (`dist/`, `build/`), personal paths, logs, or secrets. `.gitignore`
  covers most of these.

## Reporting bugs

Open an issue and include:

- Windows version and build number (`winver`), and the WebView2 Runtime version
- what you did, what you expected, and what happened
- `%APPDATA%\RenderSmooth\webview2.log` and, if the app failed to start, `crash.log`

Remove anything personal from the logs before you attach them.

## Licensing of contributions

By contributing, you agree that your contribution is licensed under the MIT License of this project.
