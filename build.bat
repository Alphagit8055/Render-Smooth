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
python -m PyInstaller --noconsole --onefile --uac-admin --add-data "assets;assets" --version-file version_info.txt --icon assets/logo.ico --name RenderSmooth rendersmooth.py
set "BUILD_RESULT=%ERRORLEVEL%"
echo.
if "%BUILD_RESULT%"=="0" (echo Done. Your RenderSmooth.exe is in the dist folder.) else (echo Build failed.)
pause
exit /b %BUILD_RESULT%
