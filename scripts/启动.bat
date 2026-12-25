@echo off
setlocal
if /I "%~1"=="/?" goto help
cd /d "%~dp0.." || exit /b 1
set "PY=python.exe"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "env_new\Scripts\python.exe" set "PY=env_new\Scripts\python.exe"
if /I "%~1"=="--isolated-edge" goto edge
"%PY%" -E -s -X utf8 desktop_app.py
exit /b %errorlevel%
:edge
"%PY%" -E -s -X utf8 desktop_app.py --isolated-edge
exit /b %errorlevel%
:help
echo Usage: desktop launcher [--isolated-edge]
exit /b 0
