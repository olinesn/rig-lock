"""scripts/fleet-install/push.sh: one commit of the lock rolled out to lab machines over ssh, from the Mac.

No real machine is reached: a stand-in ssh plays each host from a folder of its own (its home folder and its lock's
folder), running what push.sh sends there in bash, or for a Windows host in pwsh; rig.py there is a stand-in Python
that says how the install and the check went. The files come from a git repository made for the test, with an
origin to fetch from.
"""

import json, os, shutil, subprocess, sys

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PUSH = os.path.join(LOCK_DIR, "scripts", "fleet-install", "push.sh")
sys.path.insert(0, LOCK_DIR)
import rig as riglib  # noqa: E402

WINDOWS = sys.platform == "win32"
BASH = None if WINDOWS else shutil.which("bash")
PWSH = None if WINDOWS else shutil.which("pwsh")
pytestmark = pytest.mark.skipif(not (BASH and shutil.which("git") and shutil.which("tar")),
	reason="push.sh runs on the Mac (bash, git, tar)")
needs_pwsh = pytest.mark.skipif(not PWSH, reason="a Windows host is played in pwsh")
OLD = "0000000000"
NEW = "1111111111"

STAND_IN_SSH = r'''#!@PYTHON@
# ssh [-o option]... <host> <command>: run <command> as the host in $PUSH_TEST_HOSTS/<host> would
import base64, glob, json, os, subprocess, sys
a = sys.argv[1:]
while a and a[0] == "-o":
	a = a[2:]
host, command = a[0], " ".join(a[1:])
d = os.path.join(os.environ["PUSH_TEST_HOSTS"], host)
if not os.path.isdir(d):
	sys.stderr.write("ssh: Could not resolve hostname %s\n" % host)
	sys.exit(255)
cfg = json.load(open(os.path.join(d, "host.json")))
home = os.path.join(d, "home")
env = dict(os.environ, HOME=home, RIG_ROOT=os.path.join(d, "root"), PUSH_TEST_HOST_DIR=d)
shims = os.environ["PUSH_TEST_SHIMS"]
path = env["PATH"].split(os.pathsep)
if cfg.get("no_powershell"):  # a Windows with no powershell to run the scripts with: none of the machine's either
	path = [p for p in path if not os.access(os.path.join(p, "powershell"), os.X_OK)]
else:
	path.insert(0, os.path.join(shims, "powershell"))
env["PATH"] = os.pathsep.join([os.path.join(shims, "host")] + path)
env.update(cfg.get("env", {}))


def count(name):
	p = os.path.join(d, name + ".count")
	n = int(open(p).read()) if os.path.exists(p) else 0
	open(p, "w").write(str(n + 1))
	return n


def log(text):
	with open(os.path.join(d, "ssh.log"), "a") as f:
		f.write(text + "\n----\n")


if command == "tar -xf -":
	n = count("tar")
	log("tar -xf -")
	if n < cfg.get("drop", 0):  # the connection drops mid-copy
		sys.stdin.buffer.read(1000)
		sys.exit(255)
	data = sys.stdin.buffer.read()
	if b"LIBARCHIVE.xattr" in data:  # macOS's extended attributes, which GNU tar warns of, one line a file
		log("xattrs in the tar stream")
	r = subprocess.run(["tar", "-xf", "-"], input=data, cwd=home, env=env)
	if n < cfg.get("corrupt", 0):  # a copy that ends early, but says nothing
		for f in glob.glob(os.path.join(home, "rig-lock-*", "rig.py")):
			open(f, "r+b").truncate(100)
	sys.exit(r.returncode)
if cfg["kind"] == "windows":
	word = command.split()
	assert word[:5] == ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-EncodedCommand"], command
	text = base64.b64decode(word[5]).decode("utf-16-le")
	log(text)
	# Windows' process list, as Get-CimInstance Win32_Process gives it there: the python.exe command lines in
	# host.json's "processes" (pwsh elsewhere has no Get-CimInstance)
	cim = "function Get-CimInstance { param($ClassName, $Filter) %s }\n" % "; ".join(
		"[pscustomobject]@{ ProcessId = %d; CommandLine = '%s' }" % (4000 + n, c) for n, c in enumerate(cfg.get("processes", [])))
	enc = base64.b64encode((cim + text).encode("utf-16-le")).decode()
	sys.exit(subprocess.run(["@PWSH@", "-NoProfile", "-NonInteractive", "-EncodedCommand", enc], cwd=home,
		env=env).returncode)
log(command)
sys.exit(subprocess.run(["/bin/sh", "-c", command], cwd=home, env=env).returncode)
'''

# rig.py on a host: install (busy PUSH_TEST_INSTALL_BUSY times first, then it writes RIG_INSTALLED), install --check
# (exit PUSH_TEST_CHECK_EXIT), run (busy PUSH_TEST_RUN_BUSY times first, then a log with PUSH_TEST_VERDICT), status
FAKE_PYTHON = r'''#!/bin/bash
echo "$*" >> "$PUSH_TEST_HOST_DIR/python.log"
count() { local f="$PUSH_TEST_HOST_DIR/$1.count" n=0; [ -f "$f" ] && n=$(cat "$f"); echo $((n + 1)) > "$f"; echo $n; }
case $2 in
	install)
		[ "$3" = --check ] && exit "${PUSH_TEST_CHECK_EXIT:-0}"
		if [ "$(count install)" -lt "${PUSH_TEST_INSTALL_BUSY:-0}" ]; then echo "rig held by someone's test: not installing"; exit 75; fi
		printf 'version: %s\ncommit: %s (said)\n' "${PUSH_TEST_NEW:-1111111111}" "$4" > "$RIG_ROOT/RIG_INSTALLED"
		exit "${PUSH_TEST_INSTALL_EXIT:-0}" ;;
	run)
		says=$PUSH_TEST_RUN_BUSY_SAYS
		[ -n "$says" ] || says="17:40:01 rig busy: held by someone's test"
		if [ "$(count run)" -lt "${PUSH_TEST_RUN_BUSY:-0}" ]; then echo "$says"; exit 75; fi
		mkdir -p "$5"
		printf 'rig.py ran the check\n%s\n' "${PUSH_TEST_VERDICT:-RIG_CLEAN}" > "$5/check.rig.log"
		exit 0 ;;
	status) echo "rig free"; echo "rig.py $(sed -n 's/^version: //p' "$RIG_ROOT/RIG_INSTALLED") in $RIG_ROOT"; exit 0 ;;
esac
exit 0
'''


def git(repo, *a):
	return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
		"-c", "commit.gpgsign=false"] + list(a), check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def lab(tmp_path):
	"""A repository (one commit of the lock, and main one commit on), its origin, and room for hosts."""
	repo = tmp_path / "repo"
	(repo / "scripts" / "fleet-install").mkdir(parents=True)
	for name in riglib.FILES:
		shutil.copy(os.path.join(LOCK_DIR, name), str(repo / name))
	src = os.path.join(LOCK_DIR, "scripts", "fleet-install")
	for name in ("install.sh", "check.sh", "install.ps1", "check.ps1"):
		shutil.copy(os.path.join(src, name), str(repo / "scripts" / "fleet-install" / name))
	shutil.copy(os.path.join(LOCK_DIR, "scripts", "rig-desktop-wait.sh"), str(repo / "scripts" / "rig-desktop-wait.sh"))
	subprocess.run(["git", "init", "-q", str(repo)], check=True)
	git(repo, "checkout", "-q", "-b", "main")
	git(repo, "add", "-A")
	git(repo, "commit", "-q", "-m", "the lock")
	commit = git(repo, "rev-parse", "--short=9", "HEAD")
	# main moves on: the scripts are taken from origin/main, the lock's files from the commit
	with open(str(repo / "scripts" / "fleet-install" / "check.sh"), "a") as f:
		f.write("# main's check.sh\n")
	with open(str(repo / "rig.py"), "a") as f:
		f.write("# main's rig.py\n")
	git(repo, "commit", "-q", "-am", "main moves on")
	subprocess.run(["git", "clone", "-q", "--bare", str(repo), str(tmp_path / "origin.git")], check=True)
	git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
	(tmp_path / "hosts").mkdir()
	shims = tmp_path / "shims"
	shims.mkdir()
	# The stand-in ssh and rig.py's Python; on the hosts' PATH a pgrep that finds no other rig.py, and (Windows)
	# a powershell that is pwsh
	for name, text in (("ssh", STAND_IN_SSH.replace("@PYTHON@", sys.executable).replace("@PWSH@", PWSH or "pwsh")),
			("python", FAKE_PYTHON), ("host/pgrep", "#!/bin/sh\nexit 1\n"),
			("powershell/powershell", '#!/bin/sh\nexec "%s" "$@"\n' % PWSH)):
		(shims / name).parent.mkdir(exist_ok=True)
		(shims / name).write_text(text)
		(shims / name).chmod(0o755)

	class Lab:
		path, machines = tmp_path, tmp_path / "machines"
		lock_commit = commit

		def host(self, name, kind="linux", hours="any", model="GMKtec EVO-X2", **cfg):
			d = tmp_path / "hosts" / name
			for sub in ("home", "root"):
				(d / sub).mkdir(parents=True)
			(d / "root" / "RIG_INSTALLED").write_text("version: %s\n" % OLD)
			cfg.setdefault("env", {}).setdefault("RIG_PYTHON", str(shims / "python"))
			(d / "host.json").write_text(json.dumps(dict(cfg, kind=kind)))
			with open(str(self.machines), "a") as f:
				f.write("%s %s %s %s\n" % (name, kind, hours, model))
			return d

		def push(self, *a, **env):
			e = dict(os.environ, RIG_PUSH_SSH=str(shims / "ssh"), RIG_PUSH_REPO=str(repo), RIG_PUSH_POLL="0",
				RIG_PUSH_PAUSE="0", PUSH_TEST_HOSTS=str(tmp_path / "hosts"), PUSH_TEST_SHIMS=str(shims))
			for name in ("RIG_OWNER", "RIG_FLEET", "RIG_ROOT", "RIG_ALLOW"):
				e.pop(name, None)
			e.update(env)
			a = list(a)
			if "--machines" not in a:
				a = ["--machines", str(self.machines)] + a
			return subprocess.run([BASH, PUSH] + a, env=e, capture_output=True, text=True, timeout=300)

	return Lab()


def table(out):
	"""The final table's rows, as {machine: (version, check, folder)}."""
	rows = {}
	for line in out.splitlines():
		cells = [c.strip() for c in line.strip().strip("|").split("|")]
		if line.startswith("| ") and len(cells) == 4 and cells[0] != "Machine":
			rows[cells[0]] = tuple(cells[1:])
	return rows


def calls(d):
	return (d / "ssh.log").read_text() if (d / "ssh.log").exists() else ""


def never_allowed(lab):
	# push.sh never runs a test outside a machine's hours on its own: no rig.py allow, no RIG_ALLOW
	for d in (lab.path / "hosts").iterdir():
		for name in ("ssh.log", "python.log"):
			if (d / name).exists():
				text = (d / name).read_text()
				assert "RIG_ALLOW" not in text and " allow" not in text, text


# Arguments and the machines file: wrong ones exit 2 before any ssh

@pytest.mark.parametrize("a,said", [
	((), "usage"), (("abc1234",), "usage"), (("not-a-commit", "evo"), "not a commit"),
	(("abc1234", "nowhere"), "nowhere isn't in"), (("--wait", "soon", "abc1234", "evo"), "usage"),
	(("--tries", "0", "abc1234", "evo"), "usage"), (("--later", "abc1234", "evo"), "usage")])
def test_wrong_arguments(lab, a, said):
	d = lab.host("evo")
	r = lab.push(*a)
	assert r.returncode == 2, r.stdout + r.stderr
	assert said in r.stderr
	assert not calls(d)


@pytest.mark.parametrize("line,said", [
	("evo mac any GMKtec EVO-X2", "is not linux, windows or local"), ("evo linux 22-06 GMKtec EVO-X2", "are not HH:MM"),
	("evo linux any", "no make and model")])
def test_wrong_machines_file(lab, line, said):
	lab.machines.write_text(line + "\n")
	r = lab.push("--no-fetch", lab.lock_commit, "evo")
	assert r.returncode == 2 and said in r.stderr, r.stdout + r.stderr


def test_no_machines_file(lab):
	r = lab.push("--machines", str(lab.path / "none"), lab.lock_commit, "evo")
	assert r.returncode == 2 and "no machines file" in r.stderr


def test_a_commit_the_repository_has_not(lab):
	lab.host("evo")
	r = lab.push("abcdef0123", "evo")
	assert r.returncode == 2 and "is no commit" in r.stderr, r.stdout + r.stderr


def test_dry_run_reaches_no_machine(lab):
	d = lab.host("evo")
	r = lab.push("--dry-run", lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "GMKtec EVO-X2 (linux, test hours any): would copy rig-lock-%s" % lab.lock_commit in r.stdout
	assert not calls(d)


# A whole rollout to a Linux machine

def test_linux_machine_installed_checked_and_cleaned(lab):
	d = lab.host("evo")
	r = lab.push("--owner", "the owner's test", lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout) == {"GMKtec EVO-X2": ("%s -> %s" % (OLD, NEW), "RIG_CLEAN", "removed")}
	assert not (d / "home" / ("rig-lock-" + lab.lock_commit)).exists()
	# install.sh ran with the owner (quoted through two shells), and put the waiter beside the lock
	assert "install --commit %s --owner the owner's test" % lab.lock_commit in (d / "python.log").read_text()
	assert (d / "root" / "rig-desktop-wait.sh").exists()
	# No extended attributes in the copy (on 16 December, macOS's com.apple.provenance made GNU tar warn for each file)
	assert "xattrs in the tar stream" not in calls(d)
	# The host's name stays out of the table: it shows make and model only
	assert "evo" not in r.stdout.split("rig-lock %s\n" % lab.lock_commit)[1]
	never_allowed(lab)


def test_the_folder_has_the_commit_s_lock_and_main_s_scripts(lab):
	d = lab.host("evo")
	r = lab.push("--keep", lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout)["GMKtec EVO-X2"][2] == "kept"
	f = d / "home" / ("rig-lock-" + lab.lock_commit)
	assert sorted(p.name for p in f.iterdir() if p.is_file()) == sorted(list(riglib.FILES) + ["install.sh", "check.sh",
		"rig-desktop-wait.sh"])
	assert "# main's rig.py" not in (f / "rig.py").read_text()  # the commit's
	assert (f / "check.sh").read_text().endswith("# main's check.sh\n")  # origin/main's, fetched


# The copy: tar over ssh, checked file by file, tried again when it fails

def test_a_dropped_copy_is_tried_again(lab):
	lab.host("evo", drop=2)
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "copied rig-lock-%s (try 3)" % lab.lock_commit in r.stdout


def test_a_copy_that_arrives_short_is_tried_again(lab):
	lab.host("evo", corrupt=1)
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "copy 1 of 3 didn't arrive whole" in r.stdout and "(try 2)" in r.stdout


def test_a_copy_that_never_arrives_installs_nothing(lab):
	d = lab.host("evo", drop=5)
	r = lab.push("--tries", "2", lab.lock_commit, "evo")
	assert r.returncode == 1, r.stdout + r.stderr
	assert table(r.stdout)["GMKtec EVO-X2"] == ("? (unchanged)", "not installed: the copy failed 2 times",
		"partial, kept")
	assert not (d / "python.log").exists()


# A rig held or busy: wait and try again; outside the test hours: pending, at once

def test_install_waits_while_the_rig_is_held(lab):
	d = lab.host("evo", env={"PUSH_TEST_INSTALL_BUSY": "2"})
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert r.stdout.count("GMKtec EVO-X2: rig held by someone's test: not installing; trying again") == 2
	assert table(r.stdout)["GMKtec EVO-X2"][1] == "RIG_CLEAN"
	never_allowed(lab)


def test_check_waits_while_the_rig_is_busy(lab):
	lab.host("evo", env={"PUSH_TEST_RUN_BUSY": "1"})
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	# rig.py's own reason, not check.sh's "the rig was busy"
	assert "GMKtec EVO-X2: rig busy: held by someone's test; trying again" in r.stdout
	assert table(r.stdout)["GMKtec EVO-X2"] == ("%s -> %s" % (OLD, NEW), "RIG_CLEAN", "removed")


def test_a_rig_busy_past_the_wait_is_pending(lab):
	d = lab.host("evo", env={"PUSH_TEST_RUN_BUSY": "1000"})
	r = lab.push("--wait", "0", lab.lock_commit, "evo")
	assert r.returncode == 75, r.stdout + r.stderr
	version, check, folder = table(r.stdout)["GMKtec EVO-X2"]
	assert version == "%s -> %s" % (OLD, NEW) and folder == "kept"
	assert check == "PENDING: rig busy for 0 min (rig busy: held by someone's test)"
	assert "Pending: GMKtec EVO-X2: not done until its check runs" in r.stdout
	# The check to run there later, as it is
	assert "    bash ~/rig-lock-%s/check.sh %s --hours any\n" % (lab.lock_commit, lab.lock_commit) in r.stdout
	assert (d / "home" / ("rig-lock-" + lab.lock_commit)).is_dir()
	never_allowed(lab)


def test_held_through_the_install_is_pending_and_not_installed(lab):
	lab.host("evo", env={"PUSH_TEST_INSTALL_BUSY": "1000"})
	r = lab.push("--wait", "0", lab.lock_commit, "evo")
	assert r.returncode == 75, r.stdout + r.stderr
	version, check, folder = table(r.stdout)["GMKtec EVO-X2"]
	assert version == "%s (unchanged)" % OLD and check.startswith("not installed, PENDING: rig busy") and folder == "kept"


def test_outside_the_test_hours_is_pending_without_waiting(lab):
	d = lab.host("pc1", hours="22:00-06:00", model="Experiment PC 1", env={"RIG_CHECK_NOW": "12:00"})
	r = lab.push(lab.lock_commit, "pc1")
	assert r.returncode == 75, r.stdout + r.stderr
	assert table(r.stdout)["Experiment PC 1"] == ("%s -> %s" % (OLD, NEW), "PENDING: outside its test hours (22:00-06:00)",
		"kept")
	assert "trying again" not in r.stdout
	assert "run --no-wait" not in (d / "python.log").read_text()  # no job started, and none allowed
	never_allowed(lab)


@pytest.mark.parametrize("line,cell", [
	# A contaminated check is still a check: the lock ran its job, so the folder goes
	("17:05:24 RIG_CONTAMINATED (12 sightings: load 12; peak 3.5 cores)", "RIG_CONTAMINATED"),
	# rig.py's notes stay in the output above, except a CPU below its top clock: those timings don't compare
	("17:33:49 RIG_CLEAN (desktop on the GPU: Xwayland (me), gnome-shell (me))", "RIG_CLEAN"),
	("17:33:49 RIG_CLEAN (desktop on the GPU: Xwayland (me); CPU boost off: top clock 3.00 of 5.19 GHz)",
		"RIG_CLEAN (CPU boost off: top clock 3.00 of 5.19 GHz)"),
	("17:33:49 RIG_CONTAMINATED (load 3; CPU top clock lowered: top clock 4.00 of 5.19 GHz (by the run's end))",
		"RIG_CONTAMINATED (CPU top clock lowered: top clock 4.00 of 5.19 GHz)")])
def test_the_verdict_cell(lab, line, cell):
	lab.host("evo", env={"PUSH_TEST_VERDICT": line})
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout)["GMKtec EVO-X2"][1:] == (cell, "removed")
	assert line in r.stdout  # in full, under the machine's name


def test_a_check_that_fails_keeps_the_folder(lab):
	lab.host("evo", env={"PUSH_TEST_CHECK_EXIT": "3"})
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 1, r.stdout + r.stderr
	version, check, folder = table(r.stdout)["GMKtec EVO-X2"]
	assert check.startswith("FAILED: the installed lock") and folder == "kept"


def test_an_install_that_fails_is_not_checked(lab):
	d = lab.host("evo", env={"PUSH_TEST_INSTALL_EXIT": "1"})
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 1, r.stdout + r.stderr
	assert table(r.stdout)["GMKtec EVO-X2"][1] == "not installed: install exit 1"
	assert "run --no-wait" not in (d / "python.log").read_text()


def test_an_unreachable_machine_fails_and_the_others_go_on(lab):
	lab.host("evo")
	with open(str(lab.machines), "a") as f:
		f.write("gone linux any NVIDIA Jetson\n")
	r = lab.push("--tries", "1", lab.lock_commit, "gone", "evo")
	assert r.returncode == 1, r.stdout + r.stderr
	rows = table(r.stdout)
	assert rows["NVIDIA Jetson"][1] == "not installed: the copy failed 1 times"
	assert rows["GMKtec EVO-X2"] == ("%s -> %s" % (OLD, NEW), "RIG_CLEAN", "removed")


def test_a_machine_already_at_the_commit(lab):
	d = lab.host("evo")
	(d / "root" / "RIG_INSTALLED").write_text("version: %s\n" % NEW)
	r = lab.push(lab.lock_commit, "evo")
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout)["GMKtec EVO-X2"][0] == "%s (already)" % NEW


# Windows: PowerShell through -EncodedCommand, every step inside try/catch

@needs_pwsh
def test_windows_machine_installed_checked_and_cleaned(lab):
	d = lab.host("vm", kind="windows", hours="00:00-23:59", model="Windows 11 VM", env={"RIG_CHECK_NOW": "12:00"})
	r = lab.push("--owner", "the owner's test", lab.lock_commit, "vm")
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout) == {"Windows 11 VM": ("%s -> %s" % (OLD, NEW), "RIG_CLEAN", "removed")}
	assert not (d / "home" / ("rig-lock-" + lab.lock_commit)).exists()
	steps = calls(d).split("\n----\n")
	scripts = [s for s in steps if s.strip() and s != "tar -xf -"]
	# Each step: no progress records (Windows PowerShell's CLIXML on stderr), and inside try/catch
	assert scripts and all(s.startswith("$ProgressPreference = 'SilentlyContinue'\ntry { $ErrorActionPreference = 'Stop'")
		and "'ERROR: ' + $_" in s for s in scripts)
	assert "install --commit %s --owner the owner's test" % lab.lock_commit in (d / "python.log").read_text()
	never_allowed(lab)


@pytest.mark.parametrize("kind", ["linux", pytest.param("windows", marks=needs_pwsh)])
def test_a_machine_new_to_the_lock(lab, kind):
	# No RIG_INSTALLED yet: on 2026-12-28 a new Windows PC stopped there ("Cannot find path ... RIG_INSTALLED"), with
	# nothing installed, since Select-String throws for a missing file whatever its -ErrorAction
	d = lab.host("new", kind=kind, model="Dell OptiPlex 7060")
	(d / "root" / "RIG_INSTALLED").unlink()
	r = lab.push(lab.lock_commit, "new")
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout) == {"Dell OptiPlex 7060": ("none -> %s" % NEW, "RIG_CLEAN", "removed")}
	assert "ERROR" not in r.stdout


@needs_pwsh
def test_windows_folder_has_the_powershell_scripts_and_no_waiter(lab):
	d = lab.host("vm", kind="windows", model="Windows 11 VM")
	r = lab.push("--keep", lab.lock_commit, "vm")
	assert r.returncode == 0, r.stdout + r.stderr
	f = d / "home" / ("rig-lock-" + lab.lock_commit)
	assert sorted(p.name for p in f.iterdir() if p.is_file()) == sorted(list(riglib.FILES) + ["install.ps1", "check.ps1"])


@needs_pwsh
def test_windows_error_is_shown_not_hidden(lab):
	# A step that throws (here: no powershell to run install.ps1 with) says why, in the table too
	lab.host("vm", kind="windows", model="Windows 11 VM", no_powershell=True)
	r = lab.push(lab.lock_commit, "vm")
	assert r.returncode == 1, r.stdout + r.stderr
	assert table(r.stdout)["Windows 11 VM"][1].startswith("not installed: ERROR: ")
	assert "powershell" in table(r.stdout)["Windows 11 VM"][1]


@needs_pwsh
def test_windows_outside_the_test_hours_is_pending(lab):
	d = lab.host("pc2", kind="windows", hours="22:00-06:00", model="Experiment PC 2", env={"RIG_CHECK_NOW": "12:00"})
	r = lab.push(lab.lock_commit, "pc2")
	assert r.returncode == 75, r.stdout + r.stderr
	assert table(r.stdout)["Experiment PC 2"][1:] == ("PENDING: outside its test hours (22:00-06:00)", "kept")
	assert ("    powershell -NoProfile -ExecutionPolicy Bypass -File $HOME\\rig-lock-%s\\check.ps1 %s -Hours 22:00-06:00\n"
		% (lab.lock_commit, lab.lock_commit)) in r.stdout
	never_allowed(lab)


PANEL = "\"C:\\Users\\me\\miniconda3\\python.exe\" -m campy.session panel --config rig.yaml"


@needs_pwsh
def test_windows_open_campy_panel_is_pending_at_once(lab):
	# check.ps1 finds the rig busy (every python.exe counts on Windows), and the busy python.exe is campy's session
	# panel, which stays open between recordings: PENDING at once, not an hour of polling, and no RIG_ALLOW
	d = lab.host("pc1", kind="windows", model="Experiment PC 1", processes=[PANEL],
		env={"PUSH_TEST_RUN_BUSY": "1000"})
	r = lab.push(lab.lock_commit, "pc1")
	assert r.returncode == 75, r.stdout + r.stderr
	assert table(r.stdout)["Experiment PC 1"] == ("%s -> %s" % (OLD, NEW),
		"PENDING: campy panel open (pid 4000); RIG_ALLOW=gpu for the check needs the owner's OK", "kept")
	assert "trying again" not in r.stdout
	assert (d / "python.log").read_text().count("run --no-wait") == 1
	never_allowed(lab)


@needs_pwsh
def test_windows_busy_without_a_panel_waits(lab):
	# Another python.exe (not the panel): an ordinary busy rig, tried again
	lab.host("pc1", kind="windows", model="Experiment PC 1", processes=["python.exe train.py"],
		env={"PUSH_TEST_RUN_BUSY": "1"})
	r = lab.push(lab.lock_commit, "pc1")
	assert r.returncode == 0, r.stdout + r.stderr
	assert "Experiment PC 1: rig busy: held by someone's test; trying again" in r.stdout
	assert table(r.stdout)["Experiment PC 1"][1:] == ("RIG_CLEAN", "removed")


# local: the machine push.sh runs on (the Mac), the same steps as on Linux, without ssh

def test_local_machine_installed_checked_and_cleaned(lab):
	me = lab.path / "local"
	for sub in ("home", "root"):
		(me / sub).mkdir(parents=True)
	(me / "root" / "RIG_INSTALLED").write_text("version: %s\n" % OLD)
	with open(str(lab.machines), "a") as f:
		f.write("mac local any Mac\n")
	shims = lab.path / "shims"
	e = dict(HOME=str(me / "home"), RIG_ROOT=str(me / "root"), RIG_PYTHON=str(shims / "python"),
		PUSH_TEST_HOST_DIR=str(me), PATH=str(shims / "host") + os.pathsep + os.environ["PATH"])
	r = lab.push("--dry-run", lab.lock_commit, "mac", **e)
	assert "Mac (local, test hours any): would copy rig-lock-%s to this machine's home folder" % lab.lock_commit in r.stdout
	r = lab.push(lab.lock_commit, "mac", **e)
	assert r.returncode == 0, r.stdout + r.stderr
	assert table(r.stdout) == {"Mac": ("%s -> %s" % (OLD, NEW), "RIG_CLEAN", "removed")}
	assert "install --commit %s" % lab.lock_commit in (me / "python.log").read_text()
	assert (me / "root" / "rig-desktop-wait.sh").exists()
	assert not (me / "home" / ("rig-lock-" + lab.lock_commit)).exists()
	assert not list((lab.path / "hosts").iterdir())  # no ssh


@needs_pwsh
def test_windows_outside_the_hours_with_a_panel_open_says_so(lab):
	# Found on the Dell Pro Tower Plus on 16 December: a panel open now will likely still be open when its hours start
	lab.host("pc1", kind="windows", hours="18:00-09:00", model="Experiment PC 1", processes=[PANEL],
		env={"RIG_CHECK_NOW": "17:40"})
	r = lab.push(lab.lock_commit, "pc1")
	assert r.returncode == 75, r.stdout + r.stderr
	assert table(r.stdout)["Experiment PC 1"][1:] == (
		"PENDING: outside its test hours (18:00-09:00); campy panel open now (pid 4000)", "kept")
	never_allowed(lab)


def test_an_experiment_machine_in_use_says_why(lab):
	# Found on the Dell Pro Tower Plus on 16 December: rig.py run refused for its 15-minute idle rule, and push.sh's
	# lines said only "PENDING: the rig was busy"
	why = "rig.py run: not now on this experiment machine: someone may be using it: session 2 (me, Disc, idle 2 min), under 15 min"
	lab.host("pc1", model="Experiment PC 1", env={"PUSH_TEST_RUN_BUSY": "1000", "PUSH_TEST_RUN_BUSY_SAYS": why})
	r = lab.push("--wait", "0", lab.lock_commit, "pc1")
	assert r.returncode == 75, r.stdout + r.stderr
	assert table(r.stdout)["Experiment PC 1"][1] == "PENDING: rig busy for 0 min (%s)" % why
