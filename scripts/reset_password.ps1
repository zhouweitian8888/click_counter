param(
  [string]$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
)

$ErrorActionPreference = "Stop"

$timestamp = Get-Date -Format "yyyyMMdd-HHmmss"
$configPath = Join-Path $ProjectRoot "config\config.json"
$backupRoot = Join-Path $ProjectRoot "data\reset_backups\$timestamp"

New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null
Copy-Item -LiteralPath $configPath -Destination (Join-Path $backupRoot "config.json") -Force

$json = Get-Content -Raw -Encoding UTF8 -LiteralPath $configPath
$config = $json | ConvertFrom-Json

$movedVaults = @()
foreach ($root in @($config.library_roots)) {
  if ([string]::IsNullOrWhiteSpace($root)) {
    continue
  }

  $vaultDir = Join-Path $root ".potplayer_counter"
  if (-not (Test-Path -LiteralPath $vaultDir)) {
    continue
  }

  $backupName = ".potplayer_counter.reset-backup-$timestamp"
  $backupPath = Join-Path $root $backupName
  $suffix = 1
  while (Test-Path -LiteralPath $backupPath) {
    $backupName = ".potplayer_counter.reset-backup-$timestamp-$suffix"
    $backupPath = Join-Path $root $backupName
    $suffix += 1
  }

  Move-Item -LiteralPath $vaultDir -Destination $backupPath -Force
  $movedVaults += $backupPath
}

$config.password_salt_b64 = ""
$config.password_hash_b64 = ""

$config |
  ConvertTo-Json -Depth 10 |
  Set-Content -Encoding UTF8 -LiteralPath $configPath

Write-Host "Password reset finished."
Write-Host "Config backup: $backupRoot"
if ($movedVaults.Count -gt 0) {
  Write-Host "Moved old vault directories:"
  foreach ($item in $movedVaults) {
    Write-Host "  $item"
  }
} else {
  Write-Host "No old vault directory was found."
}
Write-Host "Please set a new access password next time you start the player or dashboard."
