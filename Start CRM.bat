@echo off
title CS-CRM (keep this window open)
cd /d "%~dp0"

set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY (
  echo.
  echo  Python is not installed on this computer.
  echo  1. Download it from https://www.python.org/downloads/
  echo  2. While installing, TICK "Add python.exe to PATH"
  echo  3. Then double-click "Start CRM" again.
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo  First run: setting up, this takes a minute...
  %PY% -m venv .venv || (echo Could not create the Python environment. & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt || (echo Package install failed - check the internet connection. & pause & exit /b 1)
)

".venv\Scripts\python.exe" run_desktop.py %*
pause
