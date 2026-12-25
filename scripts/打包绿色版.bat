@echo off
setlocal
if /I "%~1"=="/?" goto help
cd /d "%~dp0.." || exit /b 1
if /I not "%~1"=="/isolated" (
    echo Please specify /isolated to build a fresh preview. 1>&2
    exit /b 2
)
"env_new\Scripts\python.exe" -E -s -X utf8 scripts\build_portable.py
exit /b %errorlevel%
:help
echo Usage: portable builder /isolated
exit /b 0
