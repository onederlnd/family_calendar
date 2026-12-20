# Start Family Calendar by itself whenever you sign in to Windows, with no window to keep open.
# Run it through scripts\windows-autostart.cmd:
#   scripts\windows-autostart.cmd            turn it on, and start the calendar now
#   scripts\windows-autostart.cmd restart    restart it (after an update)
#   scripts\windows-autostart.cmd status     is it on, and is the calendar running?
#   scripts\windows-autostart.cmd remove     turn it off, and stop the calendar
# It makes a Task Scheduler task for you only, named after your Windows account, such as
# "Family Calendar (rdp)" (no administrator needed, and other accounts' tasks are left alone). The calendar listens
# on your home Wi-Fi like `scripts\dev.cmd --lan`, writes to data\logs\calendar.log, and
# starts again by itself if it ever stops.
param([string]$Action = "install")
$ErrorActionPreference = "Stop"

$TaskName = "Family Calendar ($env:USERNAME)"
$OldTaskName = "Family Calendar"  # the name older copies used, for every account alike
$Repo = Split-Path -Parent $PSScriptRoot
$Runner = Join-Path $PSScriptRoot "windows-run.ps1"
$Port = 8000

function Get-MyTask($Name) {
    $task = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($task -and ($task.Principal.UserId -split "\\")[-1] -eq $env:USERNAME) { return $task }
}

function Stop-Calendar {
    foreach ($name in $TaskName, $OldTaskName) {
        if (Get-MyTask $name) { Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue }
    }
    # Stopping the task can leave the calendar itself running; stop whatever listens on its port.
    # (Another account's calendar can't be stopped from here; Show-Busy explains that.)
    Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
}

function Remove-OldTask {
    # An older copy's task of this same account, under the old shared name: replaced by ours.
    if (Get-MyTask $OldTaskName) { Unregister-ScheduledTask -TaskName $OldTaskName -Confirm:$false }
}

function Start-Calendar {
    Start-ScheduledTask -TaskName $TaskName
    Start-Sleep -Seconds 2
    Show-Busy
}

function Show-Busy {
    # Something still on the port that isn't ours: another Windows account runs the calendar.
    $listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    $mine = (Get-Process -Id $PID).SessionId
    foreach ($conn in $listening) {
        $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
        if ($proc -and $proc.SessionId -ne $mine) {
            Write-Host ""
            Write-Host "Note: another Windows account is already running the calendar on port $Port."
            Write-Host "Sign that account out (Start > its picture > Sign out), then run:"
            Write-Host "  scripts\windows-autostart.cmd restart"
            return
        }
    }
}

function Show-Status {
    $task = Get-MyTask $TaskName
    if ($task) { Write-Host "Start at sign-in: on for $env:USERNAME ($($task.State))" }
    else { Write-Host "Start at sign-in: off for $env:USERNAME" }
    $listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    if ($listening) { Write-Host "The calendar is running: http://localhost:$Port"; Show-Busy }
    else { Write-Host "The calendar isn't running right now." }
}

$Action = $Action.ToLower()
if ($Action -eq "restart" -and -not (Get-MyTask $TaskName)) {
    Write-Host "Start at sign-in isn't set up for $env:USERNAME yet; setting it up now."
    $Action = "install"
}

switch ($Action) {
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
        Remove-OldTask
        Register-ScheduledTask -TaskName $TaskName -Action $taskAction -Trigger $trigger -Settings $settings `
            -Principal $principal -Description "Runs Family Calendar on port $Port ($Repo)" -Force | Out-Null
        Start-Calendar
        Write-Host "Done. Family Calendar now starts by itself when you sign in to Windows."
        Write-Host "It's starting now: open http://localhost:$Port in a few seconds."
        Write-Host "Log: $Repo\data\logs\calendar.log"
    }
    "restart" {
        Stop-Calendar
        Start-Calendar
        Write-Host "Restarted. Open http://localhost:$Port in a few seconds."
    }
    "status" { Show-Status }
    "remove" {
        Stop-Calendar
        if (Get-MyTask $TaskName) { Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false }
        Remove-OldTask
        Write-Host "Removed. The calendar no longer starts by itself; use scripts\dev.cmd --lan to run it."
    }
    default { throw "Use install, restart, status or remove." }
}
