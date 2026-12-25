@echo off
setlocal
cd /d "%~dp0"
python -m pip install --upgrade pyinstaller psutil pillow
if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
)
if not exist "assets\PresentMon.exe" (
    echo assets\PresentMon.exe is missing! Place official Intel PresentMon-2.3.1-x64.exe at assets\PresentMon.exe first.
    pause
    exit /b 1
)
python -O -m PyInstaller --noconsole --onedir --noupx --uac-admin --exclude-module tkinter --exclude-module unittest --exclude-module test --exclude-module pydoc_data --exclude-module lib2to3 --add-data "assets;assets" --add-data "web;web" --version-file version_info.txt --icon assets/logo.ico --name RenderSmooth web_app.py
if errorlevel 1 (
    echo Build failed.
    pause
    exit /b 1
)
if /i "%~1"=="onefile" (
    python -O -m PyInstaller --noconsole --onefile --noupx --uac-admin --exclude-module tkinter --exclude-module unittest --exclude-module test --exclude-module pydoc_data --exclude-module lib2to3 --add-data "assets;assets" --add-data "web;web" --version-file version_info.txt --icon assets/logo.ico --name RenderSmooth-onefile web_app.py
)
set "BUILD_RESULT=%ERRORLEVEL%"
echo.
if "%BUILD_RESULT%"=="0" (echo Done. Your RenderSmooth build is in the dist folder.) else (echo Build failed.)
pause
exit /b %BUILD_RESULT%
