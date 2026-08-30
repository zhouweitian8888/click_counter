Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$taskName = "PotPlayerVideoCounter"
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction Stop
Write-Output "已移除开机登录自启动任务: $taskName"
