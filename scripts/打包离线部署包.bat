@echo off
setlocal
if /I "%~1"=="/?" goto help
cd /d "%~dp0.." || exit /b 1
set "PY=python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "env_new\Scripts\python.exe" set "PY=env_new\Scripts\python.exe"
"%PY%" -E -s -X utf8 scripts\export_release.py offline
exit /b %errorlevel%
:help
echo Usage: export_release.py offline - new output under dist only
exit /b 0
