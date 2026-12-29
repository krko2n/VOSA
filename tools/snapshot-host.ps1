# Snapshot of host-side state that the stack must never change.
# Usage: powershell -NoProfile -File snapshot-host.ps1 -Out <file.json>
# Compare two snapshots with: compare-host.ps1 -Before a.json -After b.json
param([Parameter(Mandatory=$true)][string]$Out)
$ErrorActionPreference = 'SilentlyContinue'
$realProfile = [Environment]::GetFolderPath('UserProfile')   # the real host profile, even if USERPROFILE is redirected
$snap = [ordered]@{}
$snap.taken = (Get-Date).ToString('s')
$snap.hkcu_environment = @{}
$k = Get-Item 'HKCU:\Environment'
foreach ($n in $k.GetValueNames()) { $snap.hkcu_environment[$n] = [string]$k.GetValue($n, $null, 'DoNotExpandEnvironmentNames') }
$snap.user_path = [Environment]::GetEnvironmentVariable('Path', 'User')
$snap.run_keys = @{}
foreach ($rk in 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run','HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce') {
  $i = Get-Item $rk
  if ($i) { foreach ($n in $i.GetValueNames()) { $snap.run_keys["$rk\$n"] = [string]$i.GetValue($n) } }
}
$snap.hkcu_software = @(Get-ChildItem 'HKCU:\Software' | ForEach-Object { $_.PSChildName }) | Sort-Object
$snap.hkcu_software_classes_count = (Get-ChildItem 'HKCU:\Software\Classes').Count
$snap.hkcu_python_tree = @(Get-ChildItem 'HKCU:\Software\Python' -Recurse | ForEach-Object { $_.Name }) | Sort-Object
$snap.uninstall_entries =@(Get-ChildItem 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall' | ForEach-Object { $_.PSChildName }) | Sort-Object
$dirs = [ordered]@{
  profile = $realProfile
  roaming = Join-Path $realProfile 'AppData\Roaming'
  local = Join-Path $realProfile 'AppData\Local'
  locallow = Join-Path $realProfile 'AppData\LocalLow'
  dotconfig = Join-Path $realProfile '.config'
  dotcache = Join-Path $realProfile '.cache'
  dotlocal_share = Join-Path $realProfile '.local\share'
  dotlocal_bin = Join-Path $realProfile '.local\bin'
  startup = Join-Path $realProfile 'AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup'
  startmenu = Join-Path $realProfile 'AppData\Roaming\Microsoft\Windows\Start Menu\Programs'
}
$snap.folders = [ordered]@{}
foreach ($d in $dirs.Keys) {
  $snap.folders[$d] = @(Get-ChildItem -Force -LiteralPath $dirs[$d] | ForEach-Object { $_.Name }) | Sort-Object
}
$snap.scheduled_tasks = @(Get-ScheduledTask | ForEach-Object { $_.TaskPath + $_.TaskName }) | Sort-Object
$snap.services = @(Get-Service | ForEach-Object { $_.Name }) | Sort-Object
$snap | ConvertTo-Json -Depth 5 | Set-Content -Encoding utf8 -LiteralPath $Out
Write-Output "snapshot written: $Out"
