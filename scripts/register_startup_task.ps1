Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$pythonwCommand = Get-Command pythonw.exe -ErrorAction SilentlyContinue
$pythonw = if ($pythonwCommand) { $pythonwCommand.Source } else { "pythonw.exe" }

$launchScript = Join-Path $projectRoot "launch.pyw"
$taskName = "PotPlayerVideoCounter"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument ('"{0}"' -f $launchScript) -WorkingDirectory $projectRoot
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Description "PotPlayer 视频观看统计静默后台进程" -Force | Out-Null
Write-Output "已注册开机登录自启动任务: $taskName"
