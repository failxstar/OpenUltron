@echo off
rem Removes OpenUltron shortcuts and the uninstall entry (keeps your data).
rem Add -Purge to also delete settings, memory and logs in %%USERPROFILE%%\.openjarvis.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" -Uninstall %*
pause
