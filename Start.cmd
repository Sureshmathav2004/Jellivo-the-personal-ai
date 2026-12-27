@echo off
cd /d "%~dp0"
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links;%USERPROFILE%\.local\bin"
title Nova is starting
uv sync --no-dev --quiet || goto failed
start "" ".venv\Scripts\pythonw.exe" hidden.pyw
exit /b 0
:failed
echo.
echo Nova could not start. The lines above say why.
pause
exit /b 1
