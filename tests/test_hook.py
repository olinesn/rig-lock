"""Claude Code's rig-lock hook (hooks/rig-lock-check.py): its own self-test, and hooks/install.sh, which links the live
hook to a checkout's copy. Neither runs rig.py or looks at the machine's load, so they are not marked 'alone'."""
import os, re, shutil, subprocess, sys

import pytest

HOOKS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hooks")
HOOK = os.path.join(HOOKS, "rig-lock-check.py")

posix = pytest.mark.skipif(sys.platform == "win32", reason="install.sh is bash and makes a symlink: macOS only in use")


def test_self_test_passes_every_case():
	r = subprocess.run([sys.executable, HOOK, "--self-test"], capture_output=True, text=True, timeout=120)
	assert r.returncode == 0, r.stdout + r.stderr
	m = re.search(r"^(\d+) of (\d+) cases right$", r.stdout, re.M)
	assert m and m.group(1) == m.group(2), r.stdout
	assert int(m.group(2)) >= 139  # the cases it had when it came into this repository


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
	r = install(repo, target, "--check")
	assert r.returncode == 0 and "linked" in r.stdout
	assert install(repo, target).returncode == 0  # again: nothing to do
	assert os.listdir(str(target.parent)) == [target.name]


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
