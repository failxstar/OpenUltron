@echo off
rem Installs OpenUltron for this Windows user (shortcuts + uninstall entry).
rem Options are passed through, e.g.:
rem   Install OpenUltron.cmd -AutoStart -Start
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 pause
