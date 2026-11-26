@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" trade_desk.py
) else (
  python trade_desk.py
)
if errorlevel 1 pause
