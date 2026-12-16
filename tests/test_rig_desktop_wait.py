"""scripts/rig-desktop-wait.sh: wait over ssh for one rig_desktop.ps1 run's done file, and exit with its exit code.

ssh is a stand-in on PATH that runs the remote command `type "<path>"` here, as cat. The done files are as
rig_desktop.ps1 writes them: a made-up one with its lines, and one a run of rig_desktop.ps1 -Here wrote (with pwsh)."""

import os, shutil, stat, subprocess, sys, threading, time

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WAIT = os.path.join(LOCK_DIR, "scripts", "rig-desktop-wait.sh")
BASH = None if sys.platform == "win32" else shutil.which("bash")
pytestmark = pytest.mark.skipif(not BASH, reason="the waiter is bash, for the Mac (and Linux)")

FAKE_SSH = """#!/bin/bash
cmd="${@: -1}"   # the remote command: type "<path>"
path=${cmd#type \\"}
path=${path%\\"}
cat "$path"
"""


@pytest.fixture
def wait(tmp_path):
	bin_dir = tmp_path / "bin"
	bin_dir.mkdir()
	ssh = bin_dir / "ssh"
	ssh.write_text(FAKE_SSH)
	ssh.chmod(ssh.stat().st_mode | stat.S_IEXEC)
	env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ["PATH"], RIG_WAIT_EVERY="0.2")

	def run(*args, timeout=60):
		return subprocess.run([BASH, WAIT] + [str(a) for a in args], env=env, capture_output=True, text=True, timeout=timeout)
	return run


def done(path, code):
	"""A done file with rig_desktop.ps1's lines, in its order, with Windows line ends."""
	path.write_text("\r\n".join(["run=20261215-231502-a3f9", "tag=t", "exit=%s" % code,
		"why=rig.py run's exit (the script's)", "verdict=RIG_CLEAN", "panel=left as it was",
		"started=2026-12-15 23:15:02", "ended=2026-12-15 23:16:40", "riglog=C:\\tests\\x\\t.rig.log",
		"out=C:\\tests\\x\\t.20261215-231502-a3f9.out"]) + "\r\n")


def test_it_exits_with_the_run_s_exit_code(wait, tmp_path):
	d = tmp_path / "t.20261215-231502-a3f9.done"
	done(d, 3)
	r = wait("labpc", d)
	assert r.returncode == 3, r.stdout + r.stderr
	assert "verdict=RIG_CLEAN" in r.stdout and "\r" not in r.stdout


def test_it_waits_for_the_file_to_appear(wait, tmp_path):
	d = tmp_path / "t.20261215-231502-a3f9.done"
	threading.Timer(1.0, done, (d, 0)).start()
	t0 = time.monotonic()
	r = wait("labpc", d, 1)
	assert r.returncode == 0, r.stdout + r.stderr
	assert time.monotonic() - t0 >= 0.9


def test_no_done_file_in_time(wait, tmp_path):
	r = wait("labpc", tmp_path / "t.20261215-231502-a3f9.done", 0)
	assert r.returncode == 69 and "no " in r.stderr, r.stdout + r.stderr


# rig_desktop.ps1's own exit codes (its header): 0-2, 10-19, 75 refused by rig.py, 124 the run's -TimeLimit
RIG_DESKTOP_CODES = {0, 1, 2, 75, 124} | set(range(10, 20))


def test_a_run_at_its_time_limit_and_no_done_file_exit_apart(wait, tmp_path):
	"""rig_desktop.ps1 ends a run at its -TimeLimit with 124; the waiter giving up must not look like that."""
	d = tmp_path / "t.20261215-231502-a3f9.done"
	done(d, 124)
	ran = wait("labpc", d)
	assert ran.returncode == 124 and "no " not in ran.stderr, ran.stdout + ran.stderr
	gave_up = wait("labpc", tmp_path / "t.20261215-231502-b7c2.done", 0)
	assert gave_up.returncode not in RIG_DESKTOP_CODES, gave_up.returncode


def test_an_exit_code_outside_0_to_255(wait, tmp_path):
	d = tmp_path / "t.20261215-231502-a3f9.done"
	done(d, -1073741510)  # a Windows program ended by Ctrl+C
	assert wait("labpc", d).returncode == 1


@pytest.mark.parametrize("args", [[], ["labpc"], ["labpc", "C:\\x\\t.log"], ["labpc", "C:\\x\\t.done", "soon"],
	["labpc", "C:\\x\\t.done", "5", "more"]])
def test_wrong_arguments(wait, args):
	assert wait(*args).returncode == 2


@pytest.mark.alone
def test_it_reads_the_done_file_rig_desktop_ps1_writes(wait, tmp_path):
	# A run of rig_desktop.ps1 -Here under rig.py, as tests/test_rig_desktop.py has it, whose script exits 3. The done
	# file it leaves is the one the waiter is for: named <tag>.<run>.done, with exit= among run=, why=, verdict=,
	# panel=, started= and ended=
	import test_rig_desktop
	if not test_rig_desktop.PWSH:
		pytest.skip("needs PowerShell (pwsh) to run rig_desktop.ps1")
	(tmp_path / "desk").mkdir()
	desk = test_rig_desktop.Desk(tmp_path / "desk")
	desk.script.write_text("exit 3\n")
	r = desk("-Here", tag="waited")
	assert r.returncode == 3, r.stdout + r.stderr
	run = test_rig_desktop.run_id(r)
	d = desk.jobs / ("waited.%s.done" % run)
	fields = [line.split("=", 1)[0] for line in d.read_text().splitlines()]
	assert fields[:8] == ["run", "tag", "exit", "why", "verdict", "panel", "started", "ended"], fields
	w = wait("labpc", d, 1)
	assert w.returncode == 3, w.stdout + w.stderr
	assert "run=%s" % run in w.stdout and "\nverdict=RIG_" in w.stdout, w.stdout
