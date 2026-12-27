@echo off
cd /d "%~dp0"
set "PATH=%PATH%;%LOCALAPPDATA%\Microsoft\WinGet\Links;%USERPROFILE%\.local\bin;%ProgramFiles%\Tailscale"
where tailscale >nul 2>nul || winget install --id Tailscale.Tailscale -e --accept-source-agreements --accept-package-agreements
uv run --no-dev python -m assistant.connect_phone
pause
