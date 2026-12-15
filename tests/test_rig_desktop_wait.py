"""scripts/rig-desktop-wait.sh: wait over ssh for one rig_desktop.ps1 run's done file, and exit with its exit code.

ssh is a stand-in on PATH that runs the remote command `type "<path>"` here, as cat."""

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
	path.write_text("run=20261215-231502-a3f9\r\ntag=t\r\nexit=%s\r\nverdict=RIG_CLEAN\r\n" % code)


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
	assert r.returncode == 124 and "no " in r.stderr, r.stdout + r.stderr


def test_an_exit_code_outside_0_to_255(wait, tmp_path):
	d = tmp_path / "t.20261215-231502-a3f9.done"
	done(d, -1073741510)  # a Windows program ended by Ctrl+C
	assert wait("labpc", d).returncode == 1


@pytest.mark.parametrize("args", [[], ["labpc"], ["labpc", "C:\\x\\t.log"], ["labpc", "C:\\x\\t.done", "soon"],
	["labpc", "C:\\x\\t.done", "5", "more"]])
def test_wrong_arguments(wait, args):
	assert wait(*args).returncode == 2
