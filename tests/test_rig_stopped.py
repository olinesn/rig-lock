"""A run that is stopped ends all of its job: the programs the job started in sessions of their own too, which a signal
to the job's process group doesn't reach. On 28 December 2026 one was still at work on an Ubuntu VM after its run had
ended RIG_ABORTED and the rig was free. A job that ends by itself may leave programs running, as before.
"""

import os, re, shutil, signal, subprocess, sys, time

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # this repository: the lock files are at its top
RIG = os.path.join(LOCK_DIR, "rig.py")
sys.path.insert(0, LOCK_DIR)
import rig as riglib  # noqa: E402
from test_rig import busy, last, rig, runs, until  # noqa: E402, F401 (rig: the fixture)

# rig.py looks at every process on the machine (conftest.py, 'alone')
pytestmark = pytest.mark.alone

WINDOWS = sys.platform == "win32"
procs = pytest.mark.skipif(not sys.platform.startswith(("linux", "darwin")), reason="rig.py reads /proc, or ps and libproc on macOS")

# A job that starts a program in a session of its own (on Windows: detached), writes its pid to argv[1], and goes on for
# argv[2] s. The program sleeps; with argv[3] it ignores SIGTERM, and says when it does by making that file
DETACHES = r'''
import os, subprocess, sys, time
pids, seconds, deaf = sys.argv[1], float(sys.argv[2]), sys.argv[3:]
code = "import time; time.sleep(120)"
if deaf:
	code = "import signal, sys; signal.signal(signal.SIGTERM, signal.SIG_IGN); open(sys.argv[1], 'w').close(); " + code
how = {"creationflags": 0x8} if os.name == "nt" else {"start_new_session": True}
p = subprocess.Popen([sys.executable, "-c", code] + deaf, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **how)
with open(pids + ".part", "w") as f:
	f.write(str(p.pid))
os.replace(pids + ".part", pids)
time.sleep(seconds)
'''


@pytest.fixture
def detached(tmp_path):
	"""pid(): the detached program's, once it runs. It is ended after the test, whatever happened."""
	file = tmp_path / "detached"

	def pid():
		until(file.exists)
		return int(file.read_text())
	pid.file = str(file)
	yield pid
	if file.exists() and runs(pid()):
		os.kill(pid(), signal.SIGTERM if WINDOWS else signal.SIGKILL)


@procs
def test_a_stopped_run_ends_programs_in_sessions_of_their_own(rig, detached):
	r = rig.popen(RIG, "run", "tester", "stopped", "--", sys.executable, "-c", DETACHES, detached.file, "60")
	pid = detached()
	until(lambda: "pidstart=" in busy(rig))
	r.terminate()
	assert r.wait(60) == 128 + signal.SIGTERM
	log = rig.log("stopped")
	assert not runs(pid), log
	assert re.search(r"stopped with the job, in a session of its own: %d " % pid, log), log
	assert last(log).startswith("RIG_ABORTED by SIGTERM"), log


@procs
def test_a_job_that_ends_by_itself_may_leave_programs_running(rig, detached):
	r = rig("run", "tester", "leaves", "--", sys.executable, "-c", DETACHES, detached.file, "0.5")
	assert r.returncode == 0 and last(rig.log("leaves")).startswith("RIG_CLEAN"), r.stdout + r.stderr
	assert runs(detached())


def start(name, *args):
	return riglib.start_job([sys.executable, "-c", DETACHES] + [str(a) for a in args], dict(os.environ, RIG_JOB=name), print)


@procs
def test_one_that_ignores_the_signal_is_killed_after_the_grace(detached, tmp_path):
	proc = start("deaf-job", detached.file, 60, tmp_path / "deaf")
	until((tmp_path / "deaf").exists)
	t = time.monotonic()
	riglib.stop_job(proc, "SIGTERM", "deaf-job", grace=1.0)
	assert time.monotonic() - t >= 1.0, "it had no time to end by itself"
	assert proc.poll() is not None
	until(lambda: not runs(detached()))


@procs
def test_apples_own_programs_are_ended_too(tmp_path):
	# macOS shows nobody their environment, so no RIG_JOB: they are found by descent, also once what started them has ended
	pids = tmp_path / "pids"
	code = "import subprocess, sys, time; p = subprocess.Popen(['/bin/sh', '-c', 'sleep 60 & echo $! > \"$0\"; wait', sys.argv[1]], start_new_session=True); time.sleep(60)"
	proc = riglib.start_job([sys.executable, "-c", code, str(pids)], dict(os.environ, RIG_JOB="apple-job"), print)
	until(lambda: pids.exists() and pids.read_text().strip())
	inside = int(pids.read_text())
	try:
		told, shared = riglib.stop_job(proc, "SIGTERM", "apple-job", grace=5.0)
		assert not runs(inside) and not shared and inside in [p.pid for p in told]
	finally:
		if runs(inside):
			os.kill(inside, signal.SIGKILL)


@procs
def test_other_programs_are_left_alone(detached, tmp_path):
	# Another run's job, and a program of no run, in sessions of their own as well
	others = [subprocess.Popen(["sleep", "60"], env=dict(os.environ, **env), start_new_session=True)
		for env in ({"RIG_JOB": "another-job"}, {})]
	proc = start("this-job", detached.file, 60)
	pid = detached()
	riglib.stop_job(proc, "SIGTERM", "this-job", grace=5.0)
	assert not runs(pid) and all(p.poll() is None for p in others)


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Podman on Linux")
def test_podmans_conmon_is_left_to_podman(tmp_path):
	# It keeps a container: killed, it would leave the container running with nobody to say when it ends
	conmon = tmp_path / "conmon"
	shutil.copy(shutil.which("sleep"), str(conmon))
	env = dict(os.environ, RIG_JOB="podman-job")
	kept = subprocess.Popen([str(conmon), "60"], env=env, start_new_session=True)
	proc = riglib.start_job(["sleep", "60"], env, print)
	riglib.stop_job(proc, "SIGTERM", "podman-job", grace=2.0)
	assert proc.poll() is not None and kept.poll() is None


@procs
@pytest.mark.parametrize("name", ["tmux", "ssh: /tmp/cm-1234 [mux]"])
def test_what_other_sessions_share_is_left_running(rig, tmp_path, name):
	# A tmux server a job started passes the job's RIG_JOB on to every window opened later, by anyone. Here a shell of that
	# name, with a program in it, both in a session of their own
	pids = tmp_path / "pids"
	code = "import subprocess, sys, time; subprocess.Popen([sys.argv[1], '-c', 'sleep 60 & echo $$ $! > \"%s.part\"; mv \"%s.part\" \"%s\"; wait'], " \
		"executable='/bin/sh', start_new_session=True); time.sleep(60)" % (pids, pids, pids)
	r = rig.popen(RIG, "run", "tester", "shared", "--", sys.executable, "-c", code, name)
	until(lambda: pids.exists() and "pidstart=" in busy(rig))
	server, inside = map(int, pids.read_text().split())
	try:
		r.terminate()
		assert r.wait(60) == 128 + signal.SIGTERM
		log = rig.log("shared")
		assert runs(server) and runs(inside), log
		assert "not stopped with the job, as others may use it: %d " % server in log, log
	finally:
		for pid in (inside, server):
			if runs(pid):
				os.kill(pid, signal.SIGKILL)


def test_a_stop_at_an_experiment_machine_ends_them_too(detached):
	proc = start("experiment-job", detached.file, 60)
	pid = detached()
	riglib.end_job(proc, "experiment-job")
	try:
		proc.wait(10)
		until(lambda: not runs(pid))
	finally:
		close("experiment-job")


@pytest.mark.skipif(not WINDOWS, reason="Windows' job objects")
def test_windows_ends_what_is_left_when_the_jobs_first_program_has_ended(detached):
	# Ctrl-C ends the first program at once; what it had started detached never hears of it
	proc = start("windows-job", detached.file, 0)
	pid = detached()
	proc.wait(30)
	assert runs(pid)
	riglib.stop_job(proc, "SIGINT", "windows-job", grace=1.0)
	try:
		until(lambda: not runs(pid))
	finally:
		close("windows-job")


def close(name):
	if name in riglib.JOBS:
		riglib.JOBS.pop(name).close()
