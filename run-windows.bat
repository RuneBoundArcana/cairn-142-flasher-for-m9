@echo off
rem First run creates a private Python environment, later runs just start the app.
cd /d "%~dp0"
set "VENV=%LOCALAPPDATA%\m9flasher-venv"
if not exist "%VENV%\Scripts\python.exe" (
  py -3.12 -m venv "%VENV%" 2>nul || py -3.11 -m venv "%VENV%" 2>nul || py -3 -m venv "%VENV%" || goto :fail
)
rem Checked every time, so an interrupted install is finished on the next run.
"%VENV%\Scripts\python.exe" -c "import esptool, serial, PIL" >nul 2>&1 || (
  "%VENV%\Scripts\python.exe" -m pip install -r requirements.txt || goto :fail
)
"%VENV%\Scripts\python.exe" -m m9flasher %*
exit /b %errorlevel%
:fail
echo Setup failed. Install Python 3.12 from python.org and try again.
pause
exit /b 1
