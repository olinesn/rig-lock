"""scripts/fleet-install: the scripts that install one commit of the lock on a machine and check it there.

Their arguments: a commit and an owner, the folder named for that commit, and the check's test hours, which
must mean what experiment.json's "hours" mean to rig.py (rig.in_hours). Then, where nothing else holds a rig
lock, a whole install and check into a temporary lock folder.
"""

import datetime, os, shutil, subprocess, sys

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(LOCK_DIR, "scripts", "fleet-install")
WAITER = os.path.join(LOCK_DIR, "scripts", "rig-desktop-wait.sh")
sys.path.insert(0, LOCK_DIR)
import rig as riglib  # noqa: E402

COMMIT = "0123abc"
WINDOWS = sys.platform == "win32"
BASH = None if WINDOWS else shutil.which("bash")
PWSH = shutil.which("powershell") if WINDOWS else shutil.which("pwsh")
needs_bash = pytest.mark.skipif(not BASH, reason="the .sh scripts are for Linux and macOS")
needs_pwsh = pytest.mark.skipif(not PWSH, reason="needs PowerShell (powershell on Windows, pwsh elsewhere)")

# (hours, now): every kind of range rig.py's in_hours knows
HOURS = [("22:00-06:00", "12:00"), ("22:00-06:00", "23:30"), ("22:00-06:00", "05:59"), ("22:00-06:00", "06:00"),
	("22:00-06:00", "22:00"), ("08:00-09:00,18:00-19:00", "18:30"), ("08:00-09:00,18:00-19:00", "12:00"),
	("9:00-17:00", "08:59"), ("any", "03:00")]


def folder(tmp_path, commit=COMMIT):
	"""~/rig-lock-<commit> as the README has it made: the lock's files, the scripts and the desktop runs' waiter."""
	d = tmp_path / "home" / ("rig-lock-" + commit)
	d.mkdir(parents=True)
	for name in riglib.FILES:
		shutil.copy(os.path.join(LOCK_DIR, name), str(d / name))
	for name in os.listdir(SCRIPTS):
		shutil.copy(os.path.join(SCRIPTS, name), str(d / name))
	shutil.copy(WAITER, str(d / "rig-desktop-wait.sh"))
	return d


def env(tmp_path, **kw):
	e = dict(os.environ, RIG_ROOT=str(tmp_path / "root"), RIG_PERIOD="0.3", RIG_CPU="1000", RIG_IO="100000")
	for name in ("RIG_JOB", "RIG_TAG", "RIG_LOGDIR", "RIG_STRICT", "RIG_OWNER", "RIG_CHECK_NOW"):
		e.pop(name, None)
	os.makedirs(e["RIG_ROOT"], exist_ok=True)
	e.update(kw)
	return e


def sh(script, *a, env):
	return subprocess.run([BASH, str(script)] + list(a), env=env, capture_output=True, text=True, timeout=120)


def ps(script, *a, env):
	return subprocess.run([PWSH, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)] + list(a), env=env,
		capture_output=True, text=True, timeout=120)


def inside(hours, now):
	h, m = now.split(":")
	return riglib.in_hours(hours, datetime.datetime(2026, 12, 9, int(h), int(m)))


# Arguments: wrong ones exit 2 and change nothing

WRONG_INSTALL = [(), (COMMIT,), (COMMIT, ""), ("2830157XYZ", "me"), ("ABCDEF0", "me"), ("abc", "me"), (COMMIT, "me", "more")]
WRONG_CHECK = [(), ("not-a-commit",), (COMMIT, "--hours"), (COMMIT, "--hours", "25:00-06:00"),
	(COMMIT, "--hours", "22-06"), (COMMIT, "--later")]
# PowerShell itself answers a -Hours with no value (exit 1), and binds a second word to -Hours
WRONG_CHECK_PS = [(), ("not-a-commit",), (COMMIT, "-Hours", "25:00-06:00"), (COMMIT, "-Hours", "22-06"),
	(COMMIT, "later"), (COMMIT, "-Hours", "any", "more")]


@needs_bash
@pytest.mark.parametrize("a", WRONG_INSTALL)
def test_install_sh_refuses_wrong_arguments(tmp_path, a):
	d = folder(tmp_path)
	r = sh(d / "install.sh", *a, env=env(tmp_path, RIG_PYTHON=sys.executable))
	assert r.returncode == 2, r.stdout + r.stderr
	assert not os.listdir(str(tmp_path / "root"))


@needs_bash
@pytest.mark.parametrize("a", WRONG_CHECK)
def test_check_sh_refuses_wrong_arguments(tmp_path, a):
	d = folder(tmp_path)
	r = sh(d / "check.sh", *a, env=env(tmp_path, RIG_PYTHON=sys.executable))
	assert r.returncode == 2, r.stdout + r.stderr


@needs_bash
@pytest.mark.parametrize("script", ["install.sh", "check.sh"])
def test_sh_refuses_a_folder_named_for_another_commit(tmp_path, script):
	d = folder(tmp_path, "2830157")
	r = sh(d / script, COMMIT, *(["me"] if script == "install.sh" else []), env=env(tmp_path, RIG_PYTHON=sys.executable))
	assert r.returncode == 2
	assert "not rig-lock-" + COMMIT in r.stderr


@needs_bash
@pytest.mark.parametrize("hours,now", HOURS)
def test_check_sh_test_hours_mean_what_they_mean_to_rig_py(tmp_path, hours, now):
	# Outside the hours: PENDING, exit 75, nothing run. Inside: on to rig.py, here a Python that isn't there
	d = folder(tmp_path)
	r = sh(d / "check.sh", COMMIT, "--hours", hours, env=env(tmp_path, RIG_CHECK_NOW=now, RIG_PYTHON=str(tmp_path / "none")))
	if inside(hours, now):
		assert r.returncode == 3 and "FAILED" in r.stdout, r.stdout + r.stderr
	else:
		assert r.returncode == 75 and "PENDING: %s is outside" % now in r.stdout, r.stdout + r.stderr


@needs_pwsh
@pytest.mark.parametrize("a", WRONG_INSTALL)
def test_install_ps1_refuses_wrong_arguments(tmp_path, a):
	d = folder(tmp_path)
	r = ps(d / "install.ps1", *a, env=env(tmp_path, RIG_PYTHON=sys.executable))
	assert r.returncode == 2, r.stdout + r.stderr
	assert not os.listdir(str(tmp_path / "root"))


@needs_pwsh
@pytest.mark.parametrize("a", WRONG_CHECK_PS)
def test_check_ps1_refuses_wrong_arguments(tmp_path, a):
	d = folder(tmp_path)
	r = ps(d / "check.ps1", *a, env=env(tmp_path, RIG_PYTHON=sys.executable))
	assert r.returncode == 2, r.stdout + r.stderr


@needs_pwsh
@pytest.mark.parametrize("script", ["install.ps1", "check.ps1"])
def test_ps1_refuses_a_folder_named_for_another_commit(tmp_path, script):
	d = folder(tmp_path, "2830157")
	r = ps(d / script, COMMIT, *(["me"] if script == "install.ps1" else []), env=env(tmp_path, RIG_PYTHON=sys.executable))
	assert r.returncode == 2
	assert "not rig-lock-" + COMMIT in r.stderr


@needs_pwsh
@pytest.mark.parametrize("hours,now", HOURS)
def test_check_ps1_test_hours_mean_what_they_mean_to_rig_py(tmp_path, hours, now):
	# Outside the hours: PENDING for the hours, exit 75. Inside: on to the rig, here held (a gpu.lock): PENDING for that
	d = folder(tmp_path)
	e = env(tmp_path, RIG_CHECK_NOW=now, RIG_PYTHON=sys.executable)
	(tmp_path / "root" / "gpu.lock").write_text("someone 2026-12-09 12:00\n")
	r = ps(d / "check.ps1", COMMIT, "-Hours", hours, env=e)
	assert r.returncode == 75, r.stdout + r.stderr
	if inside(hours, now):
		assert "PENDING: gpu.lock exists" in r.stdout
	else:
		assert "PENDING: %s is outside" % now in r.stdout


# The waiter for rig_desktop.ps1's runs: install.sh puts it in the lock's folder once rig.py install has installed the
# lock. Here rig.py is a stand-in Python that exits with RIG_TEST_INSTALL_EXIT, and nothing runs (a stand-in pgrep)

FAKE_PYTHON = """#!/bin/bash
echo "$*" >> "$RIG_TEST_CALLS"
[ "$2" = install ] && exit "${RIG_TEST_INSTALL_EXIT:-0}"
exit 0
"""


def stand_ins(tmp_path, install_exit):
	bin_dir = tmp_path / "bin"
	bin_dir.mkdir()
	for name, text in (("python", FAKE_PYTHON), ("pgrep", "#!/bin/sh\nexit 1\n")):
		(bin_dir / name).write_text(text)
		(bin_dir / name).chmod(0o755)
	return env(tmp_path, RIG_PYTHON=str(bin_dir / "python"), PATH=str(bin_dir) + os.pathsep + os.environ["PATH"],
		RIG_TEST_CALLS=str(tmp_path / "calls.txt"), RIG_TEST_INSTALL_EXIT=str(install_exit))


@needs_bash
def test_install_sh_puts_the_waiter_in_the_lock_s_folder(tmp_path):
	d = folder(tmp_path)
	e = stand_ins(tmp_path, 0)
	installed = tmp_path / "root" / "rig-desktop-wait.sh"
	installed.write_text("# an older waiter\n")
	r = sh(d / "install.sh", COMMIT, "me", env=e)
	assert r.returncode == 0, r.stdout + r.stderr
	assert "rig-desktop-wait.sh installed: %s" % installed in r.stdout
	assert installed.read_bytes() == open(WAITER, "rb").read()
	assert os.access(str(installed), os.X_OK)
	assert not (tmp_path / "root" / "rig-desktop-wait.sh.new").exists()


@needs_bash
@pytest.mark.parametrize("install_exit", [75, 1])
def test_install_sh_leaves_the_waiter_when_rig_py_install_does_not_install(tmp_path, install_exit):
	# 75: the rig was busy, and nothing may change; 1: rig.py install failed
	d = folder(tmp_path)
	r = sh(d / "install.sh", COMMIT, "me", env=stand_ins(tmp_path, install_exit))
	assert r.returncode == install_exit, r.stdout + r.stderr
	assert not os.listdir(str(tmp_path / "root"))


@needs_bash
def test_install_sh_refuses_a_folder_without_the_waiter(tmp_path):
	d = folder(tmp_path)
	(d / "rig-desktop-wait.sh").unlink()
	r = sh(d / "install.sh", COMMIT, "me", env=stand_ins(tmp_path, 0))
	assert r.returncode == 2, r.stdout + r.stderr
	assert "no rig-desktop-wait.sh" in r.stderr
	assert not (tmp_path / "calls.txt").exists() and not os.listdir(str(tmp_path / "root"))


# rig.sh: install.sh writes one in a lock's folder that has none (a machine new to the lock; until 21 December 2026
# each one's was written by hand), and leaves a machine's own as it is

@needs_bash
def test_install_sh_writes_rig_sh_where_there_is_none(tmp_path):
	d = folder(tmp_path)
	e = stand_ins(tmp_path, 0)
	r = sh(d / "install.sh", COMMIT, "me", env=e)
	assert r.returncode == 0, r.stdout + r.stderr
	rig_sh = tmp_path / "root" / "rig.sh"
	assert "rig.sh written: %s (there was none)" % rig_sh in r.stdout
	assert os.access(str(rig_sh), os.X_OK) and not (tmp_path / "root" / "rig.sh.new").exists()
	# it runs the lock's rig.py with install.sh's Python, after the machine's rig_env.sh
	(tmp_path / "root" / "rig_env.sh").write_text('echo "rig_env.sh read" >> "$RIG_TEST_CALLS"\n')
	run = subprocess.run([BASH, str(rig_sh), "status", "--x y"], env=e, capture_output=True, text=True, timeout=60)
	assert run.returncode == 0, run.stdout + run.stderr
	calls = (tmp_path / "calls.txt").read_text().splitlines()
	assert calls[-2:] == ["rig_env.sh read", "%s status --x y" % (tmp_path / "root" / "rig.py")], calls
	# without a rig_env.sh it runs just the same
	(tmp_path / "root" / "rig_env.sh").unlink()
	run = subprocess.run([BASH, str(rig_sh), "status"], env=e, capture_output=True, text=True, timeout=60)
	assert run.returncode == 0 and (tmp_path / "calls.txt").read_text().splitlines()[-1].endswith("rig.py status")


@needs_bash
def test_install_sh_leaves_a_machine_s_own_rig_sh(tmp_path):
	d = folder(tmp_path)
	own = b"#!/bin/bash\n# the Jetson's: its device paths\n. ~/sleap-bench/rig_env.sh\nexec /usr/bin/python3 ~/sleap-bench/rig.py \"$@\"\n"
	e = stand_ins(tmp_path, 0)  # makes the lock's folder
	rig_sh = tmp_path / "root" / "rig.sh"
	rig_sh.write_bytes(own)
	r = sh(d / "install.sh", COMMIT, "me", env=e)
	assert r.returncode == 0, r.stdout + r.stderr
	assert rig_sh.read_bytes() == own and "rig.sh written" not in r.stdout


# check.sh compares the lock's folder's waiter with this folder's: rig.py install --check can't see it (it is outside
# the lock's version), and a direct rig.py install since install.sh leaves an older one, or none

@needs_bash
@pytest.mark.parametrize("state", ["missing", "older", "not executable"])
def test_check_sh_fails_when_the_lock_s_folder_s_waiter_is_not_this_folder_s(tmp_path, state):
	d = folder(tmp_path)
	e = stand_ins(tmp_path, 0)  # rig.py install --check: the lock itself is this folder's
	installed = tmp_path / "root" / "rig-desktop-wait.sh"
	if state != "missing":
		installed.write_bytes(b"# an older waiter\n" if state == "older" else open(WAITER, "rb").read())
		installed.chmod(0o755 if state == "older" else 0o644)
	r = sh(d / "check.sh", COMMIT, env=e)
	assert r.returncode == 3, r.stdout + r.stderr
	assert "FAILED: %s isn't this folder's" % installed in r.stdout
	assert "run --no-wait" not in (tmp_path / "calls.txt").read_text()  # no job started


@needs_bash
def test_check_sh_goes_on_with_this_folder_s_waiter(tmp_path):
	d = folder(tmp_path)
	e = stand_ins(tmp_path, 0)
	installed = tmp_path / "root" / "rig-desktop-wait.sh"
	shutil.copy(WAITER, str(installed))
	installed.chmod(0o755)
	r = sh(d / "check.sh", COMMIT, env=e)
	assert r.returncode == 0 and "check exit 0" in r.stdout, r.stdout + r.stderr
	assert "run --no-wait" in (tmp_path / "calls.txt").read_text()


@needs_bash
def test_check_sh_refuses_a_folder_without_the_waiter(tmp_path):
	d = folder(tmp_path)
	(d / "rig-desktop-wait.sh").unlink()
	r = sh(d / "check.sh", COMMIT, env=stand_ins(tmp_path, 0))
	assert r.returncode == 2, r.stdout + r.stderr
	assert "no rig-desktop-wait.sh" in r.stderr
	assert not (tmp_path / "calls.txt").exists()  # refused before any Python ran


# A whole install and check, into a temporary lock folder

def other_rig_py():
	"""Whether another rig.py run, hold or install is running here: install refuses then (exit 75), as it should."""
	if WINDOWS or not shutil.which("pgrep"):
		return False
	return subprocess.run(["pgrep", "-f", "[r]ig.py (run|hold|install)"], capture_output=True).returncode == 0


@pytest.mark.alone
@pytest.mark.skipif(other_rig_py(), reason="another rig.py run, hold or install is running (install refuses then)")
@pytest.mark.skipif(not (BASH or (WINDOWS and PWSH)), reason="needs bash, or PowerShell on Windows")
def test_install_then_check_in_hours(tmp_path):
	d = folder(tmp_path)
	e = env(tmp_path, RIG_PYTHON=sys.executable)
	run, ext = (ps, ".ps1") if WINDOWS else (sh, ".sh")
	r = run(d / ("install" + ext), COMMIT, "fleet-install test", env=e)
	assert r.returncode == 0, r.stdout + r.stderr
	assert "%s (said)" % COMMIT in (tmp_path / "root" / "RIG_INSTALLED").read_text()
	# The lock's version is its eight files' alone, whatever else is in its folder (on Linux and macOS, the waiter)
	assert riglib.version(str(tmp_path / "root")) == riglib.version(LOCK_DIR)
	assert "version: %s" % riglib.version(LOCK_DIR) in (tmp_path / "root" / "RIG_INSTALLED").read_text()
	if not WINDOWS:
		assert (tmp_path / "root" / "rig-desktop-wait.sh").read_bytes() == open(WAITER, "rb").read()
		# the rig.sh it wrote runs the installed rig.py: its status names the version just installed
		s = subprocess.run([BASH, str(tmp_path / "root" / "rig.sh"), "status"], env=e, capture_output=True, text=True,
			timeout=120)
		assert s.returncode == 0 and "rig.py %s in %s" % (riglib.version(LOCK_DIR), tmp_path / "root") in s.stdout, \
			s.stdout + s.stderr
	hours = "-Hours" if WINDOWS else "--hours"
	r = run(d / ("check" + ext), COMMIT, hours, "00:00-23:59", env=dict(e, RIG_CHECK_NOW="12:00"))
	assert r.returncode == 0, r.stdout + r.stderr
	assert "check exit 0" in r.stdout
	assert "RIG_" in (d / "check-logs" / "check.rig.log").read_text()
