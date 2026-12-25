@echo off
setlocal
cd /d "%~dp0"
REM Make zipped Tcl/Tk script libraries visible to PyInstaller (Python 3.15+).
for /f "tokens=1,* delims==" %%A in ('python prepare_tk_runtime.py') do (
    if "%%A"=="TCL_LIBRARY" set "TCL_LIBRARY=%%B"
    if "%%A"=="TK_LIBRARY" set "TK_LIBRARY=%%B"
)
if not defined TCL_LIBRARY (
    echo Could not locate Tcl/Tk runtime libraries.
    pause
    exit /b 1
)
if not defined TK_LIBRARY (
    echo Could not locate Tcl/Tk runtime libraries.
    pause
    exit /b 1
)
python -m pip install --upgrade pyinstaller psutil customtkinter pillow
if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
)
python -m PyInstaller --noconsole --onefile --uac-admin --add-data "fonts;fonts" --add-data "assets;assets" --version-file version_info.txt --icon assets/app.ico --name GameLoopRenderSmoother glrs.py
set "BUILD_RESULT=%ERRORLEVEL%"
if exist ".tk_runtime" rmdir /s /q ".tk_runtime"
echo.
if "%BUILD_RESULT%"=="0" (echo Done. Your exe is in the dist folder.) else (echo Build failed.)
pause
exit /b %BUILD_RESULT%
