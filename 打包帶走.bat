@echo off
rem Pack the files ai-image-kit needs but git does not track (img\, account names,
rem window language, the pinned gemini-webapi version, Claude Code memory) into a zip
rem on the Desktop, keeping the folder layout. Also warns about uncommitted / unpushed work.
rem The list lives in tools\carry\carry.ps1. On the new computer run the restore .bat.
rem Developer tool only: export-ignore keeps it out of the release zip.
rem
rem Pure ASCII on purpose: all the Chinese UI is in the .ps1.

cd /d "%~dp0"

rem Started from a PowerShell 7 window, PSModulePath points at PowerShell 7 modules
rem and Windows PowerShell 5.1 then fails to load its own; clear it so 5.1 uses its defaults.
set PSModulePath=

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\carry\carry.ps1" -Mode pack
pause
