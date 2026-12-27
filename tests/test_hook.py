"""Claude Code's rig-lock hook (hooks/rig-lock-check.py): its own self-test, the local file of lab machines it reads,
and hooks/install.sh, which links the live hook to a checkout's copy. None runs rig.py or looks at the machine's
load, so they are not marked 'alone'."""
import importlib.util, os, re, shutil, subprocess, sys

import pytest

HOOKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks")
HOOK = os.path.join(HOOKS, "rig-lock-check.py")

posix = pytest.mark.skipif(sys.platform == "win32", reason="install.sh is bash and makes a symlink: macOS only in use")


@pytest.fixture
def hook(tmp_path, monkeypatch):
	"""The hook as a module, with an empty home (no ~/.ssh/config) and HOSTS_FILE in it, not yet written."""
	home = tmp_path / "home"
	home.mkdir()
	monkeypatch.setenv("HOME", str(home))
	monkeypatch.setenv("USERPROFILE", str(home))
	spec = importlib.util.spec_from_file_location("rig_lock_check", HOOK)
	mod = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(mod)
	monkeypatch.setattr(mod, "HOSTS_FILE", str(home / "rig-hosts.txt"))
	return mod


WIN_PYTHON = "ssh labpc 'C:\\v\\Scripts\\python.exe -c \"import torch\"'"  # any python on a Windows lab PC
TRAIN = "ssh linuxbox 'python3 ~/x/train_sae.py'"  # heavy on any lab machine
LIGHT = "ssh linuxbox 'python3 -c \"print(1)\"'"  # light on a Linux one


def test_hosts_file_adds_lab_machines_and_marks_windows_ones(hook):
	with open(hook.HOSTS_FILE, "w") as f:
		f.write("# lab machines\nLabPC win   # a Windows one\n\nlinuxbox\n")
	assert hook.local_hosts() == ({"labpc", "linuxbox"}, {"labpc"})
	assert hook.check(WIN_PYTHON, hook.Ctx(search=[]))[0] == "labpc"
	assert hook.check(TRAIN, hook.Ctx(search=[]))[0] == "linuxbox"
	assert hook.check(LIGHT, hook.Ctx(search=[])) is None
	assert hook.check(WIN_PYTHON.replace("labpc", "linuxbox"), hook.Ctx(search=[])) is None  # not marked win


def test_without_hosts_file_only_the_named_lab_machines_count(hook):
	assert not os.path.exists(hook.HOSTS_FILE)
	assert hook.local_hosts() == (set(), set())
	assert hook.check(WIN_PYTHON, hook.Ctx(search=[])) is None
	assert hook.check(TRAIN, hook.Ctx(search=[])) is None
	assert hook.check(WIN_PYTHON.replace("labpc", "chronicrecord"), hook.Ctx(search=[]))[0] == "chronicrecord"
	assert hook.check(TRAIN.replace("linuxbox", "evo-x2"), hook.Ctx(search=[]))[0] == "evo-x2"


def test_self_test_passes_every_case():
	r = subprocess.run([sys.executable, HOOK, "--self-test"], capture_output=True, text=True, timeout=120)
	assert r.returncode == 0, r.stdout + r.stderr
	m = re.search(r"^(\d+) of (\d+) cases right$", r.stdout, re.M)
	assert m and m.group(1) == m.group(2), r.stdout
	# 139 when it came into this repository; 29 more for LUC3D tests and the marker, 79 for large transfers
	assert int(m.group(2)) >= 249


def make_luc3d(root):
	"""A LUC3D checkout by its layout: index.html, pose/, ui/, tests/e2e/."""
	for d in ("pose", "ui", os.path.join("tests", "e2e")):
		(root / d).mkdir(parents=True)
	(root / "index.html").write_text("")
	return root


def decision(hook, monkeypatch, tmp_path, command, cwd):
	"""What the hook's main() prints for a Bash command run in cwd, as if on this Mac with rig.py installed."""
	import io, json
	rig = tmp_path / "rig"
	rig.mkdir(exist_ok=True)
	(rig / "rig.py").write_text("")
	monkeypatch.setattr(hook, "RIG", str(rig))
	monkeypatch.setattr(hook.sys, "platform", "darwin")
	monkeypatch.setattr(hook.sys, "stdin", io.StringIO(json.dumps({"tool_name": "Bash",
		"tool_input": {"command": command}, "cwd": str(cwd)})))
	out = io.StringIO()
	monkeypatch.setattr(hook.sys, "stdout", out)
	hook.main()
	return json.loads(out.getvalue())["hookSpecificOutput"] if out.getvalue() else None


def test_marker_does_not_excuse_a_luc3d_test_and_the_refusal_says_why(hook, monkeypatch, tmp_path):
	luc = make_luc3d(tmp_path / "luc3d")
	d = decision(hook, monkeypatch, tmp_path, "node tests/test-node-label-hits.mjs  # rig: skip a 2 s test", luc)
	assert d["permissionDecision"] == "deny"
	why = d["permissionDecisionReason"]
	assert "tests/test-node-label-hits.mjs" in why and "does not excuse" in why
	assert "rig.sh run --log-dir <folder> <session name> <tag> -- <command>" in why
	assert "All LUCID (LUC3D) testing" in why
	# inside the lock, and its server on its own, it passes; elsewhere the marker still works
	assert decision(hook, monkeypatch, tmp_path, "~/sleap-bench/rig.sh run --log-dir l me t -- node tests/test-x.mjs", luc) is None
	assert decision(hook, monkeypatch, tmp_path, "python3 server.py 8080", luc) is None
	other = tmp_path / "other"
	(other / "tests").mkdir(parents=True)
	subprocess.run(["git", "init", "-q", str(other)], check=True)
	assert decision(hook, monkeypatch, tmp_path, "node tests/test-x.mjs  # rig: skip quick", other) is None
	assert decision(hook, monkeypatch, tmp_path, "node tests/test-x.mjs", other)["permissionDecision"] == "deny"


# The download of 20 December 2026: curl wrote 226 MB/s to the disk beside another session's run
DOWNLOAD = ("ssh evo-x2 'cd ~/x/img && curl -sSfO https://cloud-images.ubuntu.com/noble/current/"
	"noble-server-cloudimg-amd64.img'  # rig: skip a download, no CPU load")


def test_a_large_download_is_held_until_the_rig_is_checked(hook, monkeypatch, tmp_path):
	d = decision(hook, monkeypatch, tmp_path, DOWNLOAD, tmp_path)
	assert d["permissionDecision"] == "deny"
	why = d["permissionDecisionReason"]
	assert "does not excuse" in why and len(why.splitlines()) == 2
	# what the refusal says to do passes, as it is written there, for a Linux and a Windows machine
	check = re.search(r"`(ssh evo-x2 .*?) && <this command>`", why).group(1)
	assert check == "ssh evo-x2 '~/sleap-bench/rig.sh status' | grep '^rig free'"
	assert decision(hook, monkeypatch, tmp_path, check + " && " + DOWNLOAD, tmp_path) is None
	win = "ssh chronicrecord 'curl.exe -s -o C:\\x\\a.zip https://x.org/a.zip'"
	why = decision(hook, monkeypatch, tmp_path, win, tmp_path)["permissionDecisionReason"]
	check = re.search(r"`(ssh chronicrecord .*?) && <this command>`", why).group(1)
	assert "rig.py status" in check
	assert decision(hook, monkeypatch, tmp_path, check + " && " + win, tmp_path) is None


def test_an_error_in_judging_transfers_leaves_the_rest_of_the_hook_working(hook, monkeypatch, tmp_path):
	def broken(*args, **kwargs):
		raise RuntimeError("broken")
	monkeypatch.setattr(hook, "large_transfer", broken)
	assert decision(hook, monkeypatch, tmp_path, DOWNLOAD, tmp_path) is None
	d = decision(hook, monkeypatch, tmp_path, TRAIN.replace("linuxbox", "evo-x2"), tmp_path)
	assert d["permissionDecision"] == "deny"


@pytest.fixture
def checkout(tmp_path):
	"""A main checkout (not a worktree) holding a copy of hooks/, and a target path for the link."""
	repo = tmp_path / "repo"
	shutil.copytree(HOOKS, str(repo / "hooks"))
	subprocess.run(["git", "init", "-q", str(repo)], check=True)
	return repo, tmp_path / "home" / ".claude" / "hooks" / "rig-lock-check.py"


def install(repo, target, *args):
	env = dict(os.environ, HOOK_TARGET=str(target))
	return subprocess.run(["bash", str(repo / "hooks" / "install.sh")] + list(args), env=env, capture_output=True,
		text=True, timeout=60)


def src(repo):
	return os.path.realpath(str(repo / "hooks" / "rig-lock-check.py"))


@posix
def test_install_links_and_check_says_so(checkout):
	repo, target = checkout
	assert install(repo, target, "--check").returncode == 1
	r = install(repo, target)
	assert r.returncode == 0, r.stderr
	assert os.readlink(str(target)) == src(repo)
	assert "no rig-hosts.txt" in r.stdout
	(target.parent / "rig-hosts.txt").write_text("labpc win\n")
	assert "rig-hosts.txt" not in install(repo, target, "--check").stdout
	r = install(repo, target, "--check")
	assert r.returncode == 0 and "linked" in r.stdout
	assert install(repo, target).returncode == 0  # again: nothing to do
	assert sorted(os.listdir(str(target.parent))) == ["rig-hosts.txt", target.name]


@posix
def test_install_keeps_an_identical_file_as_a_backup(checkout):
	repo, target = checkout
	target.parent.mkdir(parents=True)
	shutil.copyfile(src(repo), str(target))
	r = install(repo, target)
	assert r.returncode == 0, r.stderr
	assert os.readlink(str(target)) == src(repo)
	baks = [n for n in os.listdir(str(target.parent)) if n.startswith(target.name + ".bak-")]
	assert len(baks) == 1


@posix
def test_install_refuses_a_file_that_differs_unless_forced(checkout):
	repo, target = checkout
	target.parent.mkdir(parents=True)
	target.write_text("# a live edit not in the repository\n")
	r = install(repo, target)
	assert r.returncode == 1 and "differs" in r.stderr
	assert not target.is_symlink() and target.read_text() == "# a live edit not in the repository\n"
	r = install(repo, target, "--force")
	assert r.returncode == 0, r.stderr
	assert os.readlink(str(target)) == src(repo)
	baks = [n for n in os.listdir(str(target.parent)) if n.startswith(target.name + ".bak-")]
	assert len(baks) == 1 and (target.parent / baks[0]).read_text() == "# a live edit not in the repository\n"


@posix
def test_install_refuses_from_a_worktree(checkout, tmp_path):
	repo, target = checkout
	git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t"]
	subprocess.run(git + ["add", "hooks"], check=True)
	subprocess.run(git + ["commit", "-qm", "hooks"], check=True)
	wt = tmp_path / "wt"
	subprocess.run(git + ["worktree", "add", "-q", str(wt)], check=True)
	r = install(wt, target)
	assert r.returncode == 1 and "worktree" in r.stderr
	assert not os.path.lexists(str(target))
