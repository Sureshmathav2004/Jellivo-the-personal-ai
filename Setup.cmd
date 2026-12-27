@echo off
cd /d "%~dp0"
where uv >nul 2>nul || winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links;%USERPROFILE%\.local\bin"
uv sync --no-dev || goto failed
echo.
echo Ready. Double-click "Start.cmd" to begin.
pause
exit /b 0
:failed
echo.
echo Setup did not finish. The lines above say why.
pause
exit /b 1
