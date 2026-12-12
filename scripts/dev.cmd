@echo off
rem Run the app locally with auto-reload, on Windows.
rem Usage: scripts\dev.cmd            (this computer only)
rem        scripts\dev.cmd --lan      (also reachable from phones and tablets on your Wi-Fi;
rem                                    allow it through Windows Firewall when asked)
setlocal
cd /d "%~dp0.."
set HOST=127.0.0.1
if /i "%~1"=="--lan" set HOST=0.0.0.0
rem Proxy headers: behind `tailscale serve` (on this computer) the app sees https correctly.
uv run uvicorn app.main:app --reload --host %HOST% --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1
