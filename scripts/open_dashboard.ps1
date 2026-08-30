Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$configPath = Join-Path $PSScriptRoot "..\config\config.json"
$config = Get-Content $configPath -Raw -Encoding UTF8 | ConvertFrom-Json
$url = "http://127.0.0.1:{0}/" -f $config.server_port
Start-Process $url
