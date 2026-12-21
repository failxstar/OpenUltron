@echo off
setlocal
cd /d "%~dp0"
title ULTRON X - Local Assistant
if not exist ".venv\Scripts\pythonw.exe" (
  echo Missing project environment. See ULTRON-X.md.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -I -B localx\desktop.py
