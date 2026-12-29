# Compares two host snapshots made by snapshot-host.ps1 and prints every difference.
param([Parameter(Mandatory=$true)][string]$Before, [Parameter(Mandatory=$true)][string]$After)
$a = Get-Content -Raw -LiteralPath $Before | ConvertFrom-Json
$b = Get-Content -Raw -LiteralPath $After | ConvertFrom-Json
$diffs = New-Object System.Collections.Generic.List[string]
function Compare-List($name, $x, $y) {
  $x = @($x); $y = @($y)
  foreach ($i in $y) { if ($x -notcontains $i) { $diffs.Add("ADDED   [$name] $i") } }
  foreach ($i in $x) { if ($y -notcontains $i) { $diffs.Add("REMOVED [$name] $i") } }
}
function Compare-Map($name, $x, $y) {
  $xn = @(); if ($x) { $xn = @($x.PSObject.Properties.Name) }
  $yn = @(); if ($y) { $yn = @($y.PSObject.Properties.Name) }
  foreach ($n in $yn) { if ($xn -notcontains $n) { $diffs.Add("ADDED   [$name] $n = $($y.$n)") } elseif ([string]$x.$n -ne [string]$y.$n) { $diffs.Add("CHANGED [$name] $n : '$($x.$n)' -> '$($y.$n)'") } }
  foreach ($n in $xn) { if ($yn -notcontains $n) { $diffs.Add("REMOVED [$name] $n") } }
}
Compare-Map 'HKCU\Environment' $a.hkcu_environment $b.hkcu_environment
if ($a.user_path -ne $b.user_path) { $diffs.Add("CHANGED [user PATH] '$($a.user_path)' -> '$($b.user_path)'") }
Compare-Map 'Run keys' $a.run_keys $b.run_keys
Compare-List 'HKCU\Software' $a.hkcu_software $b.hkcu_software
Compare-List 'Uninstall entries' $a.uninstall_entries $b.uninstall_entries
if ($a.PSObject.Properties.Name -contains 'hkcu_python_tree' -and $b.PSObject.Properties.Name -contains 'hkcu_python_tree') { Compare-List 'HKCU\Software\Python' $a.hkcu_python_tree $b.hkcu_python_tree }
foreach ($f in $a.folders.PSObject.Properties.Name) { Compare-List "folder:$f" $a.folders.$f $b.folders.$f }
Compare-List 'scheduled tasks' $a.scheduled_tasks $b.scheduled_tasks
Compare-List 'services' $a.services $b.services
if ($diffs.Count -eq 0) { Write-Output "NO DIFFERENCES ($Before -> $After)" } else { $diffs | ForEach-Object { Write-Output $_ } }
