# Start Family Calendar by itself whenever you sign in to Windows, with no window to keep open.
# Run it through scripts\windows-autostart.cmd:
#   scripts\windows-autostart.cmd            turn it on, and start the calendar now
#   scripts\windows-autostart.cmd restart    restart it (after an update)
#   scripts\windows-autostart.cmd status     is it on, and is the calendar running?
#   scripts\windows-autostart.cmd remove     turn it off, and stop the calendar
# It makes a Task Scheduler task for you only (no administrator needed). The calendar listens
# on your home Wi-Fi like `scripts\dev.cmd --lan`, writes to data\logs\calendar.log, and
# starts again by itself if it ever stops.
param([string]$Action = "install")
$ErrorActionPreference = "Stop"

$TaskName = "Family Calendar"
$Repo = Split-Path -Parent $PSScriptRoot
$Runner = Join-Path $PSScriptRoot "windows-run.ps1"
$Port = 8000

function Stop-Calendar {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) { Stop-ScheduledTask -TaskName $TaskName }
    # Stopping the task can leave the calendar itself running; stop whatever listens on its port.
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

function Show-Status {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) { Write-Host "Start at sign-in: on ($($task.State))" } else { Write-Host "Start at sign-in: off" }
    $listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listening) { Write-Host "The calendar is running: http://localhost:$Port" }
    else { Write-Host "The calendar isn't running right now." }
}

switch ($Action.ToLower()) {
    "install" {
        $uv = (Get-Command uv -ErrorAction SilentlyContinue).Source
        if (-not $uv) { throw "Can't find uv. Install it first (docs\windows-setup.md, step 1), then open a new PowerShell." }
        Stop-Calendar  # a dev.cmd window or an older copy of the task would hold the port
        $taskArgs = "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$Runner`" -Uv `"$uv`""
        $taskAction = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $taskArgs -WorkingDirectory $Repo
        $trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
        $settings = New-ScheduledTaskSettingsSet -Hidden -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
            -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
        $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
        Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger -Settings $settings `
            -Principal $principal -Description "Runs Family Calendar on port $Port ($Repo)" -Force | Out-Null
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "Done. Family Calendar now starts by itself when you sign in to Windows."
        Write-Host "It's starting now: open http://localhost:$Port in a few seconds."
        Write-Host "Log: $Repo\data\logs\calendar.log"
    }
    "restart" {
        Stop-Calendar
        Start-ScheduledTask -TaskName $TaskName
        Write-Host "Restarted. Open http://localhost:$Port in a few seconds."
    }
    "status" { Show-Status }
    "remove" {
        Stop-Calendar
        if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
            Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        }
        Write-Host "Removed. The calendar no longer starts by itself; use scripts\dev.cmd --lan to run it."
    }
    default { throw "Use install, restart, status or remove." }
}
