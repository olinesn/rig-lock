"""rig_desktop.ps1: run a script at a Windows machine's desktop, from SSH, under the rig lock.

Before it registers anything it refuses, each with its own exit code: outside the hours, the rig held or someone in
rig.py's line, tests paused, someone at the machine, a rig program running, a script that doesn't parse, nobody (or
nobody clear) to run it as, a desktop run still running. These are run with -Check, which registers nothing. Then a
run itself, with -Here (in the test's own process instead of a Task Scheduler task, which needs a logged-on desktop):
it runs under rig.py run, closes the panel as the panel's own Close does (a panel that is recording, aiming or
copying says no, and nothing runs; one that doesn't answer is ended) and starts it again, stops at its time limit,
and always writes a done file named by the run's own id. Last, the task's own checks (-InTask): a PAUSE, a lock or a
rig program that appeared after the start, or another run, stops it before the panel is touched, and a PAUSE is never
lifted.

quser's table comes from a file (RIG_QUSER), the processes running from another (RIG_PROCESSES: pid, name, command
line), campy's panel.json from RIG_PANEL_JSON (a fake panel answers its page's /status.json and /close), and
the time from RIG_DESKTOP_NOW. It needs PowerShell: powershell on Windows, pwsh elsewhere (skipped
without it)."""

import datetime, json, os, re, shutil, subprocess, sys, threading, time

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DESKTOP = os.path.join(LOCK_DIR, "rig_desktop.ps1")
sys.path.insert(0, LOCK_DIR)
import rig as riglib  # noqa: E402

WINDOWS = sys.platform == "win32"
PWSH = shutil.which("powershell") if WINDOWS else shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not PWSH, reason="needs PowerShell (powershell on Windows, pwsh elsewhere)")
NOW = "2026-12-15 23:00"
RUN = re.compile(r"\brun (\d{8}-\d{6}-[0-9a-f]{4})\b")
PANEL_RE = "campy[.-]session(\\.exe)?[\"']?\\s+panel\\b"

HEADER = " USERNAME              SESSIONNAME        ID  STATE   IDLE TIME  LOGON TIME\n"
def quser(*rows):
	"""quser's table: rows of (user, session name or '', id, state, idle)."""
	return HEADER + "".join(" %-21s %-18s %2d  %-6s %9s  12/15/2026 9:00 AM\n" % r for r in rows)
IDLE = quser(("lab", "console", 1, "Active", "1:05"))


class Desk:
	"""A lock folder, a job folder with a script, quser's table and the processes running."""

	def __init__(self, tmp_path):
		self.tmp = tmp_path
		self.root = tmp_path / "root"
		self.root.mkdir()
		for name in riglib.FILES:
			shutil.copy(os.path.join(LOCK_DIR, name), str(self.root / name))
		self.jobs = tmp_path / "jobs"
		self.jobs.mkdir()
		self.script = self.jobs / "job.ps1"
		self.script.write_text("'job ran'\n")
		self.quser = tmp_path / "quser.txt"
		self.quser.write_text(IDLE)
		self.procs = tmp_path / "procs.txt"
		self.procs.write_text("")
		self.env = dict(os.environ, RIG_ROOT=str(self.root), RIG_QUSER=str(self.quser), RIG_PROCESSES=str(self.procs),
			RIG_DESKTOP_NOW=NOW, RIG_PERIOD="0.3", RIG_CPU="1000", RIG_IO="100000",
			RIG_PANEL_JSON=str(tmp_path / "panel.json"))  # never this computer's own
		for k in ("RIG_JOB", "RIG_TAG", "RIG_OWNER", "RIG_NOWAIT", "RIG_LOGDIR", "RIG_STRICT", "RIG_PYTHON", "RIG_GPU",
				"RIG_WHOLE", "RIG_ALLOW", "RIG_EXTRA"):
			self.env.pop(k, None)

	def __call__(self, *args, now=None, tag="t", owner="tester", python=sys.executable, **env):
		a = ["-Script", str(self.script), "-Tag", tag, "-Owner", owner, "-Python", python] + list(args)
		e = dict(self.env, **env)
		if now:
			e["RIG_DESKTOP_NOW"] = now
		return subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", DESKTOP] + a, env=e,
			capture_output=True, text=True, timeout=240)

	def processes(self, *rows):
		"""The processes running, as (pid, name, command line)."""
		self.procs.write_text("".join("%d\t%s\t%s\n" % r for r in rows))

	def made(self):
		"""What a start left in the job folder besides the script."""
		return sorted(p.name for p in self.jobs.iterdir() if p.name != self.script.name)


@pytest.fixture
def desk(tmp_path):
	return Desk(tmp_path)


def out(r):
	return r.stdout + r.stderr


def ended_pid():
	"""The id of a process that has ended."""
	return int(subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"], capture_output=True, text=True).stdout)


def done_fields(path):
	return dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)


# It would start: -Check says so, and leaves nothing behind

def test_check_says_it_would_start_and_starts_nothing(desk):
	r = desk("-Check")
	assert r.returncode == 0, out(r)
	assert "OK: it would start now as lab" in r.stdout
	assert desk.made() == []


# Each refusal, with its own exit code; nothing is written, nothing closed

def lock(desk, text):
	(desk.root / "gpu.lock").write_text(text + "\n")

def ticket(desk, pid):
	q = desk.root / "rig-queue"
	q.mkdir(exist_ok=True)
	(q / ("%020d-%d" % (time.time_ns(), pid))).write_text("want=whole; owner=o; tag=t; since=x; rigpid=%d; rigstart=0\n" % pid)

REFUSALS = {
	"outside the hours": (10, lambda d: [], {"now": "2026-12-15 12:00"}, ["-Hours", "18:00-08:30"], "outside the hours"),
	"rig held": (11, lambda d: lock(d, "other t since 2026-12-15 22:00:00 rigpid=%d rigstart=0 (waiting)" % os.getpid()),
		{}, [], "the rig is held"),
	"rig held by hand": (11, lambda d: lock(d, "someone 2026-12-15 12:00"), {}, [], "the rig is held"),
	"a run waits in line": (11, lambda d: ticket(d, os.getpid()), {}, [], "waits in rig.py's line"),
	"paused": (12, lambda d: (d.root / "PAUSE").write_text("until=2026-12-16 09:00; how=Stop button; at=x\n"),
		{}, [], "tests are paused"),
	"paused until resumed": (12, lambda d: (d.root / "PAUSE").write_text("until=resume; how=x\n"), {}, [], "tests are paused"),
	"someone at the machine": (13, lambda d: d.quser.write_text(quser(("lab", "console", 1, "Active", "5"))), {}, [],
		"someone may be using it: session 1 (lab console, Active, idle 5 min), under 15 min"),
	"someone at the machine this minute": (13, lambda d: d.quser.write_text(quser(("lab", "rdp-tcp#0", 2, "Active", "."))),
		{}, [], "idle 0 min"),
	"quser can't be read": (13, lambda d: d.quser.unlink(), {}, [], "quser failed"),
	"SpinView": (14, lambda d: d.processes((4242, "SpinView.exe", "SpinView.exe")), {}, [], "SpinView.exe (process 4242)"),
	"RECORDER": (14, lambda d: d.processes((4243, "rec_usgh.exe", "rec_usgh.exe")), {}, [], "rec_usgh.exe"),
	"a copy": (14, lambda d: d.processes((4244, "robocopy.exe", "robocopy a b")), {}, [], "robocopy.exe"),
	"a Python": (14, lambda d: d.processes((4245, "python.exe", "python.exe train.py")), {}, [], "python.exe (process 4245)"),
	"the panel, not to be closed": (14, lambda d: d.processes((4246, "python.exe", "python -m campy.session panel C:\\c")),
		{}, [], "-ClosePanel closes it"),
	"no script": (15, lambda d: d.script.unlink(), {}, [], "no script"),
	"a script that doesn't parse": (15, lambda d: d.script.write_text("if ($x {\n"), {}, [], "doesn't parse: line"),
	"nobody logged on": (16, lambda d: d.quser.write_text(HEADER), {}, [], "nobody is logged on"),
	"two users, neither at the console": (16, lambda d: d.quser.write_text(quser(("lab", "rdp-tcp#0", 2, "Active", "1:05"),
		("other", "", 3, "Disc", "1+02:05"))), {}, [], "several users are logged on (lab, other)"),
	"a user who isn't logged on": (16, lambda d: None, {}, ["-User", "someone"], "-User someone is not logged on"),
}

@pytest.mark.parametrize("case", sorted(REFUSALS))
def test_refusal(desk, case):
	code, setup, kw, args, text = REFUSALS[case]
	setup(desk)
	pause = (desk.root / "PAUSE").read_bytes() if (desk.root / "PAUSE").exists() else None
	r = desk("-Check", *args, **kw)
	assert r.returncode == code, out(r)
	assert text in out(r), out(r)
	r = desk(*args, **kw)  # without -Check: the same, and nothing registered or written
	assert r.returncode == code, out(r)
	assert desk.made() == []
	if pause is not None:
		assert (desk.root / "PAUSE").read_bytes() == pause  # never lifted


def test_every_reason_is_said_and_the_first_decides_the_exit(desk):
	(desk.root / "PAUSE").write_text("until=resume\n")
	desk.processes((4242, "Bonsai.exe", "Bonsai.exe"))
	r = desk("-Check", "-Hours", "18:00-08:30", now="2026-12-15 12:00")
	assert r.returncode == 10, out(r)
	assert "NOT STARTED (10)" in r.stdout and "NOT STARTED (12)" in r.stdout and "NOT STARTED (14): a rig program runs: Bonsai.exe" in r.stdout


def test_a_desktop_run_still_running(desk):
	# Every run holds a mutex from its task's start to its done file
	hold = subprocess.Popen([PWSH, "-NoProfile", "-Command", "$m = New-Object Threading.Mutex($false, 'Global\\rig_desktop'); "
		"[void]$m.WaitOne(); [Console]::Out.WriteLine('held'); [Console]::Out.Flush(); Start-Sleep 120"],
		stdout=subprocess.PIPE, text=True)
	try:
		assert hold.stdout.readline().strip() == "held"
		r = desk("-Check")
		assert r.returncode == 17, out(r)
		assert "a desktop run is still running" in r.stdout
	finally:
		hold.kill()
		hold.wait()
	assert desk("-Check").returncode == 0


# What doesn't stop it

def test_a_lock_whose_holders_have_ended_is_free(desk):
	pid = ended_pid()
	lock(desk, "other t since 2026-12-15 22:00:00 rigpid=%d rigstart=0 job=t-1 pid=%d pidstart=0" % (pid, pid))
	ticket(desk, pid)
	(desk.root / "rig-queue" / "00000000000000000001-1.tmp").write_text("want=whole; rigpid=%d; rigstart=0\n" % os.getpid())
	r = desk("-Check")
	assert r.returncode == 0, out(r)


def test_a_pause_whose_time_has_passed_is_no_pause_and_stays(desk):
	(desk.root / "PAUSE").write_text("until=2026-12-15 09:00; how=Stop button\n")
	r = desk("-Check")
	assert r.returncode == 0, out(r)
	assert (desk.root / "PAUSE").read_text() == "until=2026-12-15 09:00; how=Stop button\n"  # rig.py removes it, not this


def test_the_panel_is_no_rig_program_when_it_is_closed_for_the_run(desk):
	desk.processes((4246, "python.exe", '"C:\\envs\\campy\\python.exe" "C:\\envs\\campy\\Scripts\\campy-session.exe" panel C:\\c'),
		(4247, "pythonw.exe", "pythonw -m campy.session panel C:\\c"))
	r = desk("-Check", "-ClosePanel")
	assert r.returncode == 0, out(r)
	desk.processes((4246, "python.exe", "python -m campy.session panel C:\\c"), (4248, "python.exe", "python train.py"))
	r = desk("-Check", "-ClosePanel")
	assert r.returncode == 14 and "process 4248" in r.stdout and "process 4246" not in r.stdout, out(r)


def test_idle_time_and_who_to_run_as(desk):
	desk.quser.write_text(quser(("lab", "console", 1, "Active", "20"), ("other", "", 3, "Disc", "2+01:00")))
	r = desk("-Check")
	assert r.returncode == 0 and "as lab" in r.stdout, out(r)  # the console's user, of two
	r = desk("-Check", "-User", "other")
	assert r.returncode == 0 and "as other" in r.stdout, out(r)
	r = desk("-Check", "-IdleMinutes", "30")
	assert r.returncode == 13 and "session 1 (lab console, Active, idle 20 min), under 30 min" in r.stdout, out(r)
	desk.quser.write_text(quser(("lab", "console", 1, "Active", ".")))
	assert desk("-Check", "-IdleMinutes", "0").returncode == 0


# The hours: what they mean to rig.py, and an experiment machine's, ending 30 minutes early

HOURS = [("22:00-06:00", "12:00"), ("22:00-06:00", "23:30"), ("22:00-06:00", "05:59"), ("22:00-06:00", "06:00"),
	("22:00-06:00", "22:00"), ("08:00-09:00,18:00-19:00", "18:30"), ("08:00-09:00,18:00-19:00", "12:00"),
	("9:00-17:00", "08:59"), ("any", "03:00")]

@pytest.mark.parametrize("hours,now", HOURS)
def test_hours_mean_what_they_mean_to_rig_py(desk, hours, now):
	h, m = now.split(":")
	inside = riglib.in_hours(hours, datetime.datetime(2026, 12, 15, int(h), int(m)))
	r = desk("-Check", "-Hours", hours, "-TimeLimit", "1", now="2026-12-15 " + now)  # the end: its own test
	assert r.returncode == (0 if inside else 10), out(r)


@pytest.mark.parametrize("hours,now,starts", [
	("18:00-09:00", "18:00", True), ("18:00-09:00", "17:59", False), ("18:00-09:00", "08:29", True),
	("18:00-09:00", "08:30", False), ("18:00-09:00", "09:30", False), ("22:00-06:00", "05:15", True),
	("22:00-06:00", "05:30", False), ("08:00-08:20,20:00-23:00", "08:10", False), ("08:00-08:20,20:00-23:00", "22:15", True),
	("any", "08:45", True)])
def test_an_experiment_machine_s_hours_end_30_minutes_early(desk, hours, now, starts):
	(desk.root / "experiment.json").write_text(json.dumps({"hours": hours, "idle_minutes": 15}))
	r = desk("-Check", "-TimeLimit", "1", now="2026-12-15 " + now)  # the end: its own test
	assert r.returncode == (0 if starts else 10), out(r)
	if not starts:
		assert "experiment.json's %s, ending 30 min early" % hours in r.stdout


@pytest.mark.parametrize("hours,option,now,limit,left", [
	("18:00-09:00", None, "07:00", "90", None), ("18:00-09:00", None, "07:00", "91", 90),
	("18:00-09:00", None, "07:00", None, 90),  # the default time limit, 120 min
	("18:00-09:00", None, "18:00", None, None), ("18:00-09:00", None, "08:29", "1", None),
	(None, "22:00-06:00", "05:00", "60", None), (None, "22:00-06:00", "05:00", "61", 60),
	(None, "22:00-00:00,00:00-06:00", "23:00", "420", None), (None, "22:00-00:00,00:00-06:00", "23:00", "421", 420),
	(None, "00:00-12:00,12:00-00:00", "23:00", "5000", None), (None, "any", "08:45", "5000", None)])
def test_a_run_must_be_able_to_end_within_the_hours(desk, hours, option, now, limit, left):
	# its time limit from now ends within the hours (ranges that follow on from each other count as one)
	if hours:
		(desk.root / "experiment.json").write_text(json.dumps({"hours": hours, "idle_minutes": 15}))
	args = (["-Hours", option] if option else []) + (["-TimeLimit", limit] if limit else [])
	r = desk("-Check", *args, now="2026-12-15 " + now)
	assert r.returncode == (0 if left is None else 10), out(r)
	if left is not None:
		assert "%d min from now: give -TimeLimit %d or less" % (left, left) in r.stdout, out(r)
	if hours == "18:00-09:00" and left is not None:
		assert "past the end of the hours at 8:30 AM" in r.stdout, out(r)


def test_an_experiment_machine_s_idle_minutes(desk):
	(desk.root / "experiment.json").write_text(json.dumps({"hours": "any", "idle_minutes": 90}))
	r = desk("-Check")
	assert r.returncode == 13 and "under 90 min" in r.stdout, out(r)


# Wrong arguments: exit 2 (or PowerShell's own refusal), nothing done

@pytest.mark.parametrize("args,kw", [([], {"tag": "a b"}), ([], {"tag": "a/b"}), ([], {"owner": "me you"}),
	(["-Hours", "25:00-06:00"], {}), (["-Hours", "22-06"], {}), (["-TimeLimit", "0"], {}), (["-Check", "-Here"], {}),
	([], {"python": os.path.join("no", "python.exe")}), (["-Panel", "(("], {})])
def test_wrong_arguments(desk, args, kw):
	r = desk(*args, **kw)
	assert r.returncode == 2, out(r)
	assert desk.made() == []


def test_no_rig_py_in_the_lock_s_folder(desk):
	(desk.root / "rig.py").unlink()
	r = desk("-Check")
	assert r.returncode == 2 and "no rig.py in" in r.stderr, out(r)


@pytest.mark.parametrize("args", [["-ClosPanel"], ["extra"]])
def test_powershell_refuses_unknown_arguments(desk, args):
	r = desk(*args)
	assert r.returncode not in (0, 2), out(r)
	assert desk.made() == []


# A run (-Here: in this process rather than a Task Scheduler task)

FAKE_PANEL = r"""
import http.server, json, os, sys, threading, time, urllib.parse
mark, mode, info = sys.argv[3], sys.argv[4], sys.argv[5]
KEY = "the-page-key-0123456789"
def note(text):
	with open(mark, "a") as f:
		f.write(text + "\n")
note("started %d" % os.getpid())
class Page(http.server.BaseHTTPRequestHandler):
	# campy's panel page, as rig_desktop.ps1 asks it: /status.json and /close, with the key (?t=)
	def log_message(self, *args):
		pass
	def Send(self, code, body):
		data = json.dumps(body).encode()
		self.send_response(code)
		self.send_header("Content-Type", "application/json")
		self.send_header("Content-Length", str(len(data)))
		self.end_headers()
		self.wfile.write(data)
	def Asked(self):
		url = urllib.parse.urlparse(self.path)
		note("%s %s" % (self.command, url.path))
		return urllib.parse.parse_qs(url.query).get("t", [""])[0] == KEY
	def do_GET(self):
		if not self.Asked():
			return self.Send(403, {"error": "wrong key"})
		self.Send(200, {"state": "recording" if mode == "recording" else "ready",
			"copies": {"pending": 2 if mode == "copies" else 0, "jobs": [], "close_when_copied": False}})
	def do_POST(self):
		# the body read before anything is answered, as campy's panel does: on Windows a connection closed with its
		# request's body unread is reset (and Windows PowerShell sends the body only after Expect: 100-continue)
		size = int(self.headers.get("Content-Length") or 0)
		if size > 0:
			self.rfile.read(size)
		if not self.Asked():
			return self.Send(403, {"error": "wrong key"})
		if mode == "aiming":
			return self.Send(409, {"error": "campy-aim is open (Aim cameras): close it first"})
		self.Send(200, {"ok": True})
		threading.Timer(0.3, lambda: os._exit(0)).start()  # the panel closes
if mode != "silent":
	server = http.server.HTTPServer(("127.0.0.1", 0), Page)
	threading.Thread(target=server.serve_forever, daemon=True).start()
	with open(info, "w") as f:
		json.dump({"pid": os.getpid(), "url": "http://127.0.0.1:%d/?t=%s" % (server.server_port, KEY)}, f)
time.sleep(120)
"""

def fake_panel(desk, mode="silent", name="panel"):
	"""A python process whose command line is the panel's. It writes 'started <pid>' to <name>.txt each time it
	starts, and each request its page gets. silent: no page, no panel.json (as a panel that doesn't answer);
	closes: idle, and closes when asked; recording, copies: its status says so; aiming: /close says no (409).
	Returns (its Popen, the file)."""
	mark = desk.tmp / (name + ".txt")
	code = desk.tmp / "fake_panel.py"
	code.write_text(FAKE_PANEL)
	argv = [sys.executable, str(code), "campy.session", "panel", str(mark), mode, desk.env["RIG_PANEL_JSON"]]
	p = subprocess.Popen(argv)
	threading.Thread(target=p.wait, daemon=True).start()  # reaped as soon as it ends (no zombie for Get-Process)
	t0 = time.monotonic()
	while not (mark.exists() and mark.read_text().endswith("\n")) or (mode != "silent" and
			not os.path.exists(desk.env["RIG_PANEL_JSON"])):
		assert time.monotonic() - t0 < 30, "the fake panel didn't start"
		time.sleep(0.1)
	desk.panel_row = (p.pid, "python.exe", subprocess.list2cmdline(argv))
	desk.processes(desk.panel_row)
	return p, mark


def starts(mark):
	"""The fake panel's starts: its pids, the first the test's own."""
	return [int(line.split()[1]) for line in mark.read_text().splitlines() if line.startswith("started ")]


def end_panels(desk, mark, p):
	"""Ends every panel the test had: its own (p), and each one rig_desktop.ps1 started again, which its done file
	names even before that panel has noted its start. On Windows a python.exe left running counts as GPU use to
	rig.py, which would refuse later tests' runs (75)."""
	p.kill()
	pids = set(starts(mark)[1:]) if mark.exists() else set()
	for done in desk.jobs.glob("*.done"):
		pids.update(int(n) for n in re.findall(r"started again \((\d+)\)", done.read_text()))
	for pid in pids:
		try:
			os.kill(pid, 9 if not WINDOWS else 15)
		except OSError:
			pass


def run_id(r):
	m = RUN.search(r.stdout)
	assert m, out(r)
	return m.group(1)


@pytest.mark.alone
def test_a_run_under_the_lock_leaves_a_done_file_named_by_its_own_run(desk):
	seen = desk.jobs / "seen.txt"
	# On Windows with rig_guard.ps1's line first, as most rig scripts have it: inside the run, it finds its job (gpu.lock
	# names it) and goes on. (On Linux the lock is a flock, which rig_guard.ps1 doesn't read.)
	guard = ". '%s' @args; if ($null -ne $RigExit) { exit $RigExit }\n" % (desk.root / "rig_guard.ps1") if WINDOWS else ""
	desk.script.write_text(guard + "\"job=$env:RIG_JOB owner=$env:RIG_OWNER nowait=$env:RIG_NOWAIT\" | "
		"Set-Content -LiteralPath '%s'\nexit 3\n" % seen)
	r = desk("-Here", tag="first")
	assert r.returncode == 3, out(r)
	run = run_id(r)
	done = desk.jobs / ("first.%s.done" % run)
	f = done_fields(done)
	assert f["run"] == run and f["exit"] == "3" and f["tag"] == "first", f
	assert f["verdict"].startswith("RIG_"), f
	assert f["panel"] == "left as it was"
	job = seen.read_text()
	assert re.match(r"job=first-\d+ owner=tester nowait=1", job), job
	assert "RIG_" in (desk.jobs / "first.rig.log").read_text()
	assert {"first.%s.%s" % (run, ext) for ext in ("json", "log", "out", "err", "done")} <= set(desk.made())
	before = done.read_text()

	# Another start of the same tag: a new run, its own done file; the first's is as it was
	desk.script.write_text("exit 0\n")
	r = desk("-Here", tag="first")
	assert r.returncode == 0, out(r)
	again = run_id(r)
	assert again != run
	assert done_fields(desk.jobs / ("first.%s.done" % again))["exit"] == "0"
	assert done.read_text() == before


@pytest.mark.alone
def test_the_panel_is_closed_for_the_run_and_started_again(desk):
	p, mark = fake_panel(desk)
	seen = desk.jobs / "seen.txt"
	desk.script.write_text("$gone = -not (Get-Process -Id %d -ErrorAction SilentlyContinue)\n"
		"\"panel gone: $gone\" | Set-Content -LiteralPath '%s'\n" % (p.pid, seen))
	try:
		t0 = time.monotonic()
		r = desk("-Here", "-ClosePanel")
		assert r.returncode == 0, out(r)
		# whoever started it has its answer while the panel it started again still runs (the fake one runs 120 s): the
		# panel doesn't keep rig_desktop.ps1's output open, which would hold an ssh session until the panel ends
		assert time.monotonic() - t0 < 60, out(r)
		assert seen.read_text().strip() == "panel gone: True"
		assert p.poll() is not None
		t0 = time.monotonic()
		while len(starts(mark)) < 2 and time.monotonic() - t0 < 30:
			time.sleep(0.2)
		assert len(starts(mark)) == 2, "the panel wasn't started again"
		f = done_fields(desk.jobs / ("t.%s.done" % run_id(r)))
		# no panel.json names it, so it can't be asked: ended outright
		assert f["panel"].startswith("closed (%d, ended outright: no panel.json names it); started again (" % p.pid), f
	finally:
		end_panels(desk, mark, p)


@pytest.mark.alone
def test_the_panel_is_closed_by_its_own_close_and_started_again(desk):
	p, mark = fake_panel(desk, "closes")
	seen = desk.jobs / "seen.txt"
	desk.script.write_text("$gone = -not (Get-Process -Id %d -ErrorAction SilentlyContinue)\n"
		"\"panel gone: $gone\" | Set-Content -LiteralPath '%s'\n" % (p.pid, seen))
	try:
		r = desk("-Here", "-ClosePanel")
		assert r.returncode == 0, out(r)
		assert seen.read_text().strip() == "panel gone: True"
		t0 = time.monotonic()
		while p.returncode is None and time.monotonic() - t0 < 10:
			time.sleep(0.1)
		assert p.returncode == 0, "the panel didn't close by itself: %r" % p.returncode  # ended outright: not 0
		lines = mark.read_text().splitlines()
		assert lines[1:3] == ["GET /status.json", "POST /close"], lines  # asked, with its key
		f = done_fields(desk.jobs / ("t.%s.done" % run_id(r)))
		assert f["panel"].startswith("closed (%d, closed by its page's Close); started again (" % p.pid), f
		t0 = time.monotonic()
		while len(starts(mark)) < 2 and time.monotonic() - t0 < 30:
			time.sleep(0.2)
		assert len(starts(mark)) == 2, "the panel wasn't started again"
	finally:
		end_panels(desk, mark, p)


@pytest.mark.alone
@pytest.mark.parametrize("mode,said", [("recording", "it isn't idle (its state: recording)"),
	("copies", "it has 2 copies to finish"), ("aiming", "it said: campy-aim is open (Aim cameras): close it first")])
def test_a_panel_that_is_busy_says_no_and_nothing_runs(desk, mode, said):
	p, mark = fake_panel(desk, mode)
	seen = desk.jobs / "seen.txt"
	desk.script.write_text("'ran' | Set-Content -LiteralPath '%s'\n" % seen)
	try:
		r = desk("-Here", "-ClosePanel")
		assert r.returncode == 19, out(r)
		f = done_fields(desk.jobs / ("t.%s.done" % run_id(r)))
		assert f["exit"] == "19" and f["why"] == "the panel (process %d) won't close now: %s" % (p.pid, said), f
		assert f["panel"] == "not closed (%d): %s, left running" % (p.pid, said), f
		assert f["verdict"].startswith("none"), f  # rig.py never ran
		assert not seen.exists(), "the script ran"
		assert p.poll() is None, "the panel was closed"
		assert len(starts(mark)) == 1, "a second panel was started"
		if mode != "aiming":
			assert "POST /close" not in mark.read_text()  # not even asked to close: it would close once its copies are done
	finally:
		end_panels(desk, mark, p)


@pytest.mark.alone
def test_a_run_ends_at_its_time_limit_and_still_starts_the_panel_and_writes_its_done_file(desk):
	p, mark = fake_panel(desk)
	desk.script.write_text("Start-Sleep 120\n'not reached'\n")
	try:
		t0 = time.monotonic()
		r = desk("-Here", "-ClosePanel", "-TimeLimit", "0.05")  # 3 s
		assert r.returncode == 124, out(r)
		assert time.monotonic() - t0 < 100
		f = done_fields(desk.jobs / ("t.%s.done" % run_id(r)))
		assert f["exit"] == "124" and "time limit" in f["why"], f
		assert "started again" in f["panel"], f
		assert "not reached" not in (desk.jobs / ("t.%s.out" % run_id(r))).read_text()
	finally:
		end_panels(desk, mark, p)


# The task's own checks (-InTask), for what can change between the start and the task

def request(desk, run, **kw):
	r = dict(run=run, tag="t", owner="tester", script=str(desk.script), logDir=str(desk.jobs), root=str(desk.root),
		python=sys.executable, timeLimit=5, closePanel=True, panel=PANEL_RE)
	r.update(kw)
	path = desk.jobs / ("t.%s.json" % run)
	path.write_text(json.dumps(r))
	return path


def in_task(desk, path):
	return subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", DESKTOP, "-InTask", str(path)],
		env=desk.env, capture_output=True, text=True, timeout=240)


@pytest.mark.alone
@pytest.mark.parametrize("case", ["paused", "rig held", "a rig program", "another run"])
def test_the_task_checks_again_before_it_touches_anything(desk, case):
	p, mark = fake_panel(desk)
	seen = desk.jobs / "seen.txt"
	desk.script.write_text("'ran' | Set-Content -LiteralPath '%s'\n" % seen)
	pause = b"until=2026-12-16 09:00; how=Stop button; at=x\n"
	hold = None
	if case == "paused":
		(desk.root / "PAUSE").write_bytes(pause)
	elif case == "rig held":
		lock(desk, "other t since 2026-12-15 22:00:00 rigpid=%d rigstart=0" % os.getpid())
	elif case == "a rig program":
		desk.processes(desk.panel_row, (4242, "SpinView.exe", "SpinView.exe"))
	else:
		hold = subprocess.Popen([PWSH, "-NoProfile", "-Command", "$m = New-Object Threading.Mutex($false, 'Global\\rig_desktop'); "
			"[void]$m.WaitOne(); [Console]::Out.WriteLine('held'); [Console]::Out.Flush(); Start-Sleep 120"],
			stdout=subprocess.PIPE, text=True)
		assert hold.stdout.readline().strip() == "held"
	try:
		r = in_task(desk, request(desk, "20261215-230000-abcd"))
		code = {"paused": 12, "rig held": 11, "a rig program": 14, "another run": 17}[case]
		assert r.returncode == code, out(r)
		f = done_fields(desk.jobs / "t.20261215-230000-abcd.done")
		assert f["exit"] == str(code) and f["run"] == "20261215-230000-abcd", f
		assert f["panel"] == "left as it was"
		assert p.poll() is None, "the panel was closed"
		assert not seen.exists(), "the script ran"
		if case == "paused":
			assert (desk.root / "PAUSE").read_bytes() == pause  # never lifted
	finally:
		end_panels(desk, mark, p)
		if hold:
			hold.kill()
			hold.wait()


def test_a_run_that_has_ended_is_not_run_again(desk):
	path = request(desk, "20261215-230000-abcd", closePanel=False)
	(desk.jobs / "t.20261215-230000-abcd.done").write_text("run=20261215-230000-abcd\nexit=0\n")
	r = in_task(desk, path)
	assert r.returncode == 2, out(r)
	assert "has ended already" in r.stdout
