# Keeps Family Calendar running in the background (started by the task windows-autostart.ps1
# makes). If the calendar stops, it starts again after a few seconds. If it's still running but
# stops answering (stuck), it's stopped and started again too. Not meant to be run by hand:
# use scripts\dev.cmd to run it in a window.
param([string]$Uv = "uv")
$Repo = Split-Path -Parent $PSScriptRoot
Set-Location $Repo
$Logs = Join-Path $Repo "data\logs"
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$Log = Join-Path $Logs "calendar.log"
# The calendar holds calendar.log open while it runs, so notes made meanwhile go here.
$WatchLog = Join-Path $Logs "watchdog.log"
# Tells the app this loop will start it again, so Parents > Updates can restart it by itself.
$env:FC_RESTARTS_ITSELF = "1"

$Health = "http://127.0.0.1:8000/healthz"
$CheckEvery = 30      # seconds between checks
$StartupGrace = 120   # seconds to let it start (and finish a database upgrade) before checking
$MaxMisses = 4        # checks in a row with no answer before it counts as stuck (about 2 minutes)

function Test-Answers {
    try {
        $r = Invoke-WebRequest -Uri $Health -UseBasicParsing -TimeoutSec 15
        return $r.StatusCode -eq 200
    } catch {
        return $false
    }
}

while ($true) {
    # Keep the log from growing without end: start a fresh one past 5 MB.
    if ((Test-Path $Log) -and (Get-Item $Log).Length -gt 5MB) { Move-Item -Force $Log "$Log.old" }
    Add-Content $Log "$(Get-Date -Format s) Starting Family Calendar"
    # Same as `scripts\dev.cmd --lan`, without auto-reload.
    $Command = "`"$Uv`" run --frozen uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips 127.0.0.1 >> `"$Log`" 2>&1"
    # cmd /c "..." with the whole command in one more pair of quotes, so the quoted paths survive.
    $Proc = Start-Process -FilePath "cmd.exe" -ArgumentList "/c `"$Command`"" -WorkingDirectory $Repo -WindowStyle Hidden -PassThru

    $null = $Proc.Handle  # keeps the exit code readable after it stops
    $Started = Get-Date
    $Misses = 0
    while (-not $Proc.HasExited) {
        Start-Sleep -Seconds $CheckEvery
        if ($Proc.HasExited) { break }
        if (((Get-Date) - $Started).TotalSeconds -lt $StartupGrace) { continue }
        if (Test-Answers) {
            $Misses = 0
        } else {
            $Misses++
            if ($Misses -ge $MaxMisses) {
                Add-Content $WatchLog "$(Get-Date -Format s) Not answering for $($Misses * $CheckEvery) seconds; stopping it to start again"
                & taskkill.exe /PID $Proc.Id /T /F | Out-Null
                break
            }
        }
    }
    $Proc.WaitForExit()
    Add-Content $Log "$(Get-Date -Format s) Stopped (exit code $($Proc.ExitCode)); starting again in 10 seconds"
    Start-Sleep -Seconds 10
}
