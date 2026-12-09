# check.ps1 <commit> [-Hours HH:MM-HH:MM[,...]|any]: after install.ps1, check the installed lock on a Windows
# machine: that it is this folder's copy (rig.py install --check), then that it runs a 4 s job
# (rig.py run --no-wait), whose log's verdict it prints.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File $HOME\rig-lock-<commit>\check.ps1 <commit> -Hours 22:00-06:00
#
# -Hours: when this machine may run tests (a range may wrap past midnight; on an experiment machine, its
# experiment.json "hours"). Outside them it runs nothing, not even Python, and says PENDING (exit 75); so it does
# while the rig is busy. A pending check is run again later: keep this folder until it has run.
#
#   RIG_ROOT    the lock's folder (default C:\campy_data\live)
#   RIG_PYTHON  the 64-bit python.exe to run rig.py with (this process's, else the user's environment variable)
#   RIG_CHECK_NOW  HH:MM to take as the time now (for the tests)
# Exit: rig.py run's (the job's: 0), 75 pending, 3 the installed copy isn't this folder's, 2 wrong arguments or no
# RIG_PYTHON.
param([string]$Commit = '', [string]$Hours = 'any')
$usage = 'usage: check.ps1 <commit> [-Hours HH:MM-HH:MM[,...]|any]   run from $HOME\rig-lock-<commit>'
if (-not $Commit -or $args.Count) { [Console]::Error.WriteLine($usage); exit 2 }
if ($Commit -cnotmatch '^[0-9a-f]{7,40}$') { [Console]::Error.WriteLine("check.ps1: '$Commit' is not a commit (7 to 40 hex digits)"); exit 2 }
$range = '([01]?[0-9]|2[0-3]):[0-5][0-9]-([01]?[0-9]|2[0-3]):[0-5][0-9]'
if ($Hours -ne 'any' -and $Hours -notmatch "^$range(,$range)*$") {
	[Console]::Error.WriteLine("check.ps1: -Hours '$Hours' is not HH:MM-HH:MM[,...] or any"); exit 2
}
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ((Split-Path -Leaf $here) -ne "rig-lock-$Commit") {
	[Console]::Error.WriteLine("check.ps1: this folder is $(Split-Path -Leaf $here), not rig-lock-$Commit"); exit 2
}

function Minutes([string]$hhmm) { $h, $m = $hhmm.Split(':'); [int]$h * 60 + [int]$m }
function InHours([string]$now) {
	if ($Hours -eq 'any') { return $true }
	$t = Minutes $now
	foreach ($part in $Hours.Split(',')) {
		$a, $b = $part.Split('-') | ForEach-Object { Minutes $_ }
		if ($(if ($a -le $b) { $t -ge $a -and $t -lt $b } else { $t -ge $a -or $t -lt $b })) { return $true }
	}
	return $false
}
$now = if ($env:RIG_CHECK_NOW) { $env:RIG_CHECK_NOW } else { Get-Date -Format 'HH:mm' }
if (-not (InHours $now)) { "PENDING: $now is outside this machine's test hours ($Hours); run check.ps1 again inside them"; exit 75 }
$root = if ($env:RIG_ROOT) { $env:RIG_ROOT } else { 'C:\campy_data\live' }
if (Test-Path (Join-Path $root 'gpu.lock')) { 'PENDING: gpu.lock exists, the rig is held; run check.ps1 again when it is free'; exit 75 }
$py = $env:RIG_PYTHON; if (-not $py) { $py = [Environment]::GetEnvironmentVariable('RIG_PYTHON', 'User') }
if (-not $py) { [Console]::Error.WriteLine('check.ps1: no RIG_PYTHON (the 64-bit python.exe to run rig.py with)'); exit 2 }
& $py (Join-Path $here 'rig.py') install --check 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { "FAILED: the installed lock in $root isn't this folder's (rig.py install --check)"; exit 3 }
$logs = Join-Path $here 'check-logs'
# '--' quoted, as in rig_guard.ps1: typed bare on the line, PowerShell could take it for itself
$owner = if ($env:RIG_OWNER) { $env:RIG_OWNER } else { 'rig-lock install check' }
& $py (Join-Path $root 'rig.py') run --no-wait --log-dir $logs $owner check '--' powershell -NoProfile -Command 'Start-Sleep 4' 2>&1 | Select-Object -Last 3
$rc = $LASTEXITCODE
if ($rc -eq 75) { 'PENDING: the rig was busy; run check.ps1 again when it is free'; exit 75 }
"check exit $rc"
Get-Content (Join-Path $logs 'check.rig.log') -ErrorAction SilentlyContinue | Select-Object -Last 2
exit $rc
