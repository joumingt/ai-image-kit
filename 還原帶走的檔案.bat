@echo off
rem Restore the zip made by the pack .bat: put the zip on the Desktop / in Downloads,
rem or drag the zip onto this file. Files that already exist and differ are backed up
rem to %TEMP% first. See tools\carry\carry.ps1.
rem
rem Pure ASCII on purpose: all the Chinese UI is in the .ps1.

cd /d "%~dp0"

rem Started from a PowerShell 7 window, PSModulePath points at PowerShell 7 modules
rem and Windows PowerShell 5.1 then fails to load its own; clear it so 5.1 uses its defaults.
set PSModulePath=

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\carry\carry.ps1" -Mode restore -Zip "%~1"
pause
