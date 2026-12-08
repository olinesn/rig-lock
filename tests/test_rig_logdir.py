"""--log-dir names a folder that doesn't exist yet: rig.py makes it (parents too), for run and hold.

Seen on a GMKtec EVO-X2 (2026-12-08): `rig.py run --log-dir <new folder>` died with FileNotFoundError on
its first log line, before the job started. A folder that can't be made ends the run with one plain line.
"""

import os, subprocess, sys

import pytest

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rig.py")

pytestmark = pytest.mark.alone


@pytest.fixture
def env(tmp_path):
	e = dict(os.environ, RIG_ROOT=str(tmp_path / "root"), RIG_PERIOD="0.3", RIG_CPU="1000", RIG_IO="100000")
	for name in ("RIG_JOB", "RIG_TAG", "RIG_LOGDIR", "RIG_STRICT"):
		e.pop(name, None)
	os.makedirs(e["RIG_ROOT"])
	return e


def rig(env, cwd, *a):
	return subprocess.run([sys.executable, RIG] + list(a), env=env, cwd=str(cwd), capture_output=True, text=True, timeout=60)


def test_run_makes_a_log_dir_that_does_not_exist(tmp_path, env):
	logs = tmp_path / "new" / "deeper"
	r = rig(env, tmp_path, "run", "--log-dir", str(logs), "me", "t1", "--", sys.executable, "-c", "pass")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "Traceback" not in r.stderr
	assert "RIG_" in (logs / "t1.rig.log").read_text()


@pytest.mark.skipif(sys.platform == "win32", reason="hold is Linux and macOS; Windows uses rig_hold.ps1")
def test_hold_makes_a_log_dir_that_does_not_exist(tmp_path, env):
	logs = tmp_path / "new" / "holds"
	sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(3)"])
	try:
		r = rig(env, tmp_path, "hold", "--log-dir", str(logs), "me", "t2", str(sleeper.pid))
	finally:
		sleeper.kill()
		sleeper.wait()
	assert "Traceback" not in r.stderr, r.stderr
	assert (logs / "t2.rig.log").exists(), r.stdout + r.stderr


def test_a_log_dir_that_cannot_be_made_is_one_plain_line(tmp_path, env):
	blocker = tmp_path / "afile"
	blocker.write_text("x")
	r = rig(env, tmp_path, "run", "--log-dir", str(blocker / "sub"), "me", "t3", "--", sys.executable, "-c", "pass")
	assert r.returncode != 0
	assert "Traceback" not in r.stderr
	assert "--log-dir" in r.stderr and len(r.stderr.strip().splitlines()) == 1


@pytest.mark.skipif(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0), reason="needs a user the mode applies to")
def test_a_log_dir_that_is_not_writable_is_one_plain_line(tmp_path, env):
	logs = tmp_path / "readonly"
	logs.mkdir()
	logs.chmod(0o555)
	try:
		r = rig(env, tmp_path, "run", "--log-dir", str(logs), "me", "t4", "--", sys.executable, "-c", "pass")
	finally:
		logs.chmod(0o755)
	assert r.returncode != 0
	assert "Traceback" not in r.stderr
	assert "--log-dir" in r.stderr and len(r.stderr.strip().splitlines()) == 1
