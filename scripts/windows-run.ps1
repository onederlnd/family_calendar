# Keeps Family Calendar running in the background (started by the task windows-autostart.ps1
# makes). If the calendar stops, it starts again after a few seconds. Not meant to be run by hand:
# use scripts\dev.cmd to run it in a window.
param([string]$Uv = "uv")
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
$Logs = Join-Path $Repo "data\logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$Log = Join-Path $Logs "calendar.log"
# Tells the app this loop will start it again, so Parents > Updates can restart it by itself.
$env:FC_RESTARTS_ITSELF = "1"

while ($true) {
    # Keep the log from growing without end: start a fresh one past 5 MB.
    if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 5MB) { Move-Item -Force $Log "$Log.old" }
    Add-Content $Log "$(Get-Date -Format s) Starting Family Calendar"
    # Same as `scripts\dev.cmd --lan`, without auto-reload.
    & $Uv run --frozen uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 *>> $Log
    Add-Content $Log "$(Get-Date -Format s) Stopped (exit code $LASTEXITCODE); starting again in 10 seconds"
    Start-Sleep -Seconds 10
}
