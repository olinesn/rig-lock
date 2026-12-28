#!/usr/bin/env python3
"""compare-versions.py <folder> <folder> [--seconds 300]: what two versions of rig.py count beside a run, at the same moments.

For a change to what rig.py counts as load: how many more runs would end RIG_CONTAMINATED on this machine? Each folder
is an installed lock or a checkout of this repository. Both versions' watchers look from this one process, one right
after the other, with the machine's own background.json, and a moment counts only when both could measure it, so both
judge the same ones. Then it prints for each the load left outside, how much of it no program could be named for, and
what the load alone would end a run of this length with, by that version's own rule (LoadTrack).

Run it inside a rig run, so that no other session's job is beside it, on a machine that does what it does when nobody
uses it: a busy moment there says more than a quiet hour. It leaves itself out of the count, and the rig.py whose run
it is in, which looks at every process as often as it does. It only reads.
"""

import argparse, importlib, os, statistics, sys, time

MODULES = ("rig", "rig_windows", "rig_macos")


def version(folder):
	"""The rig module of one folder, with that folder's own rig_windows and rig_macos."""
	folder = os.path.abspath(folder)
	if not os.path.isfile(os.path.join(folder, "rig.py")):
		sys.exit("compare-versions.py: no rig.py in %s" % folder)
	for name in MODULES:
		sys.modules.pop(name, None)
	sys.path.insert(0, folder)
	try:
		return importlib.import_module("rig")
	finally:
		sys.path.remove(folder)
		for name in MODULES:
			sys.modules.pop(name, None)


def our_rig(rig):
	"""The pid of the rig.py whose run this is in, or None. A run's own watcher never counts itself; here it would be one more
	program outside. RIG_JOB is '<tag>-<its rig.py's pid>'."""
	pid = os.environ.get("RIG_JOB", "").rpartition("-")[2]
	procs, seen = rig.scan(), 0
	p = procs.get(os.getpid())
	while pid.isdigit() and p and seen < 64:  # only when this really descends from it
		if p.pid == int(pid):
			return p.pid
		p, seen = procs.get(p.ppid), seen + 1
	return None


class Side:
	"""One version, and what it saw."""

	def __init__(self, folder, args):
		self.folder, self.rig = folder, version(folder)
		background = self.rig.background_for(args)
		self.watch, self.track = self.rig.Watch(background=background), self.rig.LoadTrack(args, background)
		self.watch.me |= {our_rig(self.rig)} - {None}
		self.left, self.nameless = [], []

	def look(self):
		"""The load outside now, or None: at the first look, and at one too soon after the last (rig.py's MIN_LOOK)."""
		return self.watch.sample()[1]

	def add(self, load):
		self.track.add(load)
		self.left.append((load.rest_cpu, load.rest_io))
		self.nameless.append(sum(c for c, _, p in load.top if self.rig.cmdline(p).startswith("[")))

	def text(self):
		if not self.left:
			return "no look measured any load"
		counted, too_much, notes = self.track.verdict()
		word = "RIG_CONTAMINATED" if counted or too_much else "RIG_CLEAN_BACKGROUND" if "background" in self.track.states else "RIG_CLEAN"
		return "%d looks; left outside %.2f cores (median), %.2f most, %.0f MB/s most; of no named program %.2f most; its load would end a run %s%s" % (
			len(self.left), statistics.median(c for c, _ in self.left), max(c for c, _ in self.left), max(b for _, b in self.left),
			max(self.nameless), word, " (%s)" % "; ".join(notes) if notes else "")


def main():
	p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
	p.add_argument("folders", nargs=2, metavar="folder", help="a folder with one version's rig.py")
	p.add_argument("--seconds", type=float, default=300)
	p.add_argument("--every", type=float, default=2.0, help="seconds between looks (default 2, as rig.py's)")
	p.add_argument("--cpu", type=float, default=2.0, help="cores outside above which a look counts (default 2, as rig.py's)")
	p.add_argument("--io", type=float, default=50.0, help="the same in MB/s (default 50)")
	args = p.parse_args()
	sides = [Side(folder, args) for folder in args.folders]
	end = time.monotonic() + args.seconds
	while True:
		t = time.monotonic()
		loads = [side.look() for side in sides]
		if None not in loads:  # a moment only one could measure would make it two different sets of moments
			for side, load in zip(sides, loads):
				side.add(load)
		if t >= end:
			break
		# On a slow machine a look can take longer than the time between two: then half of it, so that the next isn't too soon
		time.sleep(max(args.every / 2, t + args.every - time.monotonic()))
	for name, side in zip(("first", "second"), sides):
		print("%s (%s): %s" % (name, side.rig.version(side.folder), side.text()))


if __name__ == "__main__":
	main()
