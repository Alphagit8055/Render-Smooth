@echo off
cd /d "%~dp0"
echo ===================================================
echo   Building Render Smooth v3.0 (Windows x64)
echo ===================================================
python -m pip install --upgrade pip
python -m pip install "psutil>=5.9" "pyinstaller>=6.0"
if not exist "..\assets\logo.ico" (
    echo [ERROR] ..\assets\logo.ico not found!
    pause
    exit /b 1
)
python -m PyInstaller --noconfirm --clean --noconsole --onefile --uac-admin ^
    --name RenderSmooth ^
    --icon "..\assets\logo.ico" ^
    --add-data "..\assets\logo.ico;assets" ^
    --add-data "..\assets\logo_64.png;assets" ^
    --add-data "..\assets\logo_40.png;assets" ^
    --add-data "..\assets\header_left.png;assets" ^
    --add-data "..\assets\header_right.png;assets" ^
    --add-data "..\assets\header_banner_strip.png;assets" ^
    --add-data "..\assets\header banner.png;assets" ^
    --add-data "..\assets\logo.png;assets" ^
    rendersmooth.py
echo.
echo Build complete: dist\RenderSmooth.exe
pause
