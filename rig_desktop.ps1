# rig_desktop.ps1: from an SSH session, run a script at a Windows machine's desktop, as the user logged on there, under
# the rig lock. Programs that need the desktop (Avisoft RECORDER, a campy panel, campy-live-view) can't run from SSH,
# which has none: this starts the script through a Task Scheduler task in the desktop user's own session.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File C:\campy_data\live\rig_desktop.ps1 -Script <job.ps1> -Tag <tag> -Owner <you> [-ClosePanel]
#
# First it checks, and when any check fails it starts nothing (no task, no Python, nothing closed), says why, and
# exits with the first failure's code:
#   10  it is outside the hours a run may start (-Hours), or its -TimeLimit would carry it past their end
#   11  the rig is held (gpu.lock), or a run waits in rig.py's line (rig-queue)
#   12  tests are paused (PAUSE in the lock's folder; this script never lifts one)
#   13  someone has used the machine in the last -IdleMinutes minutes (quser), or that can't be told
#   14  a rig program runs (-Programs): RECORDER, SpinView, SpikeGLX, Open Ephys, Bonsai, ffmpeg, robocopy, typeperf,
#       or Python (any python.exe but, with -ClosePanel, the panel)
#   15  the script is missing or doesn't parse
#   16  nobody is logged on at the desktop, or several users are and -User doesn't say which
#   17  a desktop run is still running
# (19 comes only from inside the task: the panel said no to closing.)
# Otherwise (exit 0) it registers the task "rig desktop run" for the desktop's user, starts it, and prints the run's
# id, new at every start. In -LogDir (the script's folder by default) the run leaves:
#   <tag>.<run>.json  what was asked        <tag>.<run>.log  what this script did, with times
#   <tag>.<run>.out   the run's output       <tag>.<run>.err  its errors        <tag>.rig.log  rig.py's log
#   <tag>.<run>.done  written last, whatever happened: run=<run>, exit=<code>, why=, verdict=<the rig log's last
#                     line, if this run wrote one>, panel=, started=, ended=
#   (off Windows, with -Here, a panel started again writes to <tag>.<run>.panel-<pid>.out and .err)
# The done file is named by the run's id, so a waiter can't take an older run's for this one's. Inside the task:
#   - the PAUSE, lock and rig program checks again (12, 11, 14); then, with -ClosePanel, each python.exe whose
#     command line matches -Panel is closed as its page's Close does (campy's panel.json names it and its page): asked
#     first, a panel that is recording, aiming cameras or has copies to finish says no, and the run ends there (19),
#     with nothing closed or run; one that doesn't answer is ended outright;
#   - the script runs under rig.py run --no-wait (RIG_OWNER, RIG_TAG, RIG_NOWAIT=1): if anyone took the rig in the
#     meantime, or on an experiment machine rig.py's own rules say no, it exits 75 at once instead of waiting;
#   - the machine is kept from sleeping while it runs; after -TimeLimit minutes rig.py and its job are ended (exit
#     124), so that what follows still happens;
#   - finally, always: the panel it closed is started again with its own command line, then the done file.
# The task's window is hidden, so that it can't be closed by hand mid-run (which would leave the panel closed and no
# done file); rig.py's banner shows the run on an experiment machine, and its Stop ends it as the time limit does.
# The task stays registered, with no trigger, until the next start replaces it.
#
#   -Script       the .ps1 to run (its first line may be rig_guard.ps1's: inside the run it finds its job and goes on)
#   -Tag          the run's name (letters, digits, . _ -): the rig log is <tag>.rig.log
#   -Owner        who runs it (letters, digits, . _ - @): RIG_OWNER, the session's name
#   -Hours        when a run may start: HH:MM-HH:MM[,...] (a range may wrap past midnight) or any. Default: on an
#                 experiment machine, its experiment.json "hours", each range ending 30 minutes early, so that no
#                 run starts just before people come in (18:00-09:00 gives 18:00-08:30); elsewhere any
#   -IdleMinutes  every session idle at least this long (0: not checked); default experiment.json's, else 15
#   -TimeLimit    minutes the run may take (default 120)
#   -ClosePanel   close the campy panel for the run, and open it again after
#   -Panel        the panel's command line, a regular expression (default: campy.session panel, campy-session panel)
#   -Programs     the rig programs, comma-separated file-name patterns without .exe (default: the list above)
#   -Python       the python.exe that runs rig.py; default RIG_PYTHON (this process's, then the user's)
#   -LogDir       where the run's files go; default the script's folder
#   -User         the desktop user to run as, when several are logged on
#   -Root         the lock's folder; default RIG_ROOT, else C:\campy_data\live
#   -Check        only check, and say whether it would start now (exit 0) or not; starts nothing
#   -Here         run in this window instead of a task, as when started at the desktop (Remote Desktop); it ends
#                 with the run's exit code
#   -InTask       (the task's own call) the run's .json
# Exit codes besides those above: 0 started; 2 wrong arguments, or no python.exe to run rig.py with; 18 the task
# couldn't be registered, or didn't start; 1 PowerShell refused the arguments (an unknown one, a missing value).
# With -Here or -InTask: the run's exit code (rig.py run's: the script's, 75 refused by rig.py, 124 time limit), or
# 11, 12, 14, 17 when the checks inside said no, 19 when the panel did.
#
#   For the tests: RIG_QUSER a file holding quser's output (as for rig.py), RIG_PROCESSES a file of
#   <pid><TAB><name><TAB><command line> lines in place of the processes running, RIG_DESKTOP_NOW the time now as
#   yyyy-MM-dd HH:mm, RIG_PANEL_JSON campy's panel.json.

[CmdletBinding(PositionalBinding = $false)]
param(
	[string]$Script = '',
	[string]$Tag = '',
	[string]$Owner = '',
	[string]$Hours = '',
	[int]$IdleMinutes = -1,
	[double]$TimeLimit = 120,
	[switch]$ClosePanel,
	[string]$Panel = '',
	[string]$Programs = '',
	[string]$Python = '',
	[string]$LogDir = '',
	[string]$User = '',
	[string]$Root = '',
	[switch]$Check,
	[switch]$Here,
	[string]$InTask = ''
)
$ErrorActionPreference = 'Stop'
$OnWindows = [Environment]::OSVersion.Platform -eq 'Win32NT'
$TaskName = 'rig desktop run'
$MutexName = 'Global\rig_desktop'
$DefaultPanel = 'campy[.-]session(\.exe)?["'']?\s+panel\b'
$DefaultPrograms = 'rec_usg*', 'SpinView*', 'SpikeGLX*', 'open-ephys*', 'Bonsai*', 'ffmpeg*', 'robocopy', 'typeperf', 'python*'
$Invariant = [Globalization.CultureInfo]::InvariantCulture
$Utf8 = New-Object Text.UTF8Encoding $false
$script:RunLog = $null

function Clock([datetime]$t) { $t.ToString('h:mm:ss tt', $Invariant) }
function Now {
	if ($env:RIG_DESKTOP_NOW) { return [datetime]::ParseExact($env:RIG_DESKTOP_NOW, 'yyyy-MM-dd HH:mm', $Invariant) }
	Get-Date
}
function Say([string]$text) {
	$line = "$(Clock (Get-Date))  $text"
	Write-Host $line
	if ($script:RunLog) { try { [IO.File]::AppendAllText($script:RunLog, $line + [Environment]::NewLine, $Utf8) } catch { } }
}
function Refuse([int]$code, [string]$text) { [Console]::Error.WriteLine("rig_desktop.ps1: $text"); exit $code }
function Bare([string]$name) { $name -replace '(?i)\.exe$', '' }

# --- the hours (as rig.py reads experiment.json's "hours") ---
$HhMm = '([01]?[0-9]|2[0-3]):[0-5][0-9]'
function IsAny([string]$spec) { (-not $spec.Trim()) -or $spec.Trim() -in 'any', 'always' }
function Minutes([string]$hhmm) { $h, $m = $hhmm.Trim().Split(':'); [int]$h * 60 + [int]$m }
function InHours([string]$spec, [datetime]$now) {
	if (IsAny $spec) { return $true }
	$t = $now.Hour * 60 + $now.Minute
	foreach ($part in $spec.Split(',')) {
		$a, $b = $part.Split('-') | ForEach-Object { Minutes $_ }
		if ($(if ($a -le $b) { $t -ge $a -and $t -lt $b } else { $t -ge $a -or $t -lt $b })) { return $true }
	}
	$false
}
function Earlier([string]$spec, [int]$by) {
	# each range of spec ending $by minutes early; one $by minutes long or shorter allows nothing
	if (IsAny $spec) { return 'any' }
	$out = foreach ($part in $spec.Split(',')) {
		$a, $b = $part.Split('-') | ForEach-Object { Minutes $_ }
		$len = ($b - $a + 1440) % 1440
		$e = if ($len -le $by) { $a } else { ($b - $by + 1440) % 1440 }
		'{0:00}:{1:00}-{2:00}:{3:00}' -f [math]::Floor($a / 60), ($a % 60), [math]::Floor($e / 60), ($e % 60)
	}
	$out -join ','
}
function LeftInHours([string]$spec, [datetime]$now) {
	# minutes from now to the end of the hours now is in (ranges that follow on from each other count as one);
	# $null when they never end
	if (IsAny $spec) { return $null }
	$t = $now.Hour * 60 + $now.Minute
	$left = 0
	foreach ($i in 0..($spec.Split(',').Count)) {
		$step = 0
		foreach ($part in $spec.Split(',')) {
			$a, $b = $part.Split('-') | ForEach-Object { Minutes $_ }
			$in = if ($a -le $b) { $t -ge $a -and $t -lt $b } else { $t -ge $a -or $t -lt $b }
			if ($in) { $step = [math]::Max($step, ($b - $t + 1440) % 1440) }
		}
		if ($step -le 0) { break }
		$left += $step
		$t = ($t + $step) % 1440
		if ($left -ge 1440) { return $null }  # round the clock
	}
	$left
}

# --- the lock's folder, read without Python ---
function ReadText([string]$path) {
	foreach ($i in 1..20) {
		try { return [IO.File]::ReadAllText($path).Trim() }
		catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] { return $null }
		catch { Start-Sleep -Milliseconds 100 }  # being replaced this moment
	}
	''
}
function Alive([int]$id, [long]$start) {
	$p = Get-Process -Id $id -ErrorAction SilentlyContinue
	if (-not $p) { return $false }
	if ($start -in 0, -1) { return $true }
	try { return $p.StartTime.ToFileTimeUtc() -eq $start } catch { return $true }  # its times can't be read
}
function LockHolder {
	# who holds the rig, '' if nobody: gpu.lock as rig.py's FileLock.state and rig_hold.ps1 read it. A lock whose
	# rig.py and job have both ended is free (the next rig.py removes it); one written by hand holds the rig.
	$path = Join-Path $Root 'gpu.lock'
	$text = ReadText $path
	if ($null -eq $text) { return '' }
	if ($text -notmatch '\brigpid=(\d+) rigstart=(-?\d+)') {
		$age = 0
		try { $age = ((Get-Date) - (Get-Item -LiteralPath $path).LastWriteTime).TotalSeconds } catch { }
		if ($text -eq '' -and $age -gt 60) { return '' }
		return "gpu.lock: $(if ($text) { $text } else { '(being written)' })"
	}
	$ids = @(, @([int]$Matches[1], [long]$Matches[2]))
	if ($text -match '\bpid=(\d+) pidstart=(-?\d+)') { $ids += , @([int]$Matches[1], [long]$Matches[2]) }
	foreach ($p in $ids) { if (Alive $p[0] $p[1]) { return "gpu.lock: $text" } }
	''
}
function Waiting {
	# the runs waiting in rig.py's line (rig-queue), whose rig.py or rig_hold.ps1 still runs
	$found = @()
	foreach ($f in @(Get-ChildItem -LiteralPath (Join-Path $Root 'rig-queue') -File -ErrorAction SilentlyContinue)) {
		if ($f.Name -like '*.tmp') { continue }
		$text = ReadText $f.FullName
		if ($text -match '\brigpid=(\d+); rigstart=(-?\d+)' -and (Alive ([int]$Matches[1]) ([long]$Matches[2]))) { $found += $text }
	}
	, $found
}
function Paused([datetime]$now) {
	# PAUSE's text while tests are paused, else $null; as rig.py: until=<yyyy-MM-dd HH:mm> ends it then, anything
	# else ('resume') holds until someone removes it. One whose time has passed is left for rig.py to remove.
	$text = ReadText (Join-Path $Root 'PAUSE')
	if ($null -eq $text) { return $null }
	$until = 'resume'
	foreach ($kv in $text.Split(';')) {
		$k, $v = $kv -split '=', 2
		if ($null -ne $v -and $k.Trim() -eq 'until') { $until = $v.Trim() }
	}
	try { $ends = [datetime]::ParseExact($until, 'yyyy-MM-dd HH:mm', $Invariant) }
	catch { if ($text) { return $text } else { return 'PAUSE' } }
	if ($now -lt $ends) { return $text }
	$null
}
function ExperimentConfig {
	# experiment.json's hours and idle_minutes, or $null on a machine with none; one that can't be read gives rig.py's
	# defaults, as in rig.py
	$path = Join-Path $Root 'experiment.json'
	if (-not (Test-Path -LiteralPath $path)) { return $null }
	$cfg = @{ hours = '22:00-06:00'; idle_minutes = 15 }
	try {
		$j = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
		if ($null -ne $j.hours) { $cfg.hours = [string]$j.hours }
		if ($null -ne $j.idle_minutes) { $cfg.idle_minutes = [int]$j.idle_minutes }
	} catch { }
	$cfg
}

# --- the machine: sessions and processes ---
function IdleOf([string]$text) {
	# quser's IDLE TIME in minutes: '.' or 'none' (under a minute) 0, '7', '1:05', '2+03:04'; $null unknown
	$text = $text.Trim()
	if ($text -in '.', 'none') { return 0 }
	if ($text -match '^(?:(\d+)\+)?(?:(\d+):)?(\d+)$') { return [int]$Matches[1] * 1440 + [int]$Matches[2] * 60 + [int]$Matches[3] }
	$null
}
function Sessions {
	# every Windows session (quser), as rig.py reads them: an empty list if nobody is logged on, $null if that
	# can't be told
	if ($env:RIG_QUSER) {
		if (-not (Test-Path -LiteralPath $env:RIG_QUSER)) { return $null }
		$text = Get-Content -LiteralPath $env:RIG_QUSER -Raw
	} elseif ($OnWindows) {
		$text = (cmd /c 'quser 2>&1') -join "`n"
		if ($LASTEXITCODE -ne 0) { if ($text -match 'No User exists') { return , @() } else { return $null } }
	} else { return , @() }
	$list = @()
	foreach ($line in @(([string]$text) -split "`r?`n" | Select-Object -Skip 1)) {
		if ($line -match '^[ >](\S+)\s+(?:(\S+)\s+)?(\d+)\s+(\S+)\s+(\S+)\s+(\S.*?)\s*$') {
			$list += [pscustomobject]@{ User = $Matches[1]; Session = [string]$Matches[2]; Id = [int]$Matches[3]
				State = $Matches[4]; Idle = (IdleOf $Matches[5]) }
		}
	}
	, $list
}
function SessionText($s) {
	"session $($s.Id) ($($s.User)$(if ($s.Session) { ' ' + $s.Session }), $($s.State), idle $(if ($null -eq $s.Idle) { '?' } else { $s.Idle }) min)"
}
function Processes {
	# every process: Id, Name (with .exe on Windows), Path, CommandLine
	if ($env:RIG_PROCESSES) {
		return , @(Get-Content -LiteralPath $env:RIG_PROCESSES | Where-Object { $_ } | ForEach-Object {
			$id, $name, $cl = $_ -split "`t", 3
			[pscustomobject]@{ Id = [int]$id; Name = $name; Path = ''; CommandLine = [string]$cl } })
	}
	if ($OnWindows) {
		return , @(Get-CimInstance Win32_Process | ForEach-Object {
			[pscustomobject]@{ Id = [int]$_.ProcessId; Name = [string]$_.Name; Path = [string]$_.ExecutablePath; CommandLine = [string]$_.CommandLine } })
	}
	, @(Get-Process | ForEach-Object {
		$cl = ''; try { $cl = [string]$_.CommandLine } catch { }
		[pscustomobject]@{ Id = $_.Id; Name = $_.ProcessName; Path = ''; CommandLine = $cl } })
}
function IsPanel($p) { (Bare $p.Name) -like 'python*' -and $p.CommandLine -and $p.CommandLine -match $PanelRe }
function RigPrograms($procs) {
	, @($procs | Where-Object {
		$n = Bare $_.Name
		$listed = @($ProgramList | Where-Object { $n -like $_ }).Count -gt 0
		$listed -and -not ($ClosePanel -and (IsPanel $_)) })
}
function DesktopUser($sessions) {
	$names = @($sessions | ForEach-Object { $_.User } | Sort-Object -Unique)
	if ($User) { return @($names | Where-Object { $_ -eq $User })[0] }
	if ($names.Count -eq 1) { return $names[0] }
	$console = @($sessions | Where-Object { $_.Session -eq 'console' })
	if ($console.Count -eq 1) { return $console[0].User }
	$null
}
function RunningElsewhere {
	# a desktop run in progress: one holding the mutex every run holds (taken and let go at once here; one whose
	# holder has ended is free), or the task running
	try {
		$m = New-Object Threading.Mutex($false, $MutexName)
		try {
			$free = $true
			try { $free = $m.WaitOne(0) } catch [Threading.AbandonedMutexException] { $free = $true }
			if (-not $free) { return 'a desktop run holds its mutex' }
			$m.ReleaseMutex()
		} finally { $m.Dispose() }
	} catch [UnauthorizedAccessException] { return "a desktop run holds its mutex (another user's)" }
	if ($OnWindows -and (Get-Command Get-ScheduledTask -ErrorAction SilentlyContinue)) {
		$t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
		if ($t -and "$($t.State)" -eq 'Running') { return "the task '$TaskName' is running" }
	}
	''
}

# --- inside the run (the task, or -Here) ---
function Native {
	if (-not $OnWindows) { return $false }
	try {
		if (-not ('RigDesktop.Native' -as [type])) {
			Add-Type -Namespace RigDesktop -Name Native -MemberDefinition @'
[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);
[DllImport("kernel32.dll")] public static extern System.IntPtr GetStdHandle(int n);
[DllImport("kernel32.dll")] public static extern bool GetConsoleMode(System.IntPtr h, out uint m);
[DllImport("kernel32.dll")] public static extern bool SetConsoleMode(System.IntPtr h, uint m);
'@
		}
		return $true
	} catch { return $false }
}
function KeepAwake([bool]$on) {
	# ES_CONTINUOUS, and ES_SYSTEM_REQUIRED while on: no sleep while the run runs (a run asleep at its time limit
	# never got to its finally on 2026-12-13)
	if (-not (Native)) { return }
	try { [void][RigDesktop.Native]::SetThreadExecutionState($(if ($on) { [uint32]2147483649 } else { [uint32]2147483648 })) } catch { }
}
function NoQuickEdit {
	# a click in a console with QuickEdit on freezes what writes to it until Esc
	if (-not (Native)) { return }
	try {
		$h = [RigDesktop.Native]::GetStdHandle(-10); $m = [uint32]0
		if ([RigDesktop.Native]::GetConsoleMode($h, [ref]$m)) { [void][RigDesktop.Native]::SetConsoleMode($h, ($m -band (-bnot 0x40)) -bor 0x80) }
	} catch { }
}
function Title([string]$text) { try { $Host.UI.RawUI.WindowTitle = "rig desktop run: $text" } catch { } }
function Quote([string]$a) {
	# one argument as Windows (and .NET's ProcessStartInfo.Arguments) splits a command line
	if ($a -ne '' -and $a -notmatch '[\s"]') { return $a }
	'"' + (($a -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"'
}
function SplitCommandLine([string]$cl) {
	$cl = $cl.Trim()
	if ($cl.StartsWith('"')) {
		$i = $cl.IndexOf('"', 1)
		if ($i -lt 0) { return $cl.Trim('"'), '' }
		return $cl.Substring(1, $i - 1), $cl.Substring($i + 1).Trim()
	}
	$i = $cl.IndexOf(' ')
	if ($i -lt 0) { return $cl, '' }
	$cl.Substring(0, $i), $cl.Substring($i + 1).Trim()
}
function StartAgain($p, [string]$outBase) {
	# the panel, started again as it was: its program with the rest of its command line
	$exe, $rest = SplitCommandLine $p.CommandLine
	if ($p.Path) { $exe = $p.Path }
	$a = @{ FilePath = $exe; PassThru = $true; WorkingDirectory = [Environment]::GetFolderPath('UserProfile') }
	if ($rest) { $a.ArgumentList = $rest }
	if ($OnWindows) {
		$a.WindowStyle = 'Minimized'  # its own console window, as it had
	} else {
		# Off Windows a process started here would keep this one's output open, and whoever reads it (ssh, a test)
		# would wait until the panel ends. Its output goes to files beside the run's instead, opened by sh, which then
		# becomes the panel (exec, same process): PowerShell's own redirection would pipe it through this process,
		# and the panel's next line after this one ends would find the pipe broken.
		$sh = 'o=$1 e=$2; shift 2; exec "$@" </dev/null >>"$o" 2>>"$e"'
		$a.FilePath = '/bin/sh'
		$a.ArgumentList = ((@('-c', $sh, 'sh', "$outBase.out", "$outBase.err", $exe) | ForEach-Object { Quote $_ }) -join ' ') +
			$(if ($rest) { " $rest" } else { '' })
	}
	(Start-Process @a).Id
}
function PanelInfo {
	# the open panel's own record, campy's ~\.campy\status\panel.json (pid, and its page's address with the key); $null
	# without one
	$path = if ($env:RIG_PANEL_JSON) { $env:RIG_PANEL_JSON } else {
		Join-Path ([Environment]::GetFolderPath('UserProfile')) (Join-Path '.campy' (Join-Path 'status' 'panel.json')) }
	$text = ReadText $path
	if (-not $text) { return $null }
	try { $j = $text | ConvertFrom-Json } catch { return $null }
	if (-not $j.pid -or -not $j.url) { return $null }
	$j
}
function Ask([string]$method, [string]$url) {
	# one request to the panel's page: @(HTTP status, its JSON answer); status 0 when it didn't answer
	$resp = $null
	try {
		$q = [Net.HttpWebRequest]::Create($url)
		$q.Method = $method; $q.Timeout = 10000; $q.ReadWriteTimeout = 10000; $q.Proxy = $null  # 127.0.0.1: never a proxy
		if ($method -eq 'POST') {
			$b = [Text.Encoding]::UTF8.GetBytes('{}')
			$q.ContentType = 'application/json'; $q.ContentLength = $b.Length
			$s = $q.GetRequestStream(); $s.Write($b, 0, $b.Length); $s.Close()
		}
		$resp = $q.GetResponse()
	} catch {
		$e = $_.Exception
		while ($e -and -not ($e -is [Net.WebException])) { $e = $e.InnerException }
		if ($e) { $resp = $e.Response }  # an answer, such as 409
		if (-not $resp) { return @(0, $null) }
	}
	try {
		$code = [int]$resp.StatusCode
		$reader = New-Object IO.StreamReader($resp.GetResponseStream())
		$text = $reader.ReadToEnd(); $reader.Close(); $resp.Close()
		$answer = $null
		try { $answer = $text | ConvertFrom-Json } catch { }
		return @($code, $answer)
	} catch { return @(0, $null) }
}
function Ended([int]$id, [int]$seconds) {
	$until = (Get-Date).AddSeconds($seconds)
	while ((Get-Date) -lt $until) {
		if (-not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { return $true }
		Start-Sleep -Milliseconds 250
	}
	-not (Get-Process -Id $id -ErrorAction SilentlyContinue)
}
function ClosePanelOf($p) {
	# Closes a panel as its page's Close does, which says no while it records, aims or has copies to finish; ends it
	# outright only when it doesn't answer. @($true, how) once it has ended; @($false, why) when it said no, and
	# runs on as it was.
	$info = PanelInfo
	$how = 'ended outright: no panel.json names it'
	if ($info -and [int]$info.pid -eq $p.Id) {
		$how = 'ended outright: its page didn''t answer'
		$u = [Uri][string]$info.url
		$site = '{0}://{1}' -f $u.Scheme, $u.Authority
		$st = Ask 'GET' "$site/status.json$($u.Query)"
		if ($st[0] -eq 200 -and $st[1]) {
			$state = [string]$st[1].state
			$left = 0
			try { $left = [int]$st[1].copies.pending } catch { }
			if ($state -ne 'ready') { return @($false, "it isn't idle (its state: $state)") }
			if ($left -gt 0) { return @($false, "it has $left $(if ($left -eq 1) { 'copy' } else { 'copies' }) to finish") }
			$cl = Ask 'POST' "$site/close$($u.Query)"
			if ($cl[0] -eq 409) { return @($false, "it said: $(if ($cl[1]) { $cl[1].error } else { 'not now' })") }
			if ($cl[0] -eq 200) {
				$waiting = 0
				try { $waiting = [int]$cl[1].waiting } catch { }
				if ($waiting -gt 0) {
					# copies started between the two questions: it closes itself once they are done
					if (Ended $p.Id 900) { return @($true, 'closed by its page''s Close, once its copies were done') }
					return @($false, "it closes itself once its $waiting copies are done, not within 15 min (it won't be started again)")
				}
				if (Ended $p.Id 30) { return @($true, 'closed by its page''s Close') }
				Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
				[void](Ended $p.Id 15)
				return @($true, 'asked to close, still open after 30 s: ended')
			}
		}
	}
	Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
	[void](Ended $p.Id 15)
	@($true, $how)
}
function StopTree([int]$id) {
	# rig.py and its job
	if ($OnWindows) { cmd /c "taskkill /PID $id /T /F >nul 2>&1" | Out-Null; return }
	$kill = @(Get-Command kill -CommandType Application -ErrorAction SilentlyContinue)[0].Source  # not Stop-Process
	& $kill -TERM $id 2>$null  # rig.py ends its job on SIGTERM
	foreach ($i in 1..60) { if (-not (Get-Process -Id $id -ErrorAction SilentlyContinue)) { return }; Start-Sleep -Milliseconds 500 }
	& $kill -KILL $id 2>$null
}
function SetEnv([hashtable]$vars) {
	# set these environment variables; returns what they were
	$old = @{}
	foreach ($k in $vars.Keys) { $old[$k] = [Environment]::GetEnvironmentVariable($k); [Environment]::SetEnvironmentVariable($k, $vars[$k]) }
	$old
}
function Verdict([string]$path, [datetime]$since) {
	$f = Get-Item -LiteralPath $path -ErrorAction SilentlyContinue
	if (-not $f -or $f.LastWriteTime -lt $since.AddSeconds(-2)) { return 'none (this run wrote no rig log)' }
	# rig.py puts the time first on each line: "23:41:07 RIG_CLEAN (...)"; the verdict is the line without it
	$last = @(Get-Content -LiteralPath $path | Where-Object { $_ -match '^(\d\d:\d\d:\d\d )?RIG_[A-Z]' }) | Select-Object -Last 1
	if ($last) { $last -replace '^\d\d:\d\d:\d\d ', '' } else { 'none (the rig log has no RIG_ line: rig.py was ended outright)' }
}

function Invoke-Run([string]$requestPath) {
	$r = Get-Content -LiteralPath $requestPath -Raw | ConvertFrom-Json
	$base = Join-Path $r.logDir "$($r.tag).$($r.run)"
	$script:RunLog = "$base.log"
	$done = "$base.done"
	if (Test-Path -LiteralPath $done) { Say "run $($r.run) has ended already ($done): not run again"; return 2 }
	$me = "$([Environment]::UserDomainName)\$([Environment]::UserName)"
	Say "the run starts, as $me (process $PID)$(if ($InTask) { ', in the desktop task' } else { ', in this window' })"
	Title "$($r.tag) (starting)"
	NoQuickEdit
	$script:Root = $r.root
	$script:PanelRe = $r.panel
	$script:ClosePanel = [bool]$r.closePanel
	$script:ProgramList = if ($r.programs) { @($r.programs) } else { $DefaultPrograms }
	$started = Get-Date
	$code = $null; $why = ''; $closed = @(); $panelText = 'left as it was'
	$vars = @{ RIG_OWNER = $r.owner; RIG_TAG = $r.tag; RIG_NOWAIT = '1'; RIG_PYTHON = $r.python; RIG_ROOT = $r.root }
	$old = $null
	$mutex = New-Object Threading.Mutex($false, $MutexName)
	$mine = $false
	try {
		try { $mine = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $mine = $true }
		if (-not $mine) { $code = 17; $why = 'another desktop run is running'; Say "NOT RUN: $why"; return $code }
		# The checks that matter most, once more, right before anything is changed
		$p = Paused (Now)
		if ($null -ne $p) { $code = 12; $why = "tests are paused ($p): a PAUSE is never lifted here"; Say "NOT RUN: $why"; return $code }
		$held = LockHolder
		if ($held) { $code = 11; $why = "the rig is held ($held)"; Say "NOT RUN: $why"; return $code }
		$busy = RigPrograms (Processes)
		if ($busy.Count) {
			$code = 14; $why = 'a rig program runs: ' + (@($busy | ForEach-Object { "$($_.Name) (process $($_.Id))" }) -join ', ')
			Say "NOT RUN: $why"; return $code
		}
		if ($r.closePanel) {
			$all = Processes
			$panels = @($all | Where-Object { IsPanel $_ })
			if ($panels.Count) {
				$notes = @()
				foreach ($c in $panels) {
					Say "closing the panel: process $($c.Id) ($($c.CommandLine))"
					$ok, $how = ClosePanelOf $c
					if (-not $ok) {
						$code = 19; $why = "the panel (process $($c.Id)) won't close now: $how"
						$panelText = (@($notes) + "not closed ($($c.Id)): $how, left running") -join '; '
						Say "NOT RUN: $why"; return $code
					}
					Say "the panel: $how"
					$closed += $c
					$notes += "closed ($($c.Id), $how)"
					$panelText = $notes -join '; '
				}
			} else { $panelText = 'none running, so none closed or opened'; Say 'no panel running: none closed' }
		}
		$old = SetEnv $vars
		$ps = (Get-Process -Id $PID).Path
		$argv = @((Join-Path $r.root 'rig.py'), 'run', '--no-wait', '--log-dir', $r.logDir, $r.owner, $r.tag, '--',
			$ps, '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $r.script)
		$line = ($argv | ForEach-Object { Quote $_ }) -join ' '
		Say "rig.py run: $($r.python) $line"
		KeepAwake $true
		$proc = Start-Process -FilePath $r.python -ArgumentList $line -NoNewWindow -PassThru -WorkingDirectory $r.logDir `
			-RedirectStandardOutput "$base.out" -RedirectStandardError "$base.err"
		$null = $proc.Handle  # Windows PowerShell: keeps its exit code readable
		$t0 = Get-Date
		$limit = $t0.AddMinutes([double]$r.timeLimit)
		$next = $t0
		while (-not $proc.WaitForExit(500)) {
			if ((Get-Date) -ge $next) {
				Title "$($r.tag) (running $([int]((Get-Date) - $t0).TotalMinutes) min of $($r.timeLimit), since $(Clock $t0))"
				$next = (Get-Date).AddSeconds(15)
			}
			if ((Get-Date) -ge $limit) {
				Say "the time limit ($($r.timeLimit) min) has passed: ending rig.py (process $($proc.Id)) and its job"
				StopTree $proc.Id
				[void]$proc.WaitForExit(60000)
				$code = 124; $why = "ended at the time limit ($($r.timeLimit) min)"
				break
			}
		}
		if ($null -eq $code) {
			$proc.WaitForExit()
			$code = $proc.ExitCode
			$why = if ($code -eq 75) { 'rig.py refused it (75): see the .out file' } else { "rig.py run's exit (the script's)" }
		}
		Say "rig.py ended: exit $code"
		return $code
	} catch {
		if ($null -eq $code) { $code = 1 }
		$why = "failed: $($_.Exception.Message)"
		Say $why
		return $code
	} finally {
		KeepAwake $false
		if ($old) { [void](SetEnv $old) }
		foreach ($c in $closed) {
			try {
				$id = StartAgain $c "$base.panel-$($c.Id)"
				Say "the panel started again: process $id"
				$panelText += "; started again ($id)"
			} catch {
				Say "the panel could NOT be started again: $($_.Exception.Message)"
				$panelText += "; NOT started again: $($_.Exception.Message)"
			}
		}
		$lines = @("run=$($r.run)", "tag=$($r.tag)", "exit=$code", "why=$why",
			"verdict=$(Verdict (Join-Path $r.logDir "$($r.tag).rig.log") $started)", "panel=$panelText",
			"started=$($started.ToString('yyyy-MM-dd HH:mm:ss', $Invariant))", "ended=$((Get-Date).ToString('yyyy-MM-dd HH:mm:ss', $Invariant))",
			"riglog=$(Join-Path $r.logDir "$($r.tag).rig.log")", "out=$base.out")
		try {
			[IO.File]::WriteAllText("$done.tmp", ($lines -join [Environment]::NewLine) + [Environment]::NewLine, $Utf8)
			Move-Item -LiteralPath "$done.tmp" -Destination $done -Force
			Say "done: $done (exit $code)"
		} catch { Say "the done file could NOT be written: $($_.Exception.Message)" }
		Title "$($r.tag) DONE (exit $code)"
		if ($mine) { try { $mutex.ReleaseMutex() } catch { } }
		$mutex.Dispose()
	}
}

if ($InTask) {
	if (-not (Test-Path -LiteralPath $InTask)) { Refuse 2 "-InTask: no $InTask" }
	exit (Invoke-Run $InTask)
}

# --- the start: arguments ---
if (-not $Script -or -not $Tag -or -not $Owner) { Refuse 2 'usage: rig_desktop.ps1 -Script <job.ps1> -Tag <tag> -Owner <you> [-ClosePanel] [-Hours ...] [-Check | -Here]' }
if ($Tag -notmatch '^[A-Za-z0-9_.-]+$') { Refuse 2 "-Tag '$Tag': letters, digits, '.', '_' and '-' only (it names files)" }
if ($Owner -notmatch '^[A-Za-z0-9_.@-]+$') { Refuse 2 "-Owner '$Owner': letters, digits, '.', '_', '-' and '@' only" }
if ($Hours -and -not (IsAny $Hours) -and $Hours -notmatch "^$HhMm-$HhMm(,$HhMm-$HhMm)*$") { Refuse 2 "-Hours '$Hours' is not HH:MM-HH:MM[,...] or any" }
if (-not ($TimeLimit -gt 0)) { Refuse 2 "-TimeLimit $TimeLimit`: minutes, more than 0" }
if ($Check -and $Here) { Refuse 2 '-Check and -Here: one or the other' }
if (-not $Root) { $Root = if ($env:RIG_ROOT) { $env:RIG_ROOT } else { 'C:\campy_data\live' } }
if (-not (Test-Path -LiteralPath (Join-Path $Root 'rig.py'))) { Refuse 2 "no rig.py in $Root (-Root, RIG_ROOT)" }
$PanelRe = if ($Panel) { $Panel } else { $DefaultPanel }
try { [void][regex]::new($PanelRe) } catch { Refuse 2 "-Panel '$Panel' is not a regular expression" }
$ProgramList = if ($Programs) { @($Programs -split ',' | ForEach-Object { Bare $_.Trim() } | Where-Object { $_ }) } else { $DefaultPrograms }
if (-not $Python) { $Python = $env:RIG_PYTHON }
if (-not $Python -and $OnWindows) { $Python = [Environment]::GetEnvironmentVariable('RIG_PYTHON', 'User') }
if (-not $Python) { Refuse 2 'no python.exe to run rig.py with: -Python, or RIG_PYTHON' }
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { Refuse 2 "-Python/RIG_PYTHON: no file $Python" }
$Python = (Resolve-Path -LiteralPath $Python).ProviderPath

# --- the script ---
if (-not (Test-Path -LiteralPath $Script -PathType Leaf)) { Refuse 15 "no script $Script" }
$Script = (Resolve-Path -LiteralPath $Script).ProviderPath
if ($Script -notmatch '(?i)\.ps1$') { Refuse 15 "$Script is not a .ps1" }
$errors = $null
[void][Management.Automation.Language.Parser]::ParseFile($Script, [ref]$null, [ref]$errors)
if ($errors -and $errors.Count) {
	Refuse 15 ("$Script doesn't parse: " + (@($errors | Select-Object -First 3 | ForEach-Object { "line $($_.Extent.StartLineNumber): $($_.Message)" }) -join '; '))
}
if (-not $LogDir) { $LogDir = Split-Path -Parent $Script }

# --- whether it may start now ---
$now = Now
$cfg = ExperimentConfig
$hoursText = $Hours
if (-not $Hours) {
	if ($cfg) { $Hours = Earlier $cfg.hours 30; $hoursText = "$Hours`: experiment.json's $($cfg.hours), ending 30 min early" }
	else { $Hours = 'any'; $hoursText = 'any' }
}
if ($IdleMinutes -lt 0) { $IdleMinutes = if ($cfg) { $cfg.idle_minutes } else { 15 } }
$no = New-Object Collections.ArrayList
function No([int]$code, [string]$text) { [void]$no.Add(@($code, $text)) }

if (-not (InHours $Hours $now)) { No 10 "$(($now).ToString('h:mm tt', $Invariant)) is outside the hours a run may start ($hoursText)" }
else {
	# and it ends within them, at its time limit at the latest
	$left = LeftInHours $Hours $now
	if ($null -ne $left -and $TimeLimit -gt $left) {
		$end = $now.Date.AddMinutes($now.Hour * 60 + $now.Minute + $left).ToString('h:mm tt', $Invariant)
		No 10 "the run may take $TimeLimit min (-TimeLimit), past the end of the hours at $end ($hoursText), $left min from now: give -TimeLimit $left or less"
	}
}
$held = LockHolder
if ($held) { No 11 "the rig is held ($held)" }
foreach ($w in (Waiting)) { No 11 "a run waits in rig.py's line ($w)" }
$p = Paused $now
if ($null -ne $p) { No 12 "tests are paused ($p); this script never lifts a PAUSE" }
$sessions = Sessions
if ($null -eq $sessions) { No 13 "can't tell whether anyone is using the machine (quser failed)" }
elseif ($IdleMinutes -gt 0) {
	foreach ($s in $sessions) {
		if ($null -eq $s.Idle -or $s.Idle -lt $IdleMinutes) { No 13 "someone may be using it: $(SessionText $s), under $IdleMinutes min" }
	}
}
foreach ($b in (RigPrograms (Processes))) {
	$what = if ((Bare $b.Name) -like 'python*' -and $b.CommandLine -match $PanelRe) { ' (the panel: -ClosePanel closes it for the run)' } else { '' }
	No 14 "a rig program runs: $($b.Name) (process $($b.Id))$what"
}
$elsewhere = RunningElsewhere
if ($elsewhere) { No 17 "a desktop run is still running: $elsewhere" }
$desktop = $null
if (-not $Here -and $null -ne $sessions) {
	$desktop = DesktopUser $sessions
	if (-not $desktop) {
		$who = @($sessions | ForEach-Object { $_.User } | Sort-Object -Unique) -join ', '
		if ($User) { No 16 "-User $User is not logged on (logged on: $(if ($who) { $who } else { 'nobody' }))" }
		elseif (-not $who) { No 16 'nobody is logged on at the desktop, so there is no desktop to run it at' }
		else { No 16 "several users are logged on ($who): say which with -User" }
	}
}
if ($no.Count) {
	foreach ($n in $no) { Write-Host "NOT STARTED ($($n[0])): $($n[1])" }
	exit $no[0][0]
}
if ($Check) {
	Write-Host "OK: it would start now$(if ($desktop) { " as $desktop" }) (hours $hoursText; rig free; no PAUSE; idle $IdleMinutes min or more; no rig program running)"
	exit 0
}

# --- start it ---
$run = '{0}-{1}' -f (Get-Date).ToString('yyyyMMdd-HHmmss', $Invariant), ([guid]::NewGuid().ToString('N').Substring(0, 4))
if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Force -Path $LogDir | Out-Null }
$LogDir = (Resolve-Path -LiteralPath $LogDir).ProviderPath
$base = Join-Path $LogDir "$Tag.$run"
$request = [ordered]@{ run = $run; tag = $Tag; owner = $Owner; script = $Script; logDir = $LogDir; root = $Root; python = $Python
	timeLimit = $TimeLimit; closePanel = [bool]$ClosePanel; panel = $PanelRe; programs = @($ProgramList); user = $desktop; hours = $hoursText
	by = "$([Environment]::UserDomainName)\$([Environment]::UserName)"; asked = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss', $Invariant) }
[IO.File]::WriteAllText("$base.json", ($request | ConvertTo-Json) + [Environment]::NewLine, $Utf8)
$script:RunLog = "$base.log"
Say "run $run of $Script, tag $Tag, owner $Owner$(if ($ClosePanel) { ', panel closed for it' }); checks passed (hours $hoursText)"

if ($Here) {
	$code = Invoke-Run "$base.json"
	Write-Host ''
	Get-Content -LiteralPath "$base.done" -ErrorAction SilentlyContinue | ForEach-Object { Write-Host "  $_" }
	exit $code
}

try {
	$ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
	$action = New-ScheduledTaskAction -Execute $ps -WorkingDirectory $LogDir `
		-Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "{0}" -InTask "{1}"' -f $PSCommandPath, "$base.json")
	$principal = New-ScheduledTaskPrincipal -UserId $desktop -LogonType Interactive -RunLevel Limited
	$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
		-ExecutionTimeLimit (New-TimeSpan -Minutes ([math]::Ceiling($TimeLimit) + 30))
	Register-ScheduledTask -TaskName $TaskName -Action $action -Principal $principal -Settings $settings -Force `
		-Description "rig_desktop.ps1: run $run ($Tag, by $Owner) at the desktop, under the rig lock; no trigger" | Out-Null
	Start-ScheduledTask -TaskName $TaskName
} catch {
	Say "NOT STARTED (18): the task couldn't be registered or started: $($_.Exception.Message)"
	exit 18
}
# It has started once its first line is in the run's log
$until = (Get-Date).AddSeconds(30)
while ((Get-Date) -lt $until) {
	if (Select-String -LiteralPath "$base.log" -SimpleMatch -Quiet -Pattern 'the run starts, as') { break }
	Start-Sleep -Milliseconds 500
}
if (-not (Select-String -LiteralPath "$base.log" -SimpleMatch -Quiet -Pattern 'the run starts, as')) {
	$t = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
	$info = $t | Get-ScheduledTaskInfo -ErrorAction SilentlyContinue
	try { Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue } catch { }
	Say ("NOT STARTED (18): the task didn't start within 30 s (state {0}, last result 0x{1:X}); stopped, nothing ran" -f $t.State, [int64]$info.LastTaskResult)
	exit 18
}
Write-Host "STARTED run $run as $desktop (task '$TaskName')"
Write-Host "  log:       $base.log"
Write-Host "  rig log:   $(Join-Path $LogDir "$Tag.rig.log")"
Write-Host "  done file: $base.done   (exit=<code> once the run has ended, however it ended)"
exit 0
