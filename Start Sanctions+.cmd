@echo off
rem Double-click to run Sanctions+ locally. First run sets up a virtual
rem environment and installs requirements; later runs just start the app.
rem Close this window to stop the server.
setlocal
cd /d "%~dp0ubograph"

where py >nul 2>nul
if errorlevel 1 (
  echo Python not found. Install Python 3.12, then run this again:
  echo     winget install Python.Python.3.12
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the virtual environment...
  py -3.12 -m venv .venv 2>nul
  if not exist ".venv\Scripts\python.exe" (
    echo Python 3.12 not found, using the default Python instead.
    py -3 -m venv .venv
  )
  if not exist ".venv\Scripts\python.exe" (
    echo Could not create the virtual environment.
    pause
    exit /b 1
  )
)

echo Checking requirements...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
  echo Installing requirements failed. See the message above.
  pause
  exit /b 1
)

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo Created ubograph\.env with no keys - the app runs on demo data until you add them.
)

echo.
echo Sanctions+ is starting at http://localhost:5000/app/
echo Presentation mode: http://localhost:5000/app/?demo=1
echo Close this window to stop it.
echo.
start "" /b powershell -NoProfile -Command "Start-Sleep -Seconds 3; Start-Process 'http://localhost:5000/app/'"
".venv\Scripts\python.exe" server.py
pause
