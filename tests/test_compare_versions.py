"""scripts/compare-versions.py: two versions of rig.py look at the same moments, each by its own code and its own rule."""

import importlib.util, os, re, shutil, subprocess, sys, types

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, LOCK_DIR)
from test_rig import rig  # noqa: E402, F401 (rig: the fixture)

SCRIPT = os.path.join(LOCK_DIR, "scripts", "compare-versions.py")
pytestmark = pytest.mark.alone  # rig.py looks at every process on the machine


def compare(*args):
	return subprocess.run([sys.executable, SCRIPT] + [str(a) for a in args], capture_output=True, text=True, timeout=120)


@pytest.fixture
def changed(tmp_path):
	"""changed(code): a folder with this rig.py and code after it, as a version that counts something else."""
	def make(code):
		for name in ("rig.py", "rig_windows.py", "rig_macos.py"):
			shutil.copy(os.path.join(LOCK_DIR, name), str(tmp_path))
		text = (tmp_path / "rig.py").read_text(encoding="utf-8").split('\nif __name__ == "__main__":')[0]
		(tmp_path / "rig.py").write_text(text + "\n" + code, encoding="utf-8")
		return tmp_path
	return make


# Whatever the machine does, this version sees 9 cores more, from a program that can't be named
SEES_MORE = '''
class Watch(Watch):
	def sample(self):
		users, load = super().sample()
		if load is None:
			return users, None
		p = Proc()
		p.pid, p.kinds, p.cmd, p.start = 0, set(), "[nobody]", None
		return users, load._replace(cpu=load.cpu + 9, rest_cpu=load.rest_cpu + 9, top=[(9.0, 0.0, p)])
def cmdline(p):
	return p.cmd
'''


def test_each_version_judges_the_same_looks_by_its_own_code(changed):
	# Limits no machine reaches by itself: only the changed version's 9 cores do
	r = compare(LOCK_DIR, changed(SEES_MORE), "--seconds", "2", "--every", "0.5", "--cpu", "8.5", "--io", "100000")
	assert r.returncode == 0, r.stderr
	first, second = r.stdout.splitlines()
	assert first.startswith("first (") and "of no named program 9.00 most" not in first, first
	assert "of no named program 9.00 most; its load would end a run RIG_CONTAMINATED (load outside the job in" in second, second
	looks = [int(re.search(r"\): (\d+) looks", line).group(1)) for line in (first, second)]
	assert looks[0] == looks[1] >= 3
	assert first.split()[1] != second.split()[1], "both lines name the same version"


# A version that couldn't measure the load at its third look, as rig.py can't at one too soon after the last (MIN_LOOK)
MISSES_ONE = '''
class Watch(Watch):
	taken = 0
	def sample(self):
		self.taken += 1
		users, load = super().sample()
		return users, None if self.taken == 3 else load
'''


@pytest.mark.parametrize("order", [1, -1], ids=["second-misses", "first-misses"])
def test_a_moment_only_one_version_measured_counts_for_neither(changed, order):
	# On a slow Windows machine of GitHub's the two had 4 looks and 3, and so not the same moments
	r = compare(*[LOCK_DIR, changed(MISSES_ONE)][::order], "--seconds", "2", "--every", "0.5")
	assert r.returncode == 0, r.stderr
	looks = [int(re.search(r"\): (\d+) looks", line).group(1)) for line in r.stdout.splitlines()]
	assert len(looks) == 2 and looks[0] == looks[1] >= 2, r.stdout


def test_a_slow_look_is_not_followed_by_one_too_soon(monkeypatch, capsys):
	# On simulated time: the first version's looks take 0.6 s and 0 s in turn, with 0.5 s between looks. Straight after a slow
	# one, the second version would look again 0.05 s after its last, which measures no load (rig.py's MIN_LOOK, 0.2 s)
	spec = importlib.util.spec_from_file_location("compare_versions", SCRIPT)
	script = importlib.util.module_from_spec(spec)
	spec.loader.exec_module(script)
	clock, missed, counted = [0.0], [], []

	class Side:
		def __init__(self, folder, args):
			self.folder, self.last, self.looks = folder, None, 0
			self.rig = types.SimpleNamespace(version=lambda folder: folder)

		def look(self):
			now, last, self.last = clock[0], self.last, clock[0]
			clock[0] += 0.05 if self.folder == "second" else 0.6 * (self.looks % 2 == 0)
			self.looks += 1
			if last is not None and now - last < 0.2:
				missed.append((self.folder, now))
			return "load" if last is not None and now - last >= 0.2 else None

		def add(self, load):
			counted.append(self.folder)

		def text(self):
			return ""
	monkeypatch.setattr(script, "Side", Side)
	monkeypatch.setattr(script.time, "monotonic", lambda: clock[0])
	monkeypatch.setattr(script.time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s))
	monkeypatch.setattr(sys, "argv", [SCRIPT, "first", "second", "--seconds", "10", "--every", "0.5"])
	script.main()
	assert not missed, "too soon after the last: %s" % missed
	assert counted.count("first") == counted.count("second") >= 10


INSIDE = '''
import argparse, importlib.util, os, sys
spec = importlib.util.spec_from_file_location("compare_versions", sys.argv[1])
compare = importlib.util.module_from_spec(spec)
spec.loader.exec_module(compare)
side = compare.Side(sys.argv[2], argparse.Namespace(cpu=2.0, io=50.0, strict=False))
print("LEFT OUT", *sorted(side.watch.me - {os.getpid()}), "of", os.environ.get("RIG_JOB"))
'''


@pytest.mark.skipif(not sys.platform.startswith(("linux", "darwin")), reason="rig.py leaves out what started it on Windows")
def test_the_rig_py_whose_run_it_is_in_is_left_out(rig):
	# It looks at every process every 2 s, as this does: its CPU is no load of the machine's
	r = rig("run", "tester", "compare", "--", sys.executable, "-c", INSIDE, SCRIPT, LOCK_DIR)
	pid, job = re.search(r"^LEFT OUT (\d+) of (\S+)$", r.stdout, re.M).groups()
	assert job == "compare-" + pid, r.stdout
	alone = subprocess.run([sys.executable, "-c", INSIDE, SCRIPT, LOCK_DIR], capture_output=True, text=True,
		env={k: v for k, v in os.environ.items() if k != "RIG_JOB"})
	assert re.search(r"^LEFT OUT of None$", alone.stdout, re.M), alone.stdout + alone.stderr


def test_a_folder_without_a_rig_py_is_refused(tmp_path):
	r = compare(LOCK_DIR, tmp_path, "--seconds", "1")
	assert r.returncode == 1 and "no rig.py in" in r.stderr and not r.stdout
