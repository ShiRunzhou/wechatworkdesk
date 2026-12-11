@echo off
cd /d "%~dp0"
if not exist "%~dp0.venv\Scripts\python.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\bootstrap.ps1"
    if errorlevel 1 pause
    exit /b
)
"%~dp0.venv\Scripts\python.exe" "%~dp0tools\assistant_launcher.py"
if errorlevel 1 pause
