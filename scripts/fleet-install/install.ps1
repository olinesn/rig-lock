# install.ps1 <commit> <owner>: install the rig lock from this folder on a Windows machine.
#
# This folder is $HOME\rig-lock-<commit>: the lock's seven files copied from that commit of olinesn/rig-lock, and
# this script (README.md here). It refuses, changing nothing (exit 75), while the rig is held (a gpu.lock), checked
# without starting Python, since on a held rig any python.exe counts as a foreign GPU user; then runs
# rig.py install --commit <commit>, which takes the rig without waiting and refuses the same way.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File $HOME\rig-lock-<commit>\install.ps1 <commit> <owner>
#
#   RIG_ROOT    the lock's folder (default C:\campy_data\live)
#   RIG_PYTHON  the 64-bit python.exe to run rig.py with (this process's, else the user's environment variable)
# Exit: rig.py install's (0 installed or already this one), 75 the rig busy, 2 wrong arguments or no RIG_PYTHON.
param([string]$Commit = '', [string]$Owner = '')
$usage = 'usage: install.ps1 <commit> <owner>   run from $HOME\rig-lock-<commit>, a copy of that commit''s lock files'
if (-not $Commit -or -not $Owner -or $args.Count) { [Console]::Error.WriteLine($usage); exit 2 }
if ($Commit -cnotmatch '^[0-9a-f]{7,40}$') { [Console]::Error.WriteLine("install.ps1: '$Commit' is not a commit (7 to 40 hex digits)"); exit 2 }
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
if ((Split-Path -Leaf $here) -ne "rig-lock-$Commit") {
	[Console]::Error.WriteLine("install.ps1: this folder is $(Split-Path -Leaf $here), not rig-lock-${Commit}: are these that commit's files?"); exit 2
}
$root = if ($env:RIG_ROOT) { $env:RIG_ROOT } else { 'C:\campy_data\live' }
if (Test-Path (Join-Path $root 'gpu.lock')) { 'gpu.lock exists: rig held, not installing'; exit 75 }
$py = $env:RIG_PYTHON; if (-not $py) { $py = [Environment]::GetEnvironmentVariable('RIG_PYTHON', 'User') }
if (-not $py) { [Console]::Error.WriteLine('install.ps1: no RIG_PYTHON (the 64-bit python.exe to run rig.py with)'); exit 2 }
& $py (Join-Path $here 'rig.py') install --commit $Commit --owner $Owner 2>&1
$rc = $LASTEXITCODE; "install exit $rc"
& $py (Join-Path $root 'rig.py') status 2>&1 | Select-Object -Skip 1 -First 1
Get-Content (Join-Path $root 'RIG_INSTALLED') -ErrorAction SilentlyContinue | Select-String '^(backup|previous):'
exit $rc
