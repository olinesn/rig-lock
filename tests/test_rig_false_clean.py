"""rig.py must not call a run clean when something it couldn't see, or didn't look at, was beside it.

Six ways a run could end RIG_CLEAN all the same, each found on a real machine or in the code on 28 December 2026:
programs too short-lived to be seen at two looks, a job that ends before the first look, an NVIDIA card on Linux,
an nvidia-smi that fails, what an earlier run wrote and Linux puts on the disk later, and small programs a job
leaves running. The whole runs use real programs; what decides on made-up looks runs on any OS.
"""

import os, re, signal, subprocess, sys, time, types

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # this repository: the lock files are at its top
RIG = os.path.join(LOCK_DIR, "rig.py")
sys.path.insert(0, LOCK_DIR)
import rig as riglib  # noqa: E402
from test_rig import HOLD_OPEN, last, rig  # noqa: E402, F401 (rig: the fixture)

# rig.py looks at the whole machine (every process on it, its CPU and disk load): these tests run with no
# other test beside them (conftest.py, 'alone')
pytestmark = pytest.mark.alone

LINUX, WINDOWS = sys.platform.startswith("linux"), sys.platform == "win32"
linux = pytest.mark.skipif(not LINUX, reason="Linux's /proc")
windows = pytest.mark.skipif(not WINDOWS, reason="Windows' own CPU count and job objects")
procs = pytest.mark.skipif(not sys.platform.startswith(("linux", "darwin")), reason="rig.py reads /proc, or ps and libproc on macOS")

# How many shells start short programs outside a run, against which limit. A Mac somebody uses is seldom under a core or
# two (a browser, the security agent), so there it takes more of them; elsewhere one does, against 0.4 cores
CORES = os.cpu_count() or 1
SHELLS, LIMIT = (1, "0.4") if sys.platform != "darwin" else (6, "3") if CORES >= 8 else (CORES, str(CORES / 2))

# A shell that starts one short program after another, each a small part of a second of pure CPU, until a file is gone
SHORT = 'while [ -e "$0" ]; do sh -c \'i=0; while [ $i -lt 15000 ]; do i=$((i+1)); done\'; done'


def program(rig, cmd):
	"""Start a program that isn't Python, outside any run."""
	return subprocess.Popen(cmd, env=rig.env)


def until(check, timeout=30, what=""):
	t0 = time.monotonic()
	while not check():
		assert time.monotonic() - t0 < timeout, "timed out waiting for " + what
		time.sleep(0.02)


def fake(pid, cmd="other", ppid=1, start=None, cpu=0.0, io=0, kids=None, job=None, kinds=()):
	p = riglib.Proc()
	p.pid, p.ppid, p.sid, p.start, p.cpu, p.io = pid, ppid, None, start if start is not None else pid, cpu, io
	p.kinds, p.cmd, p.job, p.user = set(kinds), cmd, job, None
	if kids is not None:
		p.kids = kids
	return p


def args(**kw):
	a = dict(cpu=2.0, io=50.0, load_looks=2, load_share=0.2, strict=False, no_wait=False, allow=None)
	a.update(kw)
	return types.SimpleNamespace(**a)


# Programs too short-lived to be seen at two looks

@procs
def test_short_programs_one_after_another_outside_the_job_are_load(rig, tmp_path):
	# Each ends before the next look, so none is seen twice; those of one shell use most of a core together
	go, started = tmp_path / "go", tmp_path / "started"
	go.write_text("")
	r = rig.popen(RIG, "run", "--cpu", LIMIT, "tester", "short", "--", "sh", "-c", 'touch "$0"; sleep 4', str(started))
	until(started.exists, what="the job")
	others = [program(rig, ["sh", "-c", SHORT, str(go)]) for _ in range(SHELLS)]
	assert r.wait(60) == 0
	go.unlink()
	for other in others:
		other.wait()
	log = rig.log("short")
	assert last(log).startswith("RIG_CONTAMINATED") and re.search(r"\bload [1-9]", last(log)), log
	assert "by programs it started, which have ended" in log, log


@procs
def test_the_jobs_own_short_programs_are_not_load(rig, tmp_path):
	# Two watchers at the same moments, one whose job the programs are and one without a job: whatever else the machine
	# does, both see it, so it can't decide this (a Mac somebody uses is never under half a core)
	go = tmp_path / "go"
	go.write_text("")
	job = program(rig, ["sh", "-c", SHORT, str(go)])
	watchers = riglib.Watch(root_pid=job.pid), riglib.Watch()
	for w in watchers:
		w.me = set()  # what descends from the watching process is never outside, and here that is this test
		w.sample()
	time.sleep(2)
	own, outside = [sum(c for c, _, p in w.sample()[1][2] if str(go) in riglib.cmdline(p)) for w in watchers]
	go.unlink()
	job.wait()
	assert outside > 0.4 and own == 0, (own, outside)


@pytest.fixture
def looks(monkeypatch):
	"""Looks a second apart at made-up processes: look(p, ...) gives the load outside the job there. used: what the whole
	machine used since the look before, in CPU s; without it, that isn't known."""
	clock = iter(range(1000))
	state = {"used": None, "times": (0.0, 0.0, 0.0, 4)}
	monkeypatch.setattr(riglib, "scan", lambda own=(), gpus=False: {p.pid: p for p in state["now"]})
	monkeypatch.setattr(riglib, "disk_bytes", lambda: None)
	monkeypatch.setattr(riglib, "cmdline", lambda p: p.cmd)
	monkeypatch.setattr(riglib.time, "perf_counter", lambda: float(next(clock)))
	monkeypatch.setattr(riglib.Watch, "windows_cpu", lambda self: None, raising=False)
	monkeypatch.setattr(riglib, "cpu_times", lambda: state["times"], raising=False)

	def start(**kw):
		w = riglib.Watch(**kw)

		def look(*found, used=None):
			state["now"] = [fake(os.getpid(), "rig.py", ppid=0, start=0)] + list(found)
			before = state["times"]
			if used is None:
				state["times"] = None
				load = w.sample()[1]
				state["times"] = before
				return load
			# four CPUs: they have worked for used of the second's 4 CPU s. The look's own two counts are at the same moment
			state["times"] = before[0] + 1.0, before[1] + used, before[2] + 4.0 - used, 4
			return w.sample()[1]
		look.watch = w
		return look
	return start


def shell(kids):
	return fake(600, "bash", kids=kids)


def test_an_ended_program_counts_once(looks):
	look = looks()
	look(shell(0.0), fake(601, "long", ppid=600, cpu=100.0))
	assert round(look(shell(0.0), fake(601, "long", ppid=600, cpu=101.0)).cpu, 2) == 1.0
	# It ends 0.5 s later: its shell's count of ended children takes all of its 101.5 s, and 101 of them were counted
	assert round(look(shell(101.5)).cpu, 2) == 0.5
	assert round(look(shell(101.5)).cpu, 2) == 0.0
	# One the shell waits for only later (a zombie meanwhile) is taken off then
	look(shell(101.5), fake(602, "long", ppid=600, start=700, cpu=50.0))
	assert round(look(shell(101.5)).cpu, 2) == 0.0
	assert round(look(shell(151.7)).cpu, 2) == 0.2
	# And one that started and ended between two looks was never counted: all of it is
	assert round(look(shell(155.7)).cpu, 2) == 4.0


@linux
def test_a_program_that_a_look_missed_as_it_ended_is_not_load_now(looks):
	# The run before this one hands over the rig and ends as this run's first look is taken: not in that look any more, and
	# not in init's count of ended children yet. A look later init has all it ever used, its hours of tests too: on a lab
	# machine that was read as 4462.5 cores
	def init(kids):
		return fake(1, "init", ppid=0, start=1, kids=kids)
	look = looks()
	look(init(100.0), shell(0.0), used=0.2)
	load = look(init(9025.0), shell(0.0), used=0.2)
	assert 0.2 <= round(load.cpu, 2) <= 0.3 and "1 0.3 cores" in riglib.load_text(load)  # what the machine used, at most
	assert round(look(init(9025.0), shell(0.0), used=0.2).cpu, 2) == 0.0
	# Beside it, a shell's short programs, which did run then: they stay, and what is too much goes from the largest
	load = look(init(18000.0), shell(1.5), used=2.0)
	assert [(p.pid, round(c, 1)) for c, _, p in load.top] == [(600, 1.5), (1, 0.8)] and round(load.cpu, 1) == 2.3


@linux
def test_a_leftover_with_nothing_left_of_its_load_is_not_at_work(looks):
	# A program of an earlier run's job, still there, that collects one a look missed: at work only as far as the machine was
	def leftover(kids):
		return fake(800, "server", kids=kids, job="earlier-1")
	look = looks(job="job-1")
	look(leftover(0.0), shell(0.0), used=0.0)
	load = look(leftover(500.0), shell(1.0), used=0.8)
	assert [p.pid for _, _, p in load.top] == [600] and look.watch.others == {}
	look(leftover(503.0), shell(1.0), used=3.5)
	assert [(p.pid, round(c, 1)) for p, c in look.watch.others.values()] == [(800, 3.0)]


@linux
def test_what_ended_programs_really_used_is_load(looks):
	look = looks()
	look(shell(0.0), used=0.0)
	assert round(look(shell(3.0), used=3.1).cpu, 2) == 3.0
	# One that used its CPU before a look, and that its shell collects after it, when the machine rests
	assert round(look(shell(3.0), used=2.5).cpu, 2) == 0.0
	assert round(look(shell(5.4), used=0.0).cpu, 2) == 2.4
	# A program still there is no matter of this: it counts as it did
	look(shell(5.4), fake(700, "busy", cpu=10.0), used=0.0)
	assert round(look(shell(5.4), fake(700, "busy", cpu=12.0), used=0.0).cpu, 2) == 2.0


@linux
def test_the_machines_cpu_count(tmp_path):
	stat = tmp_path / "stat"
	stat.write_text("cpu  100 20 30 5000 50 1 2 3 40 0\ncpu0 50 10 15 2500 25 1 1 2 20 0\ncpu1 50 10 15 2500 25 0 1 1 20 0\nintr 1 2\n")
	hz = riglib.HZ
	assert riglib.cpu_times(str(stat))[1:] == (pytest.approx(156 / hz), pytest.approx(5050 / hz), 2)
	assert riglib.cpu_times(str(tmp_path / "none")) is None
	# What the CPUs worked, or all they had less what they idled: the larger one
	assert riglib.cpu_used((10.0, 5.0, 100.0, 4), (12.0, 6.0, 107.5, 4)) == 1.0
	assert riglib.cpu_used((10.0, 5.0, 100.0, 4), (12.0, 6.0, 105.0, 4)) == 3.0
	# And on this machine: a program that keeps a core busy shows
	before, t = riglib.cpu_times(), time.monotonic()
	while time.monotonic() - t < 1:
		pass
	assert riglib.cpu_used(before, riglib.cpu_times()) > 0.8


@linux
def test_a_real_program_a_look_missed_as_it_ended_is_not_load_now(tmp_path):
	# Four programs that used a second of CPU each have ended, and their parent collects them only after the first look
	ended, collect = tmp_path / "ended", tmp_path / "collect"
	code = """if 1:
		import os, sys, time
		kids = []
		for _ in range(4):
			pid = os.fork()
			if not pid:
				while time.process_time() < 1.0: pass
				os._exit(0)
			kids.append(pid)
		while any(open("/proc/%d/stat" % k).read().rsplit(")", 1)[1].split()[0] != "Z" for k in kids): time.sleep(0.02)
		open(sys.argv[1], "w").close()
		while not os.path.exists(sys.argv[2]): time.sleep(0.01)
		for k in kids: os.waitpid(k, 0)
		time.sleep(30)"""
	parent = subprocess.Popen([sys.executable, "-c", code, str(ended), str(collect)])
	try:
		until(ended.exists, what="the programs to end")
		w = riglib.Watch()
		w.me = set()
		w.sample()
		collect.write_text("")
		time.sleep(0.5)
		load = w.sample()[1]
	finally:
		parent.kill()
		parent.wait()
	# 4 CPU s in half a second would be 8 cores; the machine did next to nothing then
	assert sum(c for c, _, p in load.top if p.pid == parent.pid) < 2.0, riglib.load_text(load, 6)


def test_a_program_whose_parent_ended_too_does_not_count_twice(looks):
	# Its use goes to an ancestor that is still there, or to init, which adopted it: neither did that work now
	look = looks()

	def init(kids):
		return fake(1, "init", ppid=0, start=1, kids=kids)
	look(init(5.0), shell(0.0), fake(601, "make", ppid=600, kids=0.0), fake(602, "cc", ppid=601, cpu=40.0, kids=0.0))
	assert round(look(init(45.0), shell(0.0)).cpu, 2) == 0.0
	assert round(look(init(45.0), shell(0.0)).cpu, 2) == 0.0


def test_a_program_that_started_since_the_last_look_counts_in_full(looks):
	look = looks()
	look(fake(600, "bash"))
	assert round(look(fake(600, "bash"), fake(700, "new", cpu=0.8)).cpu, 2) == 0.8
	# But one only missed at the last look, there for days, does not bring all it ever used
	assert round(look(fake(600, "bash"), fake(700, "new", cpu=0.8), fake(300, "old", cpu=9000.0)).cpu, 2) == 0.0


def test_a_held_program_that_ends_is_no_load_of_its_shell(looks):
	# rig.py hold: the held pid's shell is outside, and gets the held pid's whole use when that ends
	look = looks(root_pid=601)
	look(shell(0.0), fake(601, "job", ppid=600, cpu=100.0))
	look(shell(0.0), fake(601, "job", ppid=600, cpu=108.0))
	assert round(look(shell(115.0)).cpu, 2) == 0.0


def test_looks_too_close_together_measure_no_load(looks, monkeypatch):
	look, t = looks(), iter([0.0, 0.05, 1.0])
	monkeypatch.setattr(riglib.time, "perf_counter", lambda: next(t))
	look(fake(600))
	assert look(fake(600, cpu=0.02)) is None  # two steps of CPU time in 0.05 s would be 0.4 cores
	assert round(look(fake(600, cpu=0.5)).cpu, 2) == 0.5  # and the next look covers all of it


# A Windows program that starts one short program after another
WINDOWS_SHORT = '@echo off\r\n:again\r\ncmd /c "for /L %%%%j in (1,1,20000) do rem" >nul\r\nif exist "%s" goto again\r\n'


@windows
def test_windows_counts_programs_too_short_lived_to_be_seen(tmp_path):
	# Two watchers at the same moments, one whose job the programs are (its job object counts what has ended in it) and
	# one without a job, for which they are outside: whatever else the machine does, both see it
	go, bat = tmp_path / "go", tmp_path / "short.bat"
	bat.write_text(WINDOWS_SHORT % go)
	go.write_text("")
	proc = riglib.start_job(["cmd", "/c", str(bat)], dict(os.environ, RIG_JOB="short-job"), print)
	try:
		time.sleep(0.5)
		watchers = riglib.Watch(job="short-job", root_pid=proc.pid), riglib.Watch()
		for w in watchers:
			w.sample()
		time.sleep(2)
		own, outside = [w.sample()[1] for w in watchers]
	finally:
		go.unlink()
		proc.wait()
		riglib.JOBS.pop("short-job").close()
	assert outside.cpu > own.cpu + 0.4, (riglib.load_text(own, 6), riglib.load_text(outside, 6))
	assert "programs that ended between two looks" in riglib.load_text(outside, 6)


def test_windows_cpu_count_leaves_interrupts_out(monkeypatch):
	# They belong to no program: with them, a job's own disk and camera traffic would be load outside it
	import struct
	windows_ = pytest.importorskip("rig_windows")
	# Two CPUs, in 1/10,000,000 s: idle, kernel (which holds idle, deferred calls and interrupts), user, deferred, interrupts
	cpus = [(80, 95, 20, 3, 2), (50, 70, 40, 6, 4)]
	monkeypatch.setattr(windows_, "system_information", lambda cls, size: b"".join(
		struct.pack("<5qII", *(int(x * 1e7) for x in cpu), 7, 0) for cpu in cpus) if cls == 8 else None)
	assert windows_.cpu_busy() == (95 - 80 - 5 + 20) + (70 - 50 - 10 + 40)


# A job that ends before the first look, and the last moments of any job

class Looks:
	"""A Watch with made-up looks: [(device users, load)], the last one again and again."""
	background, gpu, containers, off, shared, allowed, pending = None, None, None, (), {}, (), {}
	unseen, others, prev_t = None, {}, None

	def __init__(self, looks):
		self.looks, self.taken, self.desktops = list(looks), 0, {}

	def foreign(self, p):
		return p.kinds

	def sample(self):
		self.prev_t = riglib.time.perf_counter()
		self.taken += 1
		return self.looks[min(self.taken, len(self.looks)) - 1]


@pytest.fixture
def clock(monkeypatch):
	"""Simulated time: [now], which only sleeping moves."""
	now = [100.0]
	monkeypatch.setattr(riglib.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
	monkeypatch.setattr(riglib.time, "monotonic", lambda: now[0])
	monkeypatch.setattr(riglib.time, "perf_counter", lambda: now[0])
	return now


def verdict(w, checks, monkeypatch):
	"""The last line of a run whose job is still there at this many checks."""
	left, lines = [checks], []

	def alive():
		left[0] -= 1
		return left[0] >= 0
	monkeypatch.setattr(riglib, "nvsmi", lambda *a, **k: None)
	lock = types.SimpleNamespace(ours=lambda: True)
	riglib.finish(riglib.watch(w, alive, lines.append, args(), [None], lock), lines.append)
	return lines[-1]


QUIET = riglib.Load(0.1, 0.0, [], None, 0.1, 0.0, [])
BUSY = riglib.Load(6.0, 0.0, [], None, 6.0, 0.0, [])
ON_GPU = [fake(500, kinds=("gpu",))]


@pytest.mark.parametrize("beside, says", [(([], QUIET), "RIG_CLEAN"), ((ON_GPU, QUIET), "gpu 1"), (([], BUSY), "load 1")])
def test_a_job_that_ends_before_the_first_look_is_looked_at(beside, says, clock, monkeypatch):
	w = Looks([([], None), beside])
	line = verdict(w, 0, monkeypatch)
	assert w.taken == 2, "nothing was looked at while the job ran"
	assert line.startswith("RIG_CLEAN" if says == "RIG_CLEAN" else "RIG_CONTAMINATED") and says in line, line


def test_the_last_moments_of_a_job_are_looked_at(clock, monkeypatch):
	# The program on the GPU came after the last look the job was there for
	w = Looks([([], None), ([], QUIET), ([], QUIET), (ON_GPU, QUIET)])
	assert verdict(w, 2, monkeypatch).startswith("RIG_CONTAMINATED (1 sightings: gpu 1")


@procs
def test_the_run_ends_soon_after_its_job(rig):
	# So that the last look is at the job's time, not at up to a whole look after it. Real time, since that is what it is
	# about, but counted from the job's own end, with seconds to spare: it was over 7 s, and is well under 2
	rig.env["RIG_PERIOD"] = "8"
	r = rig("run", "tester", "soon", "--", sys.executable, "-c", "import time; time.sleep(0.5); print(time.time())")
	took = time.time() - float(re.search(r"^(\d+\.\d+)$", r.stdout, re.M).group(1))
	assert r.returncode == 0 and last(rig.log("soon")).startswith("RIG_CLEAN"), r.stdout + r.stderr
	assert took < 5, took


# An NVIDIA card on Linux, and an nvidia-smi that fails

def test_an_nvidia_cards_files_on_linux():
	assert [riglib.device_kind(path, {}) for path in ("/dev/nvidia0", "/dev/nvidia12", "/dev/nvidia-uvm")] == ["gpu"] * 3
	for path in ("/dev/nvidiactl", "/dev/nvidia-modeset", "/dev/nvidia-uvm-tools", "/dev/nvidia-caps/nvidia-cap1"):
		assert riglib.device_kind(path, {}) is None, path


NVSMI = r'''
import os, sys, time
how, pid = open(os.environ["FAKE_SMI"]).read().split()
if how.startswith("exit"):
	print("Unable to determine the device handle for GPU: GPU is lost" if how == "exit15" else "No devices were found")
	sys.exit(int(how[4:]))
if sys.argv[1:] == ["-q", "-d", "PIDS"]:
	print("GPU 00000000:01:00.0\n    Processes")
	if pid != "0":
		print("        Process ID                        : %s\n            Type                          : C" % pid)
elif sys.argv[1:2] == ["--query-gpu=index,uuid,pci.bus_id,name"]:
	print("0, GPU-1, 00000000:01:00.0, Fake RTX")
else:
	sys.exit(6)
'''


@pytest.fixture
def smi(tmp_path):
	"""A fake nvidia-smi on the PATH: set(how, pid) says what it does from now on; env, for rig.py."""
	bin_ = tmp_path / "bin"
	bin_.mkdir()
	if WINDOWS:
		(bin_ / "fake.py").write_text(NVSMI)
		(bin_ / "nvidia-smi.bat").write_text('@"%s" "%s" %%*\r\n' % (sys.executable, bin_ / "fake.py"))
	else:
		(bin_ / "nvidia-smi").write_text("#!%s\n%s" % (sys.executable, NVSMI))
		(bin_ / "nvidia-smi").chmod(0o755)
	does = tmp_path / "smi-does"

	def set_(how, pid=0):
		(tmp_path / "smi-next").write_text("%s %d" % (how, pid))
		os.replace(str(tmp_path / "smi-next"), str(does))
	set_("ok")
	return types.SimpleNamespace(set=set_, env={"PATH": str(bin_) + os.pathsep + os.environ.get("PATH", ""), "FAKE_SMI": str(does)})


@linux
def test_another_users_program_on_an_nvidia_card_is_seen(rig, smi, tmp_path):
	# Its open files are hidden from rig.py (here it has none open), but nvidia-smi names it
	rig.env.update(smi.env)
	started = tmp_path / "started"
	r = rig.popen(RIG, "run", "tester", "cuda", "--", "sh", "-c", 'touch "$0"; sleep 2.5', str(started))
	until(started.exists, what="the job")
	other = program(rig, ["sleep", "30"])
	smi.set("ok", other.pid)
	assert r.wait(60) == 0
	other.kill()
	log = rig.log("cuda")
	assert "FOREIGN %d gpu" % other.pid in log and last(log).startswith("RIG_CONTAMINATED"), log


@linux
def test_a_program_that_only_reads_the_cards_state_is_not_on_it(rig, tmp_path):
	watcher = tmp_path / "nvtop"
	watcher.write_text("#!%s\n%s" % (sys.executable, HOLD_OPEN))
	watcher.chmod(0o755)
	other = program(rig, [str(watcher), rig.gpu, "30"])
	try:
		time.sleep(0.5)
		r = rig("run", "--no-wait", "tester", "watched", "--", "true")
		assert r.returncode == 0 and last(rig.log("watched")).startswith("RIG_CLEAN"), r.stdout + r.stderr
	finally:
		other.kill()


@pytest.mark.skipif(sys.platform == "darwin", reason="on macOS nvidia-smi isn't asked")
@pytest.mark.parametrize("how, says", [("exit15", "RIG_UNSURE"), ("exit6", "RIG_CLEAN"), ("exit9", "RIG_CLEAN")])
def test_an_nvidia_smi_that_fails_is_not_an_unused_gpu(rig, smi, how, says):
	# Exits 6 and 9: there is no NVIDIA GPU here, or no driver for it, so nothing can be using it
	smi.set(how)
	rig.env.update(smi.env, RIG_EXTRA="")
	r = rig("run", "tester", "blind", "--", sys.executable, "-c", "import time; time.sleep(1)")
	log = rig.log("blind")
	assert r.returncode == 0 and last(log).startswith(says), log + r.stdout + r.stderr
	assert ("GPU NOT SEEN" in log and "GPU is lost" in last(log)) == (says == "RIG_UNSURE"), log


def test_one_failed_look_among_many_is_only_noted(clock, monkeypatch):
	class Failing(Looks):
		def __init__(self, looks, *fails):
			super().__init__(looks)
			self.fails = fails

		def sample(self):
			found = super().sample()
			self.unseen = "it gave no answer in 10 s" if self.taken in self.fails else None
			return found
	line = verdict(Failing([([], None), ([], QUIET)], 4), 12, monkeypatch)
	assert line.startswith("RIG_CLEAN (nvidia-smi failed at 1 of 13 looks (it gave no answer in 10 s)"), line
	line = verdict(Failing([([], None), ([], QUIET)], 4, 5), 12, monkeypatch)  # two in a row, as load that lasts
	assert line.startswith("RIG_UNSURE (nvidia-smi failed at 2 of 13 looks") and "isn't known" in line, line
	line = verdict(Failing([([], None), (ON_GPU, QUIET)], 4, 5), 12, monkeypatch)  # what was seen says more
	assert line.startswith("RIG_CONTAMINATED"), line


# What was written before the run, and reaches the disk during it

def test_a_run_waits_for_earlier_writes_to_reach_the_disk(clock, monkeypatch, capsys):
	started = []

	def done():
		return started and clock[0] >= started[0] + 4  # the disk takes 4 s for it, once told to

	def popen(cmd, **kw):
		started.append(clock[0])
		return types.SimpleNamespace(poll=lambda: 0 if done() else None)
	monkeypatch.setattr(riglib, "unwritten", lambda: 0.0 if done() else 3141.0, raising=False)
	monkeypatch.setattr(riglib.subprocess, "Popen", popen)
	w = Looks([([], None), ([], QUIET)])
	riglib.wait_quiet(w, args())
	assert started and clock[0] >= started[0] + 4, "the job would start with 3,141 MB still to be written"
	assert "3141 MB written earlier" in capsys.readouterr().out
	assert w.taken >= 3  # and it looked again afterwards


def test_writes_that_never_end_do_not_hold_a_run_for_ever(clock, monkeypatch, capsys):
	def waits(poll, **kw):
		t = clock[0]
		monkeypatch.setattr(riglib.subprocess, "Popen", lambda cmd, **k: types.SimpleNamespace(poll=poll))
		riglib.wait_quiet(Looks([([], None), ([], QUIET)]), args(**kw))
		return clock[0] - t
	monkeypatch.setattr(riglib, "unwritten", lambda: 900.0, raising=False)
	assert 300 <= waits(lambda: None) < 330 and "not waited for any longer" in capsys.readouterr().out
	assert waits(lambda: 0) < 30  # each sync ends, and somebody has written more
	with pytest.raises(SystemExit) as e:
		waits(lambda: None, no_wait=True)
	assert e.value.code == 75


def dirty(text):
	"""MB yet to be written, from /proc/meminfo."""
	return sum(int(kb) for kb in re.findall(r"^(?:Dirty|Writeback):\s+(\d+) kB", text, re.M)) / 1000


@linux
def test_the_job_starts_with_nothing_big_left_to_write(rig, tmp_path):
	with open(str(tmp_path / "big"), "wb") as f:
		for _ in range(300):
			f.write(b"\0" * 1000000)
	with open("/proc/meminfo") as f:
		before = dirty(f.read())
	if before < 200:
		pytest.skip("this machine puts writes on the disk at once (%.0f MB to go)" % before)
	rig.env["RIG_MEMINFO"] = "/proc/meminfo"
	r = rig("run", "--io", "200", "tester", "after", "--", "sh", "-c", "cat /proc/meminfo > at-start")
	assert r.returncode == 0, r.stdout + r.stderr
	assert dirty((tmp_path / "at-start").read_text()) < 100, r.stdout


# Programs a job leaves running

@procs
def test_a_small_program_left_running_is_named_by_its_run_and_the_next(rig):
	# One core: under the limit of 2, so it changes no verdict, but both logs must say it is there
	spin = "import time; t = time.time() + 60\nwhile time.time() < t: pass"
	job = "import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', %r], start_new_session=True, " \
		"stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).pid)" % spin
	r = rig("run", "tester", "leaves", "--", sys.executable, "-c", job)
	pid = int(re.search(r"^(\d+)$", r.stdout, re.M).group(1))
	try:
		log = rig.log("leaves")
		assert "LEFTOVER still running after the job: %d " % pid in log, log
		assert last(log).startswith("RIG_CLEAN") and "the job left running: " in last(log), log
		assert rig("run", "tester", "next", "--", "sleep", "1.5").returncode == 0
		log = rig.log("next")
		assert "LEFTOVER of another run" in log and "%d " % pid in log, log
		assert last(log).startswith("RIG_CLEAN") and "still at work from another run: " in last(log), log
	finally:
		os.kill(pid, signal.SIGKILL)
