param(
    [string]$Python = "python",
    [string]$TaskName = "DT11 Alpaca Paper"
)
$ErrorActionPreference = "Stop"
$project = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonPath = (Get-Command $Python -ErrorAction Stop).Source
$entry = Join-Path $project "paper_service.py"
$action = New-ScheduledTaskAction -Execute $pythonPath -Argument ('"' + $entry + '"') -WorkingDirectory $project
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
$watchdog = Join-Path $project "paper_watchdog.py"
$watchAction = New-ScheduledTaskAction -Execute $pythonPath -Argument ('"' + $watchdog + '"') -WorkingDirectory $project
$watchTrigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration (New-TimeSpan -Days 3650)
$watchSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName ($TaskName + " Watchdog") -Action $watchAction -Trigger $watchTrigger -Settings $watchSettings -Force | Out-Null
Write-Host "Installed $TaskName and independent watchdog. Paper orders remain disabled until PAPER_ORDERS_ENABLED=1 is set in the private environment."
