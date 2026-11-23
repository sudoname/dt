param(
    [string]$Python = "python",
    [string]$TaskName = "DT11 Option Capture"
)
$ErrorActionPreference = "Stop"
$project = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonPath = (Get-Command $Python -ErrorAction Stop).Source
$entry = Join-Path $project "option_capture.py"
$action = New-ScheduledTaskAction -Execute $pythonPath -Argument ('"' + $entry + '"') -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
$watchdog = Join-Path $project "paper_watchdog.py"
$args = '"' + $watchdog + '" --prefix capture --paper-db "' + (Join-Path $project "data/forward_evidence.sqlite") + '" --db "' + (Join-Path $project "data/option_evidence.sqlite") + '" --state "' + (Join-Path $project "data/capture_watchdog_state.json") + '"'
$watchAction = New-ScheduledTaskAction -Execute $pythonPath -Argument $args -WorkingDirectory $project
$watchTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$watchSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName ($TaskName + " Watchdog") -Action $watchAction -Trigger $watchTrigger -Settings $watchSettings -Force | Out-Null
Write-Host "Installed GET-only quote capture and its independent watchdog."
