"""Claude Code's rig-lock hook (hooks/rig-lock-check.py): its own self-test, the local file of lab machines it reads,
and hooks/install.sh, which links the live hook to a checkout's copy. None runs rig.py or looks at the machine's
load, so they are not marked 'alone'."""
import importlib.util, json, os, re, shutil, subprocess, sys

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
	# 139 when it came into this repository; 29 more for LUC3D tests and the marker, 79 for large transfers, 119 for
	# wrappers, scripts and the marker while the rig is held (fewer on Windows, which has no flock)
	assert int(m.group(2)) >= (368 if sys.platform != "win32" else 334)


def make_luc3d(root):
	"""A LUC3D checkout by its layout: index.html, pose/, ui/, tests/e2e/."""
	for d in ("pose", "ui", os.path.join("tests", "e2e")):
		(root / d).mkdir(parents=True)
	(root / "index.html").write_text("")
	return root


def decision(hook, monkeypatch, tmp_path, command, cwd):
	"""What the hook's main() prints for a Bash command run in cwd, as if on this Mac with rig.py installed."""
	import io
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


# --- the marker, the lock and what a script runs -----------------------------------------------------------------

RUN = "python -m pytest -q x.py"
MARKED = RUN + "  # rig: skip light"
HOLDER = """import os, sys
import rig
lock = rig.Flock()
lock.acquire("someone", "screen-test", True)
lock.record("screen-test-1", os.getpid())
print("held", flush=True)
sys.stdin.read()
"""


@pytest.fixture
def held(hook, tmp_path):
	"""This Mac's rig (tmp_path/rig, where decision() looks), held as rig.py itself holds it: its own lock class, in
	another process. Call it to let go."""
	pytest.importorskip("fcntl")
	root = tmp_path / "rig"
	root.mkdir()
	p = subprocess.Popen([sys.executable, "-c", HOLDER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
		env=dict(os.environ, RIG_ROOT=str(root), PYTHONPATH=os.path.dirname(HOOKS)))
	assert p.stdout.readline() == "held\n"

	def let_go():
		p.stdin.close()
		p.wait(20)
	yield let_go
	if p.poll() is None:
		let_go()


def test_while_the_rig_is_held_the_marker_excuses_no_run_here(hook, held, monkeypatch, tmp_path):
	go = lambda command: decision(hook, monkeypatch, tmp_path, command, tmp_path)
	for command in (MARKED, RUN, "nice -n 15 " + MARKED):
		d = go(command)
		assert d["permissionDecision"] == "deny"
		why = d["permissionDecisionReason"]
		assert "someone screen-test since " in why and "rigpid" not in why  # who holds it
		assert "rig.sh run --log-dir <folder> <session name> <tag> -- <command>" in why  # how to queue
		assert "# rig: skip <why>" not in why and "excuses no run" in why  # the marker is not suggested
	# under the lock, on a lab machine, and what is no run: as before
	assert go("~/sleap-bench/rig.sh run --log-dir l me t -- " + RUN) is None
	assert go(TRAIN.replace("linuxbox", "evo-x2") + "  # rig: skip light") is None
	for command in ("git status", "gh pr view 3", "ruff check .", "~/sleap-bench/rig.sh status", "cat tests/test_x.py",
			"python3 - <<'EOF'\np = 'tests/test_x.py'\nopen(p, 'a').write('import pytest')\nEOF"):
		assert go(command) is None
	held()
	assert go(MARKED) is None  # let go: the marker works again
	assert "# rig: skip <why>" in go(RUN)["permissionDecisionReason"]


@posix
def test_a_killed_rig_py_whose_job_runs_on_still_holds_the_rig(hook, monkeypatch, tmp_path):
	rig = tmp_path / "rig"
	rig.mkdir()
	(rig / ".rig.lock").write_text("")
	line = "someone t since 2026-12-27 20:24:58 rigpid=1 job=t-1 pid=%d pidstart=1\n"
	(rig / "RIG_BUSY").write_text(line % os.getpid())
	assert decision(hook, monkeypatch, tmp_path, MARKED, tmp_path)["permissionDecision"] == "deny"
	ended = subprocess.Popen([sys.executable, "-c", ""])
	ended.wait()
	(rig / "RIG_BUSY").write_text(line % ended.pid)  # stale
	assert decision(hook, monkeypatch, tmp_path, MARKED, tmp_path) is None


def test_only_the_owner_can_let_a_run_start_beside_a_held_rig(hook, held, monkeypatch, tmp_path):
	monkeypatch.setattr(hook, "RIG", str(tmp_path / "rig"))
	def go(mode, command=RUN + "  # rig: ask-owner they said it may"):
		return hook.decide({"tool_input": {"command": command}, "cwd": str(tmp_path), "permission_mode": mode}, 0)
	for mode in ("default", "acceptEdits", "plan", "auto"):
		answer, why = go(mode)
		assert answer == "ask" and "someone screen-test" in why  # Claude Code asks them, in its own prompt
	for mode in ("bypassPermissions", "dontAsk", "a mode of a later version", None):  # nobody would see the question
		assert go(mode)[0] == "deny"
	luc = make_luc3d(tmp_path / "luc3d")
	assert go("auto", "cd %s && node tests/test-x.mjs  # rig: ask-owner" % luc.as_posix())[0] == "deny"


@posix
def test_the_marker_is_for_a_minute_of_runs_in_half_an_hour(hook, monkeypatch, tmp_path):
	"""19 runs of 20 s, one every 50 s (a real series, which nothing noticed), on a simulated clock."""
	monkeypatch.setattr(hook, "RIG", str(tmp_path))  # no RIG_BUSY: free
	log, done, let_through = tmp_path / "s.jsonl", [], []
	data = {"tool_input": {"command": MARKED}, "cwd": str(tmp_path), "transcript_path": str(log)}
	def at(now):
		log.write_text(hook.transcript([(now - t, 20, MARKED) for t in done], now))
		os.utime(str(log), (now, now))
		return hook.decide(data, now)
	for k in range(19):
		now = hook.T0 + 50 * k
		r = at(now)
		if r is None:
			done.append(now)
			let_through.append(k)
	assert let_through == [0, 1, 2]
	assert r[0] == "deny" and "took 60 s" in r[1] and "it is free" not in r[1] and "which is free" in r[1]
	assert at(hook.T0 + 1700)[0] == "deny"
	assert at(hook.T0 + 1815) is None  # part of the first run is out of the window


@posix
def test_runs_of_a_sessions_helper_agents_count_as_its_own(hook, monkeypatch, tmp_path):
	monkeypatch.setattr(hook, "RIG", str(tmp_path))
	(tmp_path / "s.jsonl").write_text(hook.transcript([(500, 30, MARKED)]))
	agents = tmp_path / "s" / "subagents"
	agents.mkdir(parents=True)
	data = {"tool_input": {"command": MARKED}, "cwd": str(tmp_path), "transcript_path": str(tmp_path / "s.jsonl")}
	assert hook.decide(data, hook.T0) is None
	(agents / "agent-a.jsonl").write_text(hook.transcript([(400, 40, MARKED)]))
	for p in (tmp_path / "s.jsonl", agents / "agent-a.jsonl"):
		os.utime(str(p), (hook.T0, hook.T0))
	assert hook.decide(data, hook.T0)[0] == "deny"


def test_a_real_transcripts_runs_are_measured(hook):
	"""tests/data/bash-calls.jsonl: Claude Code's own records of two marked calls, their text blanked. The time a call
	waited for permission isn't the run's, and a background call ends with its notification."""
	path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "bash-calls.jsonl")
	runs = hook.marked_runs(path, 0)
	took = {i: round(end - start, 1) for i, (start, end, command, cwd) in runs.items()}
	assert took == {"toolu_foreground": 9.7, "toolu_background": 207.8}
	now = hook.seconds_of("2026-12-28T01:16:00.000Z")
	assert round(hook.light_seconds({"transcript_path": path}, now)) == 10  # the background one was days before


def test_a_transcript_that_cannot_be_read_stops_nothing(hook, monkeypatch, tmp_path):
	monkeypatch.setattr(hook, "RIG", str(tmp_path))
	(tmp_path / "s.jsonl").write_text('{"type":"assistant","name":"Bash" "tool_use" rig: broken\n')
	for path in (str(tmp_path / "s.jsonl"), str(tmp_path / "none.jsonl"), None):
		assert hook.decide({"tool_input": {"command": MARKED}, "cwd": str(tmp_path), "transcript_path": path}, 0) is None


def test_only_the_end_of_a_long_transcript_is_read(hook, tmp_path):
	log = tmp_path / "s.jsonl"
	filler = json.dumps({"type": "user", "timestamp": "2026-12-01T00:00:00.000Z", "message": "x" * 1000}) + "\n"
	log.write_text(filler * 20000 + hook.transcript([(100, 20, MARKED)]))
	lines = hook.tail_since(str(log), hook.T0 - 1800)
	assert sum(map(len, lines)) < 3 << 20
	assert len(hook.marked_runs(str(log), hook.T0 - 1800)) == 1


def test_a_script_is_judged_by_what_it_runs(hook, monkeypatch, tmp_path):
	"""A scratch script that imports a project's tests and runs them many times, as python <script> <from> <to>."""
	(tmp_path / "tests").mkdir()
	(tmp_path / "tests" / "test_x.py").write_text("def test_a(): pass\n")
	script = tmp_path / "scratch" / "search.py"
	script.parent.mkdir()
	script.write_text("import sys\nsys.path.insert(0, 'tests')\nimport test_x\nfor i in range(*map(int, sys.argv[1:])):\n"
		"\ttest_x.test_a()\n")
	command = "nice -n 15 python %s 7 12" % script.as_posix()
	d = decision(hook, monkeypatch, tmp_path, command, tmp_path)
	assert d["permissionDecision"] == "deny" and "search.py, which imports the test module test_x" in d["permissionDecisionReason"]
	assert decision(hook, monkeypatch, tmp_path, "~/sleap-bench/rig.sh run --log-dir l me t -- " + command, tmp_path) is None
	script.write_text("import json, sys\nprint(json.dumps(sys.argv), 'import test_x')\n")
	assert decision(hook, monkeypatch, tmp_path, command, tmp_path) is None


def test_an_error_in_reading_a_script_leaves_the_names_judged(hook, monkeypatch, tmp_path):
	def broken(*args, **kwargs):
		raise RuntimeError("broken")
	monkeypatch.setattr(hook, "python_here", broken)
	assert decision(hook, monkeypatch, tmp_path, RUN, tmp_path)["permissionDecision"] == "deny"
	assert decision(hook, monkeypatch, tmp_path, "python x.py", tmp_path) is None


def test_an_error_in_reading_a_script_or_the_lock_lets_the_command_run(tmp_path):
	"""The hook as Claude Code starts it, with its script reader and its lock reader broken."""
	(tmp_path / "rig.py").write_text("")
	code = open(HOOK, encoding="utf-8").read().replace('sys.platform != "darwin"', "False")
	for name, command in (("def python_file(", "python x.py"), ("def rig_holder(", MARKED)):
		assert name in code
		broken = tmp_path / "hook.py"
		broken.write_text(re.sub(re.escape(name) + r"[^\n]*\n", lambda m: m.group(0) + "\traise RuntimeError('broken')\n", code),
			encoding="utf-8")
		r = subprocess.run([sys.executable, str(broken)], input=json.dumps({"tool_name": "Bash", "tool_input": {
			"command": command}, "cwd": str(tmp_path)}), capture_output=True, text=True, timeout=60,
			env=dict(os.environ, RIG_ROOT=str(tmp_path)))
		assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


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
