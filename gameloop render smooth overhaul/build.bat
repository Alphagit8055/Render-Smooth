@echo off
REM Builds RenderSmooth.exe (asks for admin on launch). Put logo.png / logo.ico in the assets folder first.
set ICON=
if exist assets\logo.ico set ICON=--icon assets\logo.ico
set DATA=
if exist assets set DATA=--add-data "assets;assets"
py -m pip install --upgrade pyinstaller psutil
py -m PyInstaller --noconsole --onefile --uac-admin --name RenderSmooth %ICON% %DATA% rendersmooth.py
echo.
echo Done. Your exe is in the dist folder.
pause
