# Registers Klangfeld Daemon as a per-user Windows logon task
$Action = New-ScheduledTaskAction -Execute "klangfeld-d.exe"
$Trigger = New-ScheduledTaskTrigger -AtLogOn
$Settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3
Register-ScheduledTask -TaskName "KlangfeldDaemon" -Action $Action -Trigger $Trigger -Settings $Settings -Force
Write-Host "Registered KlangfeldDaemon logon task."
