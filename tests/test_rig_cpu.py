"""rig.py and the CPU's top clock (cpufreq): a CPU with boost or turbo off, or a lowered top clock, is logged and
noted on a run's last line. A fake /sys/devices/system/cpu stands in for the real one (RIG_CPU_SYSFS), so these
run on any OS; the whole run needs Linux or macOS, like the other whole runs."""

import os, shutil, subprocess, sys

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RIG = os.path.join(LOCK_DIR, "rig.py")
sys.path.insert(0, LOCK_DIR)
import rig  # noqa: E402

procs = pytest.mark.skipif(not sys.platform.startswith(("linux", "darwin")), reason="rig.py reads /proc, or ps and libproc on macOS")


def sysfs(tmp_path, boost=None, policies=4, scaling=None, cpuinfo=None, amd=None, policy_boost=None, no_turbo=None):
	"""A fake /sys/devices/system/cpu: cpufreq's policy folders with their clocks (kHz), and its boost file if given."""
	root = tmp_path / "cpu"
	base = root / "cpufreq"
	base.mkdir(parents=True)
	if boost is not None:
		(base / "boost").write_text("%s\n" % boost)
	for i in range(policies):
		p = base / ("policy%d" % i)
		p.mkdir()
		for name, value in (("scaling_max_freq", scaling), ("cpuinfo_max_freq", cpuinfo), ("amd_pstate_max_freq", amd),
				("boost", policy_boost)):
			if value is not None:
				(p / name).write_text("%s\n" % value)
	if no_turbo is not None:
		(root / "intel_pstate").mkdir()
		(root / "intel_pstate" / "no_turbo").write_text("%s\n" % no_turbo)
	return str(root)


# The GMKtec EVO-X2 (Ryzen AI Max+ 395, amd-pstate-epp) as it read on 15 December 2026, and with boost on
def evo_boost_off(tmp_path):
	return sysfs(tmp_path, boost=0, scaling=3000000, cpuinfo=3000000, amd=5187500, policy_boost=0)


def evo_boost_on(tmp_path):
	return sysfs(tmp_path, boost=1, scaling=5187500, cpuinfo=5187500, amd=5187500, policy_boost=1)


def test_boost_off_is_seen_even_though_cpuinfo_max_drops_to_the_cap(tmp_path):
	state = rig.cpu_clock(evo_boost_off(tmp_path))
	assert state == {"cap": 3000000, "top": 5187500, "off": ["boost off"]}
	assert rig.cpu_capped(state)
	assert rig.cpu_text(state) == "CPU boost off: top clock 3.00 of 5.19 GHz"


def test_boost_on_is_no_note(tmp_path):
	state = rig.cpu_clock(evo_boost_on(tmp_path))
	assert not rig.cpu_capped(state)
	assert rig.cpu_text(state) == "CPU top clock 5.19 GHz"
	assert rig.cpu_note(state, state) is None


def test_boost_off_in_one_policy_only(tmp_path):
	# newer kernels have a boost file per policy as well; one core's off is a CPU held down
	root = sysfs(tmp_path, boost=1, scaling=5187500, cpuinfo=5187500, amd=5187500, policy_boost=1)
	with open(os.path.join(root, "cpufreq", "policy2", "boost"), "w") as f:
		f.write("0\n")
	assert rig.cpu_clock(root)["off"] == ["boost off"]


def test_a_jetson_has_no_boost_file(tmp_path):
	# no boost file, and no AMD file: the top clock is cpuinfo_max_freq; at full clock (MAXN) that's no note
	full = rig.cpu_clock(sysfs(tmp_path / "full", scaling=2201600, cpuinfo=2201600))
	assert full == {"cap": 2201600, "top": 2201600, "off": []} and not rig.cpu_capped(full)
	# a lower power mode lowers scaling_max_freq: a top clock lowered, noted
	low = rig.cpu_clock(sysfs(tmp_path / "low", scaling=1728000, cpuinfo=2201600))
	assert rig.cpu_capped(low) and rig.cpu_text(low) == "CPU top clock lowered: top clock 1.73 of 2.20 GHz"


# The lab's Raspberry Pi 3B (Debian 13, cpufreq-dt) as its cpufreq folder read on 21 December 2026, copied file by file
PI3B = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "pi3b-cpu")


def test_a_raspberry_pi_3b_reads_boost_0_but_has_no_boost_to_turn_on():
	# cpufreq-dt has a boost file on any board; the 3B lists no boost clocks, so its 0 is no CPU held down
	state = rig.cpu_clock(PI3B)
	assert state == {"cap": 1200000, "top": 1200000, "off": []}
	assert not rig.cpu_capped(state)
	assert rig.cpu_text(state) == "CPU top clock 1.20 GHz"
	assert rig.cpu_note(state, state) is None


def test_a_cpufreq_dt_board_with_boost_clocks_and_boost_0_is_boost_off(tmp_path):
	# the same board with a boost clock listed (as an overclocked or newer board would): its 0 is boost off
	root = tmp_path / "cpu"
	shutil.copytree(PI3B, str(root))
	(root / "cpufreq" / "policy0" / "scaling_boost_frequencies").write_text("1400000 \n")
	assert rig.cpu_clock(str(root))["off"] == ["boost off"]
	# and only the policy's file at 0 is enough, the global one at 1
	(root / "cpufreq" / "boost").write_text("1\n")
	assert rig.cpu_clock(str(root))["off"] == ["boost off"]
	# a global 0 with boost clocks listed but the policy's own at 1: still off, as before
	(root / "cpufreq" / "boost").write_text("0\n")
	(root / "cpufreq" / "policy0" / "boost").write_text("1\n")
	assert rig.cpu_clock(str(root))["off"] == ["boost off"]


def test_a_few_khz_below_the_top_is_not_capped(tmp_path):
	# a driver can round scaling_max_freq a little below cpuinfo_max_freq: within 2% is the top clock
	assert not rig.cpu_capped(rig.cpu_clock(sysfs(tmp_path, scaling=5100000, cpuinfo=5187500)))


def test_intel_turbo_off(tmp_path):
	state = rig.cpu_clock(sysfs(tmp_path, scaling=3400000, cpuinfo=3400000, no_turbo=1))
	assert rig.cpu_capped(state) and rig.cpu_text(state) == "CPU turbo off: top clock 3.40 GHz"


def test_no_cpufreq_is_not_known(tmp_path):
	# Windows, macOS, most virtual machines: nothing to say, and no note
	assert rig.cpu_clock(str(tmp_path / "nothing")) is None
	assert rig.cpu_note(None, None) is None
	assert rig.cpu_text(None) == "CPU top clock: not known (no cpufreq)"


def test_a_change_during_the_run_says_when(tmp_path):
	off, on = rig.cpu_clock(evo_boost_off(tmp_path / "off")), rig.cpu_clock(evo_boost_on(tmp_path / "on"))
	assert rig.cpu_note(off, off) == "CPU boost off: top clock 3.00 of 5.19 GHz"
	assert rig.cpu_note(on, off) == "CPU boost off: top clock 3.00 of 5.19 GHz (by the run's end)"
	assert rig.cpu_note(off, on) == "CPU boost off: top clock 3.00 of 5.19 GHz (at the run's start)"


def test_finish_puts_a_capped_cpu_on_the_last_line_and_keeps_the_verdict():
	lines = []
	counts = dict.fromkeys(rig.KINDS + ("desktop", "load", "lock"), 0)
	counts["desktops"], counts["cpu"] = "none", "CPU boost off: top clock 3.00 of 5.19 GHz"
	rig.finish(dict(counts), lines.append)
	assert lines == ["RIG_CLEAN (CPU boost off: top clock 3.00 of 5.19 GHz)"]
	# the note is no sighting: a contaminated run counts only what it saw, and says the CPU's state too
	counts["gpu"] = 1
	lines.clear()
	rig.finish(dict(counts), lines.append)
	assert lines[-1].startswith("RIG_CONTAMINATED (1 sightings: gpu 1,") and "CPU boost off" in lines[-1]
	assert "cpu" not in lines[-1].split(";")[0].split(":", 1)[1]  # not in the sightings' count
	# no note: the last line as before
	counts["gpu"], counts["cpu"] = 0, None
	lines.clear()
	rig.finish(dict(counts), lines.append)
	assert lines == ["RIG_CLEAN"]


@pytest.mark.alone
@procs
def test_a_run_logs_the_cpu_and_notes_boost_off(tmp_path):
	gpu = tmp_path / "fake-kfd"
	gpu.write_text("")
	env = dict(os.environ, RIG_ROOT=str(tmp_path / "root"), RIG_EXTRA="gpu=%s" % gpu, RIG_PERIOD="0.3",
		RIG_CPU="1000", RIG_IO="100000", RIG_CPU_SYSFS=evo_boost_off(tmp_path))
	for name in ("RIG_JOB", "RIG_TAG", "RIG_LOGDIR", "RIG_GPU", "RIG_WHOLE"):
		env.pop(name, None)
	os.makedirs(env["RIG_ROOT"])
	r = subprocess.run([sys.executable, RIG, "run", "tester", "cpu", "--", sys.executable, "-c", "import time; time.sleep(1)"],
		env=env, cwd=str(tmp_path), capture_output=True, text=True, timeout=60)
	assert r.returncode == 0, r.stdout + r.stderr
	log = (tmp_path / "cpu.rig.log").read_text()
	assert " CPU boost off: top clock 3.00 of 5.19 GHz\n" in log, log
	last = log.strip().splitlines()[-1].split(" ", 1)[1]
	assert last.startswith("RIG_CLEAN (") and "CPU boost off: top clock 3.00 of 5.19 GHz" in last, log
	s = subprocess.run([sys.executable, RIG, "status"], env=env, cwd=str(tmp_path), capture_output=True, text=True, timeout=60)
	assert "CPU boost off: top clock 3.00 of 5.19 GHz   (a CPU held below" in s.stdout, s.stdout + s.stderr
	# with boost on, the start line gives the top clock and the last line no CPU note
	env["RIG_CPU_SYSFS"] = evo_boost_on(tmp_path / "on")
	r = subprocess.run([sys.executable, RIG, "run", "tester", "cpu2", "--", "true"], env=env, cwd=str(tmp_path),
		capture_output=True, text=True, timeout=60)
	log = (tmp_path / "cpu2.rig.log").read_text()
	assert r.returncode == 0 and " CPU top clock 5.19 GHz\n" in log and "CPU" not in log.strip().splitlines()[-1], log
