@echo off
rem Start Family Calendar by itself when you sign in to Windows (no window to keep open).
rem Usage: scripts\windows-autostart.cmd            turn it on, and start the calendar now
rem        scripts\windows-autostart.cmd restart    restart it (after an update)
rem        scripts\windows-autostart.cmd status     is it on, and is it running?
rem        scripts\windows-autostart.cmd remove     turn it off, and stop the calendar
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows-autostart.ps1" %*
