@echo off
setlocal
if /I "%~1"=="/?" goto help
cd /d "%~dp0.." || exit /b 1
where ollama >nul 2>&1
if errorlevel 1 (
    echo Install Ollama and make sure ollama.exe is on PATH. 1>&2
    exit /b 1
)
ollama pull qwen3:8b || exit /b 1
ollama list
exit /b %errorlevel%
:help
echo Usage: setup_ollama.bat - download qwen3:8b using the Ollama CLI
exit /b 0
