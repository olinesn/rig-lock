import contextlib, os, subprocess, sys, sysconfig

import pytest

# rig.py notes a CPU held below its top clock (cpufreq, rig.cpu_clock) on a run's last line. The tests' runs
# shouldn't depend on the machine running them (a rig with boost off, a CI runner with cpufreq): by default
# they read a folder that isn't there, so no CPU note; tests/test_rig_cpu.py gives its own (RIG_CPU_SYSFS).
os.environ.setdefault("RIG_CPU_SYSFS", os.path.join(os.path.dirname(os.path.abspath(__file__)), "no-cpufreq-here"))
# Nor on what other tests wrote and Linux has yet to put on the disk, which a run waits for (rig.write_out): by default
# none is known of; tests/test_rig_false_clean.py reads the real count
os.environ.setdefault("RIG_MEMINFO", os.path.join(os.path.dirname(os.path.abspath(__file__)), "no-meminfo-here"))


def pytest_configure(config):
	config.addinivalue_line("markers", "alone: uses the whole machine (rig.py looks at every process on it, and its CPU "
		"and disk load), so it runs with no other test beside it: not on pytest-xdist's workers")


def pytest_collection_modifyitems(config, items):
	# Run in parallel (pytest -n, pytest-xdist), the other workers are Python processes that the 'alone' tests' rig.py
	# would see as foreign GPU users (on Windows every python.exe counts) and as CPU load. There they are skipped; run
	# them on one worker: pytest tests
	if not os.environ.get("PYTEST_XDIST_WORKER"):
		return
	skip = pytest.mark.skip(reason="runs alone, not beside other tests: pytest -m alone tests")
	for item in items:
		if item.get_closest_marker("alone"):
			item.add_marker(skip)


@contextlib.contextmanager
def processes_ended(grace=10):
	"""Every process started with subprocess.Popen (subprocess.run's too) inside the block, if still running at its
	end, is ended then: terminated (SIGTERM, on which rig.py ends its job and logs RIG_ABORTED; on Windows it ends the
	process outright), and killed if it is still there grace seconds later. Yields the list of processes started."""
	started, before = [], subprocess.Popen

	class Popen(before):
		def __init__(self, *args, **kwargs):
			super().__init__(*args, **kwargs)
			started.append(self)

	subprocess.Popen = Popen
	try:
		yield started
	finally:
		subprocess.Popen = before
		left = [p for p in started if p.poll() is None]
		for p in left:
			p.terminate()
		for p in left:
			try:
				p.wait(grace)
			except subprocess.TimeoutExpired:
				p.kill()
				p.wait()


@pytest.fixture(autouse=True)
def no_process_left_running():
	# A test that fails between starting a process and waiting for it (a wait that timed out, an assert) would leave
	# it running after the tests. A rig.py run left waiting (for the rig, or for the machine to be quiet) then waits
	# for ever, and every rig.py install on the machine refuses to run beside it
	with processes_ended():
		yield


def interpreter():
	"""The program that runs Python code when sys.executable starts, which is the name rig.py sees for it (its
	command line's first word, or on macOS ps's program). A macOS framework build's sys.executable (Homebrew's,
	python.org's, the Command Line Tools') is a launcher that starts the interpreter inside Python.app in its
	place, with that path as its command's first word, whatever the launcher was called: its process is named
	Python, and a link to the launcher can't give it another name, as a link to the interpreter can."""
	if sys.platform == "darwin" and sysconfig.get_config_var("PYTHONFRAMEWORK"):
		app = os.path.join(sys.base_prefix, "Resources", "Python.app", "Contents", "MacOS")
		found = os.listdir(app) if os.path.isdir(app) else []
		if len(found) == 1:
			return os.path.join(app, found[0])
	return sys.executable
