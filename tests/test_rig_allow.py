"""rig.py allow: on an experiment machine, a daytime override that ends by itself. It lets a test start outside
experiment.json's hours until a set time, without editing experiment.json; nothing else is waived (PAUSE, the
idle rule, a device or ephys program in use, the banner).

quser's table comes from a file (RIG_QUSER) and the banner is off, as in test_rig_experiment.py."""

import datetime, json, os, signal, subprocess, sys, time

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(LOCK_DIR, "rig.py")
sys.path.insert(0, LOCK_DIR)
import rig  # noqa: E402

pytestmark = pytest.mark.alone

RUNS = os.name == "nt" or sys.platform.startswith(("linux", "darwin"))
runs = pytest.mark.skipif(not RUNS, reason="rig.py reads processes on Linux, macOS and Windows only")

QUSER = """ USERNAME              SESSIONNAME        ID  STATE   IDLE TIME  LOGON TIME
>lab                   console             1  Active      {idle}  11/4/2026 9:00 PM
"""
NOON = datetime.datetime(2026, 12, 10, 12, 0)
NIGHTS = dict(rig.EXPERIMENT_DEFAULTS, hours="18:00-09:00", banner=False)


@pytest.fixture
def root(tmp_path, monkeypatch):
	monkeypatch.setattr(rig, "ROOT", str(tmp_path))
	q = tmp_path / "quser.txt"
	q.write_text(QUSER.format(idle="20"))
	monkeypatch.setenv("RIG_QUSER", str(q))
	return tmp_path


def test_until_forms():
	until = lambda text: rig.parse_until(text, NOON)
	assert until("16:30") == datetime.datetime(2026, 12, 10, 16, 30)
	assert until("2026-12-10 17:00") == datetime.datetime(2026, 12, 10, 17, 0)
	assert until("90m") == NOON + datetime.timedelta(minutes=90)
	assert until("2h") == NOON + datetime.timedelta(hours=2)
	assert until("45s") == NOON + datetime.timedelta(seconds=45)
	for bad in ("11:59", "12:00", "2026-12-09 17:00", "0m", "13h", "2026-12-11 00:01", "soon", "", "25:00"):
		with pytest.raises(ValueError):
			until(bad)  # past, now, longer than 12 h, or not a time: refused, never read as 'any'


def test_an_override_opens_the_hours_only_until_it_ends(root):
	assert "outside the hours" in rig.experiment_blockers(NIGHTS, now=NOON)[0][0]
	rig.write_allow(datetime.datetime(2026, 12, 10, 16, 0), "approved camera test", "any", "tester", NOON)
	assert rig.experiment_blockers(NIGHTS, now=NOON, owner="anyone")[0] == []
	assert rig.experiment_blockers(NIGHTS, now=datetime.datetime(2026, 12, 10, 15, 59))[0] == []
	assert (root / "ALLOW").exists()
	why = rig.experiment_blockers(NIGHTS, now=datetime.datetime(2026, 12, 10, 16, 0))[0]
	assert why and "outside the hours" in why[0]
	assert not (root / "ALLOW").exists()  # ended: removed, as an ended PAUSE is


def test_an_override_for_one_owner_is_for_that_owner_only(root):
	rig.write_allow(datetime.datetime(2026, 12, 10, 16, 0), "approved", "nxt-session", "tester", NOON)
	assert rig.experiment_blockers(NIGHTS, now=NOON, owner="nxt-session")[0] == []
	why = rig.experiment_blockers(NIGHTS, now=NOON, owner="someone-else")[0]
	assert why and "outside the hours" in why[0] and "the override is for nxt-session" in why[0]


def test_pause_idle_and_ephys_still_win_over_an_override(root, monkeypatch):
	rig.write_allow(datetime.datetime(2026, 12, 10, 16, 0), "approved", "any", "tester", NOON)
	rig.write_pause(NIGHTS, "keyboard or mouse input", NOON)
	assert ["tests are paused" in w for w in rig.experiment_blockers(NIGHTS, now=NOON)[0]] == [True]
	(root / "PAUSE").unlink()
	(root / "quser.txt").write_text(QUSER.format(idle="3"))
	assert ["someone may be using it" in w for w in rig.experiment_blockers(NIGHTS, now=NOON)[0]] == [True]
	(root / "quser.txt").write_text(QUSER.format(idle="20"))
	monkeypatch.setattr(rig, "ephys_programs", lambda: [(4242, "SpikeGLX.exe")])
	assert ["ephys acquisition" in w for w in rig.experiment_blockers(NIGHTS, now=NOON)[0]] == [True]


def test_an_unreadable_override_opens_nothing(root):
	(root / "ALLOW").write_text("until=whenever; reason=?\n")
	assert "outside the hours" in rig.experiment_blockers(NIGHTS, now=NOON)[0][0]
	(root / "ALLOW").write_text("garbage\n")
	assert "outside the hours" in rig.experiment_blockers(NIGHTS, now=NOON)[0][0]


# Whole runs

def closed_hours():
	"""experiment.json's hours, two hours from now for 30 minutes: closed now, whenever the tests run."""
	h = (datetime.datetime.now().hour + 2) % 24
	return "%02d:00-%02d:30" % (h, h)


@pytest.fixture
def run(tmp_path):
	root = tmp_path / "root"
	root.mkdir()
	(root / "experiment.json").write_text(json.dumps({"hours": closed_hours(), "banner": False, "session_every": 0.3}))
	q = tmp_path / "quser.txt"
	q.write_text(QUSER.format(idle="20"))
	env = dict(os.environ, RIG_ROOT=str(root), RIG_LOCK="file", RIG_PERIOD="0.5", RIG_CPU="1000",
		RIG_IO="100000", RIG_QUSER=str(q))
	for k in ("RIG_JOB", "RIG_EXTRA", "RIG_OWNER"):
		env.pop(k, None)

	class Run:
		def popen(self, *args):
			return subprocess.Popen([sys.executable, RIG] + list(args), env=env, cwd=str(tmp_path),
				stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

		def __call__(self, *args):
			return subprocess.run([sys.executable, RIG] + list(args), env=env, cwd=str(tmp_path),
				capture_output=True, text=True, timeout=60)

		def until_held(self, p):
			out = []
			for line in p.stdout:
				out.append(line)
				if " rig held by " in line:
					return out
			raise AssertionError("".join(out))

		def log(self, tag):
			return (tmp_path / (tag + ".rig.log")).read_text()

	r = Run()
	r.root, r.quser, r.tmp = root, q, tmp_path
	return r


def job_writing_its_pid(path):
	return [sys.executable, "-c", "import os, sys, time; open(sys.argv[1], 'w').write(str(os.getpid())); time.sleep(60)", str(path)]


def wait_for(path, timeout=20):
	t0 = time.monotonic()
	while time.monotonic() - t0 < timeout:
		if path.exists() and path.read_text().strip():
			return int(path.read_text())
		time.sleep(0.1)
	raise AssertionError("%s never written" % path)


def kill(pid):
	if os.name == "nt":
		subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
	else:
		try:
			os.kill(pid, signal.SIGKILL)
		except ProcessLookupError:
			pass


@runs
def test_an_override_lapses_even_when_its_run_is_killed_mid_run(run):
	# The case that left a machine's hours open on 2026-12-10: the job was killed mid-run, so the
	# script's finally never put experiment.json's hours back. An override needs no one to end it
	r = run("allow", "--until", "8s", "--reason", "owner-approved daytime test", "--owner", "tester")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "until" in r.stdout
	pidfile = run.tmp / "job.pid"
	p = run.popen("run", "tester", "killed", "--", *job_writing_its_pid(pidfile))
	run.until_held(p)
	job = wait_for(pidfile)
	assert "daytime override until" in run.log("killed") and "owner-approved daytime test" in run.log("killed")
	p.kill()  # SIGKILL: rig.py's own finally doesn't run either
	p.wait()
	kill(job)
	assert (run.root / "ALLOW").exists()  # nobody tidied up
	time.sleep(9)
	r = run("run", "tester", "after", "--", sys.executable, "-c", "pass")
	assert r.returncode == 75 and "outside the hours" in r.stdout, r.stdout + r.stderr
	assert not (run.tmp / "after.rig.log").exists()
	assert not (run.root / "ALLOW").exists()
	assert json.loads((run.root / "experiment.json").read_text())["hours"] == closed_hours()  # never touched


@runs
def test_a_run_under_an_override_logs_it_and_runs_clean(run):
	r = run("run", "tester", "before", "--", sys.executable, "-c", "pass")
	assert r.returncode == 75 and "outside the hours" in r.stdout, r.stdout + r.stderr
	r = run("allow", "--until", "10m", "--reason", "approved NXT box check", "--for", "tester", "--owner", "planner")
	assert r.returncode == 0, r.stdout + r.stderr
	r = run("status")
	assert "daytime override until" in r.stdout and "approved NXT box check" in r.stdout, r.stdout
	r = run("run", "other", "not-theirs", "--", sys.executable, "-c", "pass")
	assert r.returncode == 75 and "the override is for tester" in r.stdout, r.stdout + r.stderr
	r = run("run", "tester", "ok", "--", sys.executable, "-c", "pass")
	assert r.returncode == 0, r.stdout + r.stderr
	log = run.log("ok")
	assert "daytime override until" in log and "approved NXT box check" in log and "by planner" in log, log
	assert log.strip().splitlines()[-1].split(" ", 1)[1].startswith("RIG_CLEAN"), log
	assert (run.root / "ALLOW").exists()  # a clean run leaves it for the next one in the window
	r = run("allow", "--end", "--for", "tester")  # its own override: a bare --end is the one for any owner
	assert r.returncode == 0 and not (run.root / "ALLOW").exists(), r.stdout + r.stderr
	r = run("run", "tester", "ended", "--", sys.executable, "-c", "pass")
	assert r.returncode == 75 and "outside the hours" in r.stdout, r.stdout + r.stderr


@runs
def test_a_stop_ends_the_override_and_pauses(run):
	assert run("allow", "--until", "10m", "--reason", "approved").returncode == 0
	p = run.popen("run", "tester", "stopped", "--", sys.executable, "-c", "import time; time.sleep(60)")
	run.until_held(p)
	run.quser.write_text(QUSER.format(idle="."))  # input in the session, as at 3:58 PM
	out, _ = p.communicate(timeout=60)
	assert p.returncode == 75, out
	log = run.log("stopped")
	assert "daytime override ended by the stop" in log, log
	assert not (run.root / "ALLOW").exists()
	assert "keyboard or mouse input" in (run.root / "PAUSE").read_text()


@runs
def test_allow_is_refused_where_it_means_nothing_or_too_long(run):
	r = run("allow", "--until", "13h", "--reason", "all day")
	assert r.returncode == 2 and "12 h" in r.stdout + r.stderr, r.stdout + r.stderr
	r = run("allow", "--until", "10m")
	assert r.returncode == 2, r.stdout + r.stderr  # a reason is needed
	assert not (run.root / "ALLOW").exists()
	(run.root / "experiment.json").unlink()
	r = run("allow", "--until", "10m", "--reason", "x")
	assert r.returncode == 2 and "not an experiment machine" in r.stdout + r.stderr, r.stdout + r.stderr
	assert not (run.root / "ALLOW").exists()


# One override per owner (--for). On 2026-12-10 two sessions each had the owner's OK for a daytime run on the same
# experiment PC: the second's rig.py allow replaced the first's override, and its allow --end removed it, 40
# minutes early. Each override is now its own line in ALLOW, and allow and allow --end touch only their own

def test_overrides_for_two_owners_both_hold(root):
	rig.write_allow(datetime.datetime(2026, 12, 10, 17, 30), "campy check", "campy-aim", "planner", NOON)
	rig.write_allow(datetime.datetime(2026, 12, 10, 12, 15), "install check", "install-check", "installer", NOON)
	assert rig.experiment_blockers(NIGHTS, now=NOON, owner="campy-aim")[0] == []
	assert rig.experiment_blockers(NIGHTS, now=NOON, owner="install-check")[0] == []
	why = rig.experiment_blockers(NIGHTS, now=NOON, owner="someone-else")[0]
	assert why and "outside the hours" in why[0] and "campy-aim" in why[0] and "install-check" in why[0]
	# One lapses; the other holds, and stays in the file
	later = datetime.datetime(2026, 12, 10, 12, 20)
	assert rig.experiment_blockers(NIGHTS, now=later, owner="campy-aim")[0] == []
	assert "outside the hours" in rig.experiment_blockers(NIGHTS, now=later, owner="install-check")[0][0]
	assert [o["for"] for o in rig.read_allow(later)] == ["campy-aim"]
	# The same owner's allow renews its own override, not a second one
	rig.write_allow(datetime.datetime(2026, 12, 10, 16, 0), "shorter", "campy-aim", "planner", later)
	assert [(o["for"], o["until"]) for o in rig.read_allow(later)] == [("campy-aim", "2026-12-10 16:00:00")]


@runs
def test_one_sessions_allow_end_leaves_anothers_override(run):
	# Today's sequence: campy-aim's override, then an install check's own override, run and allow --end
	r = run("allow", "--until", "40m", "--reason", "campy dev check", "--for", "campy-aim", "--owner", "campy-aim")
	assert r.returncode == 0, r.stdout + r.stderr
	r = run("allow", "--until", "15m", "--reason", "install check", "--for", "install-check", "--owner", "installer")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "campy-aim" in run("status").stdout and "install-check" in run("status").stdout
	r = run("run", "install-check", "check", "--", sys.executable, "-c", "pass")
	assert r.returncode == 0, r.stdout + r.stderr
	r = run("allow", "--end", "--for", "install-check")
	assert r.returncode == 0 and "install-check" in r.stdout, r.stdout + r.stderr
	assert "campy-aim" in r.stdout  # it says whose override still holds
	r = run("run", "campy-aim", "rigcheck", "--", sys.executable, "-c", "pass")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "under the daytime override until" in run.log("rigcheck") and "campy dev check" in run.log("rigcheck")
	r = run("run", "install-check", "again", "--", sys.executable, "-c", "pass")
	assert r.returncode == 75 and "outside the hours" in r.stdout, r.stdout + r.stderr
	r = run("allow", "--end", "--all")
	assert r.returncode == 0 and not (run.root / "ALLOW").exists(), r.stdout + r.stderr


@runs
def test_a_stop_ends_every_override(run):
	assert run("allow", "--until", "10m", "--reason", "a", "--for", "tester").returncode == 0
	assert run("allow", "--until", "10m", "--reason", "b", "--for", "other").returncode == 0
	p = run.popen("run", "tester", "stopped2", "--", sys.executable, "-c", "import time; time.sleep(60)")
	run.until_held(p)
	run.quser.write_text(QUSER.format(idle="."))
	out, _ = p.communicate(timeout=60)
	assert p.returncode == 75, out
	log = run.log("stopped2")
	assert log.count("daytime override ended by the stop") == 2, log
	assert not (run.root / "ALLOW").exists()
