@echo off
rem Builds dist\Cairn142FlasherM9.exe, a single file that needs no Python.
cd /d "%~dp0"
python -m pip install -r requirements.txt pyinstaller || exit /b 1
python -m PyInstaller --noconfirm --onefile --windowed --name Cairn142FlasherM9 ^
  --collect-data esptool --add-data "web;web" launcher.py
