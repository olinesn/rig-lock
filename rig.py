"""
One test at a time on a shared test machine: the lab's EVO-X2 (Linux) or the Dell Pro Max Slim
FCS1250 (Windows).

Several people, or several Claude sessions, run timing tests on the same
machine: campy recordings, campy-live, replays of recorded videos, sleap-nn
benchmarks and training. Two of them at once spoil each other's numbers, and
nobody notices unless something says so. rig.py is that something: a lock
every test takes, and a watch over everything a test can be spoiled by.

  rig.py status                                 who holds the rig, and who uses each device
  rig.py run [options] <owner> <tag> -- cmd...  wait for the rig, then run cmd holding it
  rig.py hold [options] <owner> <tag> <pid>     hold the rig for a job already running
  rig.py break                                  remove a lock nobody holds any more
  rig.py version                                this copy's version, and the installed one's
  rig.py install [--check] [--from <checkout>]  install this copy (a checkout's) as the rig's

run waits until the rig is free, nothing else uses the GPU, the cameras, the
video encoder or the trigger, no ephys acquisition program (SpikeGLX, Open
Ephys) runs, and nothing else loads the CPU or the disk; then it runs cmd.
Every 2 s while it runs, anything outside the job that uses one of those, or a
CPU or disk load outside the job above --cpu cores or --io MB/s, is logged to
<tag>.rig.log, whose last line says RIG_CLEAN, RIG_CLEAN_BACKGROUND or
RIG_CONTAMINATED, or RIG_UNSURE when nvidia-smi kept failing, so that nobody
knows who used the GPU. One look at a device user contaminates
a run; load has to last (--load-looks looks in a row, 2, or more than
--load-share of the run's looks, 0.2), and a machine's known background load
(RIG_ROOT/background.json: an IT security agent, each program with a CPU and
disk ceiling) makes it RIG_CLEAN_BACKGROUND instead, unless it covers more of the
run than that file allows. --strict (RIG_STRICT=1): every look above the limits
counts, background or not. A contaminated run's timings are not to be trusted:
run it again. Nor are those of a run stopped before its job ended (Ctrl-C,
SIGTERM, a hangup, an error in rig.py), whose last line says RIG_ABORTED, or of
one whose log has no RIG_ line at all (its rig.py was killed): trust only a last
line starting RIG_CLEAN, and only RIG_CLEAN itself under --strict. A
signal ignored when rig.py starts stays ignored: under nohup, a hangup (the
terminal or the ssh closing) stops neither rig.py nor its job. A closed output
(rig.py run ... | head, a cut ssh) doesn't stop it either: the log still gets
every line. With an NVIDIA GPU (nvidia-smi), the log also follows the GPU's clock
and why it is held down (its throttle reasons): the same GPU can run a test at
210 MHz or at 2,500.
On Linux it also logs the CPU's top clock (cpufreq), and a CPU held below it
(boost or turbo off, a lowered scaling_max_freq) is noted on the last line,
e.g. RIG_CLEAN (CPU boost off: top clock 3.00 of 5.19 GHz): every CPU-bound
step runs slower then, though the verdict stays the same.

On Linux (every process the user can see; other users' processes show only their CPU use):
  gpu      /dev/kfd                 GPU compute (ROCm: torch, sleap-nn)
           /dev/nvidia<N>, /dev/nvidia-uvm   an NVIDIA card (CUDA, drawing, encoding); and a CUDA
                                    program of any user's that nvidia-smi lists
           /dev/nvgpu/*, /dev/nvhost-*gpu   a Jetson's integrated GPU (CUDA on an AGX Orin)
  encoder  /dev/dri/renderD*        VA-API encoding (campy's ffmpegs); ROCm opens it too, and
                                    CUDA on a Jetson
           /dev/v4l2-nvenc          a Jetson's video encoder (GStreamer's nvv4l2h264enc/h265enc)
  camera   /dev/bus/usb/... of a FLIR camera (USB vendor 1e10), or libSpinnaker
           loaded (a process that can open, reset or enumerate the cameras)
  trigger  /dev/ttyACM*, /dev/ttyUSB*  the trigger Arduino
  ephys    a process named open-ephys* or spikeglx* (RIG_EPHYS_NAMES; by /proc/<pid>/comm, any user's)
  load     the CPU (cores) and disk (MB/s) used by everything outside the job
  desktop  a desktop drawing on the GPU (gnome-shell, Xwayland, Xorg, GNOME's gsd-xsettings,
           mutter-x11-frames and portal helper xdg-desktop-portal-gnome, ...; any user,
           the login screen too). run does not wait for it (it would not go away),
           but says in the log which was up, and a desktop outside the job that
           starts or ends during the run contaminates it (one the job starts, in
           a container of its own or not, is the job's).

On macOS (rig_macos.py beside this file says how each is seen; every user's CPU, through ps, but only this
user's processes' open files, disk and environment):
  trigger  /dev/cu.usbmodem*, /dev/cu.usbserial*, ... (and their /dev/tty.* names): a USB serial port
  ephys    a program named spikeglx* or open-ephys* (RIG_EPHYS_NAMES), a Windows one under Wine too
  load     the CPU (cores) and disk (MB/s) used by everything outside the job (disk: this user's processes)
  desktop  WindowServer, noted and never waited for
  gpu, encoder and camera are not watched (Metal, VideoToolbox and the cameras have no device files, and
  every app with a window draws on the GPU): status says so. The lock is the Linux one, a flock.

On Windows (rig_windows.py beside this file says how each is seen):
  gpu      a CUDA program (type C in nvidia-smi -q -d PIDS), or any python*.exe but another rig.py
           (see "Other rig.py processes" below)
  encoder  ffmpeg*.exe
  camera   a Spinnaker DLL loaded (PySpin, SpinView)
  trigger  a COM port open
  ephys    SpikeGLX*.exe or open-ephys*.exe running (RIG_EPHYS_NAMES): SpikeGLX (SpikeGLX_NISIM
           too) or the Open Ephys GUI. Running at all counts, recording or not: an unattended
           Neuropixels recording (an imec PCIe base station, a OneBox, NI DAQ cards) opens drivers
           rig.py can't name, so the program is what it looks for
  load     the CPU as on Linux. The disk: what all disks read and wrote (PhysicalDisk(_Total))
           less what the job's processes read and wrote, or what processes outside the job
           read and wrote if more, but never more than the disks moved (a program's reads and
           writes also count pipes, devices, the network and the file cache). The kernel's
           (System's) count no I/O of its own: the display driver charges it with every frame a
           job copies to the GPU.
  desktop  programs that draw on the GPU (type G or C+G: dwm.exe, explorer.exe, Task
           Manager, ...). Noted, not waited for; the log says when one starts or
           ends, but that doesn't contaminate the run, since Windows starts and
           ends some (WebView, search) by itself.

Other rig.py processes on Windows (status, a run waiting in line, hold, break, install, version) use
nothing, and never count. rig.py knows one by its command line, which it can't read for a python.exe
started over ssh (elevated) or by another user; so every rig.py, as it starts, also writes a marker,
RIG_ROOT/rig-processes/<pid>-<start> (and one for a venv's python.exe that started it), saying what it
was started to do (rig.py run, status, ...). A watching rig.py exempts a python.exe with a marker. One
with neither, started under RIG_MARK_WAIT s (5) ago, is held back for those seconds before it counts
(it may be a rig.py yet to write its marker); if it ends in them without a marker, it counts then.
install, which refuses while another run, hold or install runs or waits, reads the markers too. A
marker stays when its rig.py ends; each rig.py removes those of rig.py processes that ended over 10
min ago.

--allow ephys (RIG_ALLOW=ephys) on run or hold: ephys acquisition programs outside the job are
neither waited for nor counted, only logged (ALLOWED). For a real recording that pairs cameras with
SpikeGLX, such as campy-session's panel, which sets RIG_ALLOW=ephys when it takes the rig: the
lock still keeps tests away while it records, but SpikeGLX, started by hand beside it, mustn't keep
the panel from opening. --allow takes any of the kinds above, comma-separated.

A process belongs to the job when it carries the job's RIG_JOB in its
environment (everything the job starts does, even with setsid or nohup), is in
the job's session, or descends from the job (on Linux, rig.py adopts what the
job's processes leave behind when their parent ends, as their subreaper, so a
daemon that forks twice still descends from it); on Windows, when it is in the
job's Windows job object (everything the job starts is). A script can take
the rig itself by sourcing rig_guard.sh (bash) or rig_guard.ps1 (PowerShell)
first, which re-runs it under rig.py unless it is already part of the rig's
current job. Likewise rig.py run, inside the rig's current job, runs its command
at once, in that job, instead of waiting for the rig its own job holds.

Containers (Linux: Docker, Podman). A container's processes don't descend from
the job: the job runs a client (docker run, podman run, docker compose up,
docker build) and the engine (dockerd and containerd, or podman's conmon) starts
them. So rig.py, from when it holds the lock, follows each engine's events
(docker's API socket, podman events), and at each event that makes or starts a
container (created, connected to its network, started, restarted, a command run
in it) looks at the docker, podman and compose clients running then. A container
is the job's when a client of the job's (one by the rule above, or one running
in a container of the job's) could have made that event and no other client
could, or when it is labelled rig.job=<the job's RIG_JOB>; then every process in
it (by its cgroup, or by descent from its containerd-shim or conmon) is the
job's, with its load, the devices it opens and a desktop it draws. A container
no client was seen making (a detached podman run can end before Podman's event
comes) is the job's when its processes descend from the job's: as their
subreaper, rig.py adopts the conmon a podman run of the job's leaves behind, and
conmon starts the container's processes. So are docker's build steps while only
the job's clients build. Docker's old builder (all there is without its buildx
plugin) runs each step in a container that no client names: whoever builds that
way at that moment made it. The job's, too, are the engine's daemons (dockerd,
containerd, buildkitd, rootless networking) while the job's clients or
containers use them and no other client does; a client that only looks (docker ps, logs, stats,
inspect, events) doesn't count. Every other container is outside the job, as
before: one someone else made, one that was running when the run began (an
earlier run's too: restart it inside the job), one whose maker no client shows
and whose processes don't descend from the job (a program on docker's API: label
it), and every container of an engine whose events can't be followed and whose
processes don't descend from the job (the log's third line says why). A client
outside the job that runs a command in the job's container (docker exec) makes
it outside from then on. The log says which container is whose and why
(CONTAINER lines), and status marks the running job's containers
(RIG_ROOT/rig-containers/<job>.json, kept by its rig.py while it runs).

The lock. On Linux, a flock on RIG_ROOT/.rig.lock (~/sleap-bench), which the
kernel releases if rig.py dies, and RIG_BUSY saying who holds it (from the
moment its rig.py has the flock, while it waits for quiet too) and the process
id of its job: a rig.py that was killed (SIGKILL, the OOM killer) loses its
flock, but its job runs on, and the rig stays held until that ends. On Windows,
the file C:\\campy_data\\live\\gpu.lock (RIG_ROOT), created only if it is
absent and deleted when the run ends. It says who holds the rig, since when,
and the process ids of rig.py and of the job: a lock whose rig.py and job have
both ended counts as free, so a crash can't leave the rig locked. A gpu.lock
written by hand ("<who> <time>", as sessions did before rig.py ran on Windows)
is respected until whoever wrote it deletes it, or `rig.py break`. RIG_LOCK=file
uses the Windows lock on Linux too.

One GPU at a time (--gpu N, or RIG_GPU=N; the file lock only, so Windows, or RIG_LOCK=file). On a machine
with two or more NVIDIA GPUs, a run can hold one GPU alone, nvidia-smi's GPU N (rig.py status lists them),
instead of the whole machine. Its job sees only that GPU (CUDA_VISIBLE_DEVICES, set to the GPU's UUID), and a
run holding another GPU may run beside it. Its lock is RIG_ROOT/gpu<N>.lock (the same line as gpu.lock's),
and while any GPU is held alone, gpu.lock says so with a line of its own ('per-gpu 0+1 since ...', which
names every such job's job= and the rig.py or job processes that keep it held), so that whatever only knows
gpu.lock (rig_hold.ps1, the GPU queue of a Windows VM, an older rig.py, a guarded script's check for its
own job) sees the machine held, as before. A run without --gpu holds the whole machine, as always, and so
does one with --gpu and --whole (RIG_WHOLE=1) or --strict, which are for timings that must have the
machine to themselves; and so does --gpu where there is only one GPU, no nvidia-smi, the flock, or an
experiment machine (the job still sees only that GPU). What counts against a run holding GPU N: anything on
GPU N outside its job, the job of another GPU's run among them; anything outside both jobs, as always
(device users, and CPU and disk load as LoadTrack says); the other GPU's job using a camera, the trigger or
an ephys program (those are the machine's, not a GPU's); and its own job running CUDA on a GPU it doesn't
hold (WRONG GPU in the log, wrong-gpu on the last line). The other GPU's job, everything it starts
(by its RIG_JOB, by the processes its rig.py lists in gpu<N>.pids every look, or by descending from them or
from its rig.py) and its CPU and disk load don't count; which GPU a process runs CUDA on is nvidia-smi's
(-q -d PIDS, by GPU). A run that had such a job beside it at any look ends RIG_SHARED, not RIG_CLEAN: its
results stand, but the two shared the CPU, memory, disks and PCIe, so its timings are not a benchmark's.
Who waits, waits in line (RIG_ROOT/rig-queue, a ticket per waiting rig.py or rig_hold.ps1, oldest first):
a run takes what it waits for only once nobody earlier in line waits for the same GPU or for the whole
machine, so runs for single GPUs, one after another, can't keep a run for the whole machine waiting for
ever, and one for GPU 1 passes one waiting for GPU 0 (a free GPU stays idle while the whole machine is
waited for).

On an experiment machine (RIG_ROOT/experiment.json; docs/design/rig-fleet.md, section 5), where people
record experiments, run starts a test only when every Windows session (quser) has been idle 15+ min,
nothing outside it uses a device, the hour is allowed ("hours", default 22:00-06:00) and RIG_ROOT/PAUSE
isn't there (or its time has passed), and no ephys acquisition program runs; otherwise it exits 75 at once, never waiting in line. On Windows the
banner (rig_banner.ps1, started in the session by a Task Scheduler task; rig_experiment_setup.ps1 sets it
up) must show the test first. The test ends within 2 s, every process of it, when RIG_ROOT/STOP appears
(the banner's Stop button, the "Stop campy test" shortcut, keyboard or mouse input at the machine, an
unlock, a Remote Desktop connect, a logon), when anything outside it starts using the GPU, a camera, the
encoder or the trigger (campy, SpinView, a Python) or an ephys acquisition program starts (SpikeGLX, Open
Ephys), or when quser shows a session in use; the log's last
line is then RIG_STOPPED, run exits 75, and PAUSE keeps new tests away until 9 AM ("pause_until").
`rig.py allow --until <time> --reason <why> [--for <owner>]` opens the hours for one stretch (at most
12 h; RIG_ROOT/ALLOW) and lapses by itself, so nobody edits experiment.json and has to put it back; it waives
the hours only (not PAUSE, the idle rule, a device in use or the banner), a stop ends it, each run started
under it logs it, and `rig.py allow --end [--for <owner>]` ends it early. Each owner's override (--for, or
any owner) is its own line in ALLOW: allow and allow --end touch only their own (--end --all ends every one).

Installing and versions. Each machine runs one installed copy, in RIG_ROOT, which every
script calls (a checkout can be on any branch or commit, and every lock user on a
machine must run the same lock). Its version is a short hash of the eight files (rig.py,
rig_windows.py, rig_macos.py, rig_guard.sh, rig_guard.ps1, rig_hold.ps1, rig_banner.ps1, rig_desktop.ps1) with line
endings ignored, so the
same commit shows the same version on every machine; status (its second line) and every
rig.log say it. To
update, run the checkout's own copy: python <checkout>/rig.py install. It takes the rig
with --no-wait (exit 75 if busy, nothing changed), refuses while any other rig.py run, hold
or install, or rig_hold.ps1, is running or waiting (exit 75; on Windows a rig.py started over ssh is
known by its marker, see "Other rig.py processes"), backs the old files up to
RIG_ROOT/rig-backup/<old version>-<time>/, writes each new file beside the old one, checks
it, renames it into place, and records what it installed in RIG_ROOT/RIG_INSTALLED and
rig-install.log. Inside the rig's own job (an update script run under rig.py) it doesn't
wait for the rig that job holds. --check only says whether the installed copy differs
(exit 0 the same, 3 different). It refuses a checkout with uncommitted changes to these
files (--allow-dirty), or one older than what is installed (--allow-older). Files copied
from a checkout (not a git checkout themselves) can name their commit with --commit.

The Python standard library only. On Linux and macOS run it with /usr/bin/python3; on
Windows with any 64-bit Python 3.9 or newer (campy's own environment will do).
"""

import argparse, collections, contextlib, datetime, errno, fnmatch, hashlib, http.client, json, os, re, shlex, shutil, signal, socket
import subprocess, sys, threading, time, urllib.parse

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
LINUX = sys.platform.startswith("linux")
if WINDOWS:
	import msvcrt
	sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
	import rig_windows
else:
	import fcntl, pwd
if MACOS:
	sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
	import rig_macos

ROOT = os.path.expanduser(os.environ.get("RIG_ROOT", r"C:\campy_data\live" if WINDOWS else "~/sleap-bench"))
LOCK = os.path.join(ROOT, ".rig.lock")
INFO = os.path.join(ROOT, "RIG_BUSY")
PERIOD = float(os.environ.get("RIG_PERIOD", 2.0))  # s between looks
LAST_LOOK = min(0.5, PERIOD)  # s: the last look, as the job ends, covers at least this much
# Other files to watch as one of the kinds, e.g. RIG_EXTRA="trigger=/dev/ttyS0,gpu=/dev/nvidia0"
# (on Windows, NT device names: RIG_EXTRA="trigger=\Device\Serial0")
EXTRA = dict(reversed(kv.split("=", 1)) for kv in os.environ.get("RIG_EXTRA", "").split(",") if "=" in kv)
if MACOS:  # macOS gives an open file's real path (/private/var/..., not /var/...)
	EXTRA.update({os.path.realpath(path): kind for path, kind in list(EXTRA.items())})
KINDS = ("gpu", "encoder", "camera", "trigger", "ephys")
# Ephys acquisition programs (the "ephys" kind), by name: on Linux /proc/<pid>/comm (its first 15
# characters), on Windows the image name (rig_windows.EPHYS_NAMES, the same variable). Their PCIe and
# USB acquisition hardware (an imec base station, a OneBox, NI DAQ cards) opens devices rig.py has no
# names for, so the program running at all is what counts. RIG_EPHYS_NAMES (comma-separated
# patterns) replaces the list on a machine
EPHYS_NAMES = [s.strip().lower() for s in os.environ.get("RIG_EPHYS_NAMES", "spikeglx*,open-ephys*").split(",") if s.strip()]
# Desktops drawing on the GPU, by /proc/<pid>/comm (the kernel keeps its first 15 characters). A logged-in
# GNOME session also has two helpers that keep the GPU's render node open for as long as it runs:
# gsd-xsettings and mutter-x11-frames (comm "mutter-x11-fram"). At the login screen they run as gdm, whose
# open files rig.py can not see; logged in, they are the user's and would otherwise look like encoder users
# that never go away. So would GNOME's portal helper, xdg-desktop-portal-gnome, on any GNOME desktop: it
# draws the dialogs apps ask the desktop for (a file chooser, the screen-sharing picker; the capture itself
# runs in gnome-shell), opens the render node with the first one it draws, and keeps it until it ends. On
# the EVO-X2 (GNOME on Wayland) it did so partway through a run, and the next run waited until it was
# stopped. Its comm, "xdg-desktop-por", is also that of the other portals (xdg-desktop-portal itself and
# -gtk). Ubuntu's GNOME on a Jetson (an X11 session) adds two more that draw with the GPU: GNOME Software's
# background service, and the first-login wizard (comm "gnome-initial-s"). Raspberry Pi OS draws its desktop with
# labwc (wayfire before it): on the lab's Raspberry Pi 3B (Debian 13) labwc keeps the GPU's render node open for the
# whole session, which made every run wait for it as an encoder user that never goes away (21 December 2026)
DESKTOP = {"gnome-shell", "Xwayland", "Xorg", "Xvnc", "mutter", "kwin_wayland", "kwin_x11", "plasmashell",
	"sway", "weston", "Hyprland", "xfwm4", "TeamViewer", "gsd-xsettings", "mutter-x11-frames"[:15],
	"xdg-desktop-portal-gnome"[:15], "gnome-software", "gnome-initial-setup"[:15], "labwc", "wayfire"}
# Programs that open an NVIDIA card's files only to read its state (Linux, by comm)
GPU_MONITORS = {"nvidia-smi", "nvtop", "nvidia-persistenced"[:15], "nv-hostengine", "dcgm-exporter"}
FLIR_VENDOR = "1e10"
HZ = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
NO_WINDOW = 0x08000000 if WINDOWS else 0  # CREATE_NO_WINDOW: no console flashing up for nvidia-smi
JOBS = {}  # Windows: {job name: rig_windows.Job} of the job rig.py runs
HERE = os.path.dirname(os.path.abspath(__file__))
# The lock's files: installed together, and hashed together into its version
FILES = ("rig.py", "rig_windows.py", "rig_macos.py", "rig_guard.sh", "rig_guard.ps1", "rig_hold.ps1", "rig_banner.ps1",
	"rig_desktop.ps1")
# The kinds macOS gives rig.py no way to see (rig_macos.py), unless RIG_EXTRA names a file as one
UNWATCHED = ({"gpu", "encoder", "camera"} - set(EXTRA.values())) if MACOS else set()
STAMP = "RIG_INSTALLED"
# The repository the lock comes from (github.com/olinesn/rig-lock), as RIG_INSTALLED and install name it, unless the
# checkout's origin names another (source_repo). The lock was part of campy until 2026-11-22: a RIG_INSTALLED
# without a repo line came from a campy checkout.
REPO = "rig-lock"

def say(text):
	"""print, which a closed stdout can't stop. With rig.py run ... | head, or an ssh whose local end was
	cut, a print raises, and rig.py would end mid-run, its job still running. From then on what it says
	goes nowhere; its log still gets every line."""
	try:
		print(text, flush=True)
	except (OSError, ValueError):
		try:
			fd = os.open(os.devnull, os.O_WRONLY)
			os.dup2(fd, sys.stdout.fileno())
			os.close(fd)
		except (OSError, ValueError):
			sys.stdout = open(os.devnull, "w")

def device_kind(path, cameras):
	if path in EXTRA:
		return EXTRA[path]
	# An NVIDIA card: CUDA, and a program that draws or encodes with NVIDIA's driver, opens /dev/nvidia<N>; CUDA
	# /dev/nvidia-uvm too. Not /dev/nvidiactl: programs that only ask about the card open it (GPU_MONITORS)
	if path == "/dev/kfd" or re.match(r"/dev/nvidia(\d+|-uvm)$", path):
		return "gpu"
	# A Jetson (AGX Orin, JetPack 7.2): CUDA opens /dev/nvgpu/igpu0/ctrl (and /dev/nvmap, renderD128);
	# the GPU's other nodes are /dev/nvhost-*-gpu. The video encoder is /dev/v4l2-nvenc, which
	# NVIDIA's V4L2 plugin opens (the node itself is a stand-in: the plugin does the work)
	if path.startswith("/dev/nvgpu/") or (path.startswith("/dev/nvhost-") and path.endswith("gpu")):
		return "gpu"
	if path.startswith("/dev/dri/renderD") or path == "/dev/v4l2-nvenc":
		return "encoder"
	if re.match(r"/dev/tty(ACM|USB)\d+$", path) or (MACOS and rig_macos.SERIAL.match(path)):
		return "trigger"
	if path in cameras:
		return "camera"
	return None

def is_ephys(comm):
	"""Whether a Linux process's comm names an ephys acquisition program."""
	comm = comm.lower()
	return any(fnmatch.fnmatchcase(comm, pat[:15]) for pat in EPHYS_NAMES)

def ephys_programs():
	"""[(pid, name)] of every ephys acquisition program running, anyone's, found by name alone: cheap
	enough to ask before anything else (no nvidia-smi, no handle table)."""
	if WINDOWS:
		return sorted((row[0], row[2]) for row in rig_windows.process_table()
			if rig_windows.matches(row[2], rig_windows.EPHYS_NAMES))
	if MACOS:
		return sorted((p.pid, rig_macos.program_name(getattr(p, "exe", None) or first_word(p.cmd)))
			for p in scan().values() if "ephys" in p.kinds)
	out = []
	for name in os.listdir("/proc") if os.path.isdir("/proc") else ():
		if name.isdigit():
			try:
				with open("/proc/%s/comm" % name) as f:
					comm = f.read().strip()
			except OSError:
				continue
			if is_ephys(comm):
				out.append((int(name), comm))
	return sorted(out)

def flir_cameras():
	"""{'/dev/bus/usb/BBB/DDD': 'bus-port'} for every FLIR camera on USB."""
	out = {}
	base = "/sys/bus/usb/devices"
	for d in os.listdir(base) if os.path.isdir(base) else ():
		try:
			with open(os.path.join(base, d, "idVendor")) as f:
				if f.read().strip() != FLIR_VENDOR:
					continue
			bus = int(open(os.path.join(base, d, "busnum")).read())
			dev = int(open(os.path.join(base, d, "devnum")).read())
		except (OSError, ValueError):
			continue
		out["/dev/bus/usb/%03d/%03d" % (bus, dev)] = d
	return out

class Proc:
	# unsure (Windows): a python.exe whose command line can't be read and that has no rig.py marker (classify)
	# gpus: the GPUs (nvidia-smi's indexes) it runs CUDA on, when known; partner: the GPU whose run's job it is
	# in, for a run holding another GPU (Watch). Read both with getattr: they are set only where known
	# ctr (Linux): what it is to the container engines (container_of); client (Linux): a docker, podman or compose
	# client's command line (its words), else None. Also read with getattr
	# kids: the CPU s of its children that have ended and that it waited for, theirs included (a running count; Linux,
	# and macOS for this user's own), or None; brief: the cores of its load that were such children's (Watch.sample)
	__slots__ = ("pid", "ppid", "sid", "start", "cpu", "io", "kinds", "cmd", "job", "user", "exe", "unsure", "gpus", "partner",
		"ctr", "client", "kids", "brief")

def read_proc(pid, cameras):
	"""A Proc for pid, or None if it is gone or a kernel thread (Linux)."""
	p = Proc()
	p.pid = pid
	try:
		with open("/proc/%d/stat" % pid) as f:
			stat = f.read()
	except OSError:
		return None
	fields = stat[stat.rindex(")") + 2:].split()
	p.ppid, p.sid = int(fields[1]), int(fields[3])
	p.cpu, p.kids = (int(fields[11]) + int(fields[12])) / HZ, (int(fields[13]) + int(fields[14])) / HZ
	p.start = int(fields[19])
	if pid == 2 or p.ppid == 2 or fields[0] == "Z":  # kernel threads; zombies have ended
		return None
	try:
		with open("/proc/%d/cmdline" % pid, "rb") as f:
			p.cmd = " ".join(f.read().decode(errors="replace").replace("\0", " ").split())
	except OSError:
		p.cmd = ""
	if not p.cmd:
		p.cmd = "[" + stat[stat.index("(") + 1:stat.rindex(")")] + "]"
	p.kinds, p.io, p.job, p.user = set(), None, None, None
	comm = stat[stat.index("(") + 1:stat.rindex(")")]
	# A container's, a docker build step's or a container engine's (Containers); a container client's command line
	p.ctr = container_of(pid, comm, p.cmd)
	p.client = p.cmd.split() if comm in CONTAINER_CLIENTS and not p.cmd.startswith("[") else None
	if is_ephys(comm):  # by name: seen whoever runs it, before its open files (another user's are hidden)
		p.kinds.add("ephys")
	if comm in DESKTOP:
		p.kinds.add("desktop")
		try:
			p.user = pwd.getpwuid(os.stat("/proc/%d" % pid).st_uid).pw_name
		except (OSError, KeyError):
			pass
		return p
	try:
		fds = os.listdir("/proc/%d/fd" % pid)
	except OSError:
		return p  # another user's process: only its CPU use is visible
	for fd in fds:
		try:
			k = device_kind(os.readlink("/proc/%d/fd/%s" % (pid, fd)), cameras)
		except OSError:
			continue
		if k:
			p.kinds.add(k)
	if comm in GPU_MONITORS:
		p.kinds.discard("gpu")
	if "camera" not in p.kinds:
		try:
			with open("/proc/%d/maps" % pid) as f:
				if "libSpinnaker" in f.read():
					p.kinds.add("camera")
		except OSError:
			pass
	try:
		with open("/proc/%d/environ" % pid, "rb") as f:
			m = re.search(rb"(?:^|\0)RIG_JOB=([^\0]*)", f.read())
			p.job = m.group(1).decode() if m else None
	except OSError:
		pass
	try:
		with open("/proc/%d/io" % pid) as f:
			io = dict(line.split(": ") for line in f.read().splitlines())
			p.io = int(io["read_bytes"]) + int(io["write_bytes"])
	except (OSError, KeyError, ValueError):
		pass
	return p

# macOS: a process's command line and RIG_JOB ({(pid, start, program): (argv, job)}), read once per process:
# they don't change while the program runs (an exec changes its program)
MAC_ARGS = {}

def scan_macos():
	"""{pid: Proc} for every process on macOS (rig_macos.py): ps for all of them (pid, parent, CPU time,
	start, program); this user's own also show their open files, disk bytes and environment."""
	procs, me, args = {}, os.getuid(), {}
	# kernel_task is the kernel, as Linux's kernel threads; zombies have ended
	rows = [row for row in rig_macos.process_table() if row[0] != 0 and "Z" not in row[5]]
	usage, ended = rig_macos.settled_usage([row[0] for row in rows])  # another user's too: it may be a child of ours (sudo)
	for pid, ppid, uid, cpu, start, _, exe in rows:
		if pid in ended:
			continue
		p = Proc()
		p.pid, p.ppid, p.start, p.cpu, p.exe = pid, ppid, start or 0, cpu or 0.0, exe
		p.sid, p.kinds, p.io, p.job, p.user, p.cmd = rig_macos.getsid(pid), set(), None, None, None, exe
		argv = []
		if uid == me:
			key = (pid, start, exe)
			info = MAC_ARGS.get(key) or rig_macos.procargs(pid)
			if info:
				args[key] = info
				argv, env = info[:2]
				p.cmd = " ".join(" ".join(argv).split()) or exe
				p.job = rig_macos.job_of(env)
			p.io, p.kids = usage[pid]
		name = rig_macos.program_name(exe)
		if rig_macos.matches(name, EPHYS_NAMES) or (argv and rig_macos.matches(rig_macos.program_name(argv[0]), EPHYS_NAMES)):
			p.kinds.add("ephys")  # a Windows program under Wine: its process is Wine's, its first word the program
		if name in rig_macos.DESKTOP:
			p.kinds.add("desktop")
			try:
				p.user = pwd.getpwuid(uid).pw_name
			except KeyError:
				p.user = str(uid)
		elif uid == me:
			for path in rig_macos.open_paths(pid):
				k = device_kind(path, ())
				if k:
					p.kinds.add(k)
		procs[pid] = p
	MAC_ARGS.clear()
	MAC_ARGS.update(args)
	return procs

def scan(own=(), gpus=False):
	"""{pid: Proc} for every process. own: pids known to be the job's (Windows looks less at them). gpus: also
	which GPU each process runs CUDA on (Proc.gpus), from nvidia-smi; on Windows and Linux always (on Linux it also
	sees other users' programs, whose open files are hidden), on macOS only when asked (a run holding one GPU). On
	Linux and macOS a process nvidia-smi lists uses the GPU."""
	SMI_FAILED[0] = None
	if MACOS:
		procs = scan_macos()
	elif WINDOWS:
		procs = {}
		on_gpu, placed = gpu_snapshot()  # first, so nvidia-smi has ended before the processes are listed
		compute = {pid for pid, t in on_gpu.items() if "G" not in t}
		for pid, ppid, start, cpu, io, kinds, name, job, unsure in rig_windows.scan(JOBS, compute, EXTRA, own,
				set(on_gpu) - compute, rig_marks()):
			p = Proc()
			p.pid, p.ppid, p.sid, p.start, p.cpu, p.io = pid, ppid, None, start, cpu, io
			p.kinds, p.cmd, p.job, p.user, p.unsure = kinds, name, job, None, unsure
			p.gpus = placed.get(pid, set())
			procs[pid] = p
		return procs
	else:
		cameras = flir_cameras()
		procs = {}
		for name in os.listdir("/proc"):
			if name.isdigit():
				p = read_proc(int(name), cameras)
				if p:
					procs[p.pid] = p
	if (gpus or LINUX) and NVSMI:
		_, placed = gpu_snapshot()
		for pid, where in placed.items():
			p = procs.get(pid)
			if p is not None:
				p.gpus = where
				if "desktop" not in p.kinds:
					p.kinds.add("gpu")
	return procs

def disk_bytes():
	"""The bytes all physical disks have read and written (a running count), or None where the
	processes' own counts are disk bytes already (Linux: /proc/<pid>/io's read_bytes, write_bytes).
	On Windows a process's count is all its I/O, disk or not, and what Windows' file cache writes
	out later is the kernel's, so the load outside the job comes from what the disks moved too
	(Watch.sample)."""
	return rig_windows.disk_bytes() if WINDOWS else None

def cpu_times(path="/proc/stat"):
	"""(when, CPU s the machine's CPUs have worked, CPU s they have idled, how many CPUs): running counts (Linux), or None."""
	data = read_small(path)
	try:
		lines = [l.split() for l in data.decode().splitlines() if l.startswith("cpu")]
		user, nice, system, idle, iowait, irq, softirq, steal = (int(x) / HZ for x in lines[0][1:9])
		return time.monotonic(), user + nice + system + irq + softirq + steal, idle + iowait, len(lines) - 1
	except (AttributeError, IndexError, ValueError):
		return None

def cpu_used(before, now):
	"""The CPU s everything on the machine can have used between two cpu_times, at most. Two counts of it, and the larger
	one: what its CPUs worked (sampled at each tick), and all they had less what they idled (timed)."""
	return max(now[1] - before[1], (now[0] - before[0]) * now[3] - (now[2] - before[2]))

def proc_start(pid):
	"""When pid started (an opaque number), None if it isn't running; -1 or 0 if it runs but that is unknown."""
	if WINDOWS:
		return rig_windows.process_start(pid)
	if MACOS:
		return rig_macos.process_start(pid)
	try:
		with open("/proc/%d/stat" % pid) as f:
			fields = f.read().rsplit(")", 1)[1].split()
		return None if fields[0] == "Z" else int(fields[19])
	except (OSError, IndexError, ValueError):
		if os.path.isdir("/proc/self"):
			return None
	try:  # no /proc (macOS)
		os.kill(pid, 0)
		return 0
	except PermissionError:
		return 0
	except OSError:
		return None

def alive(pid, start):
	s = proc_start(pid)
	return s is not None and (s in (-1, 0) or not start or s == start)

def named_job(text):
	"""(pid, start) of the job a lock's line names ('job=<job> pid=<pid> pidstart=<start>'), or None."""
	m = re.search(r"\bpid=(\d+) pidstart=(-?\d+)", text or "")
	return (int(m.group(1)), int(m.group(2))) if m else None

def job_runs(text):
	"""Whether the job a lock's line names still runs."""
	job = named_job(text)
	return bool(job) and alive(*job)

def cmdline(p):
	if WINDOWS:
		return rig_windows.command_line(p.pid, p.start) or p.cmd
	return p.cmd

# Other rig.py processes, by their markers (Windows). A python.exe counts as on the GPU unless it is another
# rig.py, which rig_windows.classify knows by its command line; but a rig.py at the desktop can't read the
# command line of a python.exe started over ssh (elevated) or by another user. On a Dell Pro Max Slim FCS1250
# on 2026-11-20, a `rig.py status` run over ssh every 10 min was logged FOREIGN 11 times against one 2 h run.
# So every rig.py marks itself as it starts: a file ROOT/rig-processes/<pid>-<start> (start as the process
# table gives it, so a reused pid has no marker), which a watching rig.py lists at every look. A marker
# stays after its rig.py ends (a watcher may judge a python.exe it held back only at its next look: Watch.holds)
# and each rig.py removes those whose process ended over MARK_KEEP s ago.
MARKS = "rig-processes"
MARK_KEEP = 600.0
# s a python.exe whose command line can't be read and that has no marker is held back, before it counts, to
# show it is a rig.py by marking itself: one marks itself as it starts, a fraction of a second in
MARK_WAIT = float(os.environ.get("RIG_MARK_WAIT", 5.0))
FILETIME_EPOCH = 11644473600  # s from 1601-01-01, where Windows counts a process's start from, to 1970

def filetime_now():
	"""Now as Windows gives a process's start time: 100 ns units since 1601."""
	return int((time.time() + FILETIME_EPOCH) * 1e7)

def marks_folder():
	return os.path.join(ROOT, MARKS)

def rig_marks():
	"""{(pid, start)} of the rig.py processes that marked themselves (running, or ended lately)."""
	try:
		names = os.listdir(marks_folder())
	except OSError:
		return set()
	return {(int(m.group(1)), int(m.group(2))) for m in (re.match(r"(\d+)-(\d+)$", n) for n in names) if m}

def self_and_launchers(table=None):
	"""[(pid, start)] of this process and of each python.exe above it whose command line runs rig.py
	(a venv's python.exe starts the real one and waits for it), from the process table."""
	rows = {row[0]: row for row in (rig_windows.process_table() if table is None else table)}
	out, row = [], rows.get(os.getpid())
	while row and len(out) < 8:
		out.append((row[0], row[3]))
		parent = rows.get(row[1])
		if not parent or parent[3] > row[3] or not rig_windows.matches(parent[2], rig_windows.GPU_NAMES) or \
				not rig_windows.RIG_PY.search(rig_windows.command_line(parent[0], parent[3]) or ""):
			break
		row = parent
	return out

def mark_self(action):
	"""On Windows, mark this rig.py (and a launcher of it: self_and_launchers) in ROOT/rig-processes, then
	remove old markers (prune_marks). Only where ROOT exists; on any error rig.py goes unmarked, known by its
	command line only, as before markers: marking must never keep a rig.py (a panel's, a run's) from starting."""
	if not WINDOWS or not os.path.isdir(ROOT):
		return
	try:
		with contextlib.suppress(FileExistsError):
			os.mkdir(marks_folder())
		for pid, start in self_and_launchers():
			with open(os.path.join(marks_folder(), "%d-%d" % (pid, start)), "w", encoding="utf-8") as f:
				f.write("rig.py %s (pid %d) since %s\n" % (action, pid, time.strftime("%Y-%m-%d %H:%M:%S")))
		prune_marks()
	except Exception:  # noqa: BLE001 (see above)
		pass

def prune_marks(now=None):
	"""Remove the markers of rig.py processes that have ended, once a marker is MARK_KEEP s old."""
	now = time.time() if now is None else now
	for pid, start in rig_marks():
		path = os.path.join(marks_folder(), "%d-%d" % (pid, start))
		try:
			if now - os.stat(path).st_mtime >= MARK_KEEP and not alive(pid, start):
				os.remove(path)
		except OSError:
			pass

# The GPU, from nvidia-smi where there is one

NVSMI = shutil.which("nvidia-smi")
THROTTLE = ((0x1, "Idle"), (0x2, "Applications Clocks Setting"), (0x4, "SW Power Cap"), (0x8, "HW Slowdown"),
	(0x10, "Sync Boost"), (0x20, "SW Thermal Slowdown"), (0x40, "HW Thermal Slowdown"),
	(0x80, "HW Power Brake Slowdown"), (0x100, "Display Clock Setting"))
# Newer drivers call the reasons "event reasons"; the last query is for drivers with neither
CLOCK_QUERIES = ["index,clocks.sm,clocks_throttle_reasons.active,pstate",
	"index,clocks.sm,clocks_event_reasons.active,pstate", "index,clocks.sm,pstate"]

def nvsmi(*args, failed=None):
	"""nvidia-smi's output, None without it or when it fails. failed: a list whose [0] then says how it failed, except
	when it says there is no NVIDIA GPU to use: none found (exit 6), or its driver isn't running (9)."""
	if not NVSMI:
		return None
	try:
		r = subprocess.run([NVSMI] + list(args), capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
	except (OSError, subprocess.SubprocessError) as e:
		if failed is not None:
			failed[0] = "it gave no answer in 10 s" if isinstance(e, subprocess.TimeoutExpired) else str(e)
		return None
	if r.returncode not in (0, 6, 9) and failed is not None:
		failed[0] = " ".join(("exit %d: %s" % (r.returncode, (r.stdout + r.stderr).strip()[:120])).split())
	return r.stdout if r.returncode == 0 else None

# [how nvidia-smi failed at the last scan, so that nobody knows who used the NVIDIA GPU then, or None]: never taken
# for an unused GPU (Watch.sample, wait_quiet, finish)
SMI_FAILED = [None]

def parse_gpu_processes(text):
	"""{pid: type} from nvidia-smi -q -d PIDS; type C (compute: CUDA), G (graphics) or C+G."""
	out, pid = {}, None
	for line in (text or "").splitlines():
		k, _, v = line.partition(":")
		k, v = k.strip(), v.strip()
		if k == "Process ID" and v.isdigit():
			pid = int(v)
		elif k == "Type" and pid is not None:
			out[pid], pid = v, None
	return out

def gpu_processes():
	"""{pid: type} of every process on an NVIDIA GPU. Under Windows' display driver this lists every
	program that draws (dwm.exe, explorer.exe, Task Manager: C+G) besides CUDA programs (C)."""
	return parse_gpu_processes(nvsmi("-q", "-d", "PIDS"))

# The GPUs one by one (one GPU at a time: --gpu). nvidia-smi numbers them in PCI bus order, which is also
# CUDA's with CUDA_DEVICE_ORDER=PCI_BUS_ID (CUDA's own default puts the fastest first); a job is shown its
# GPU by UUID, which means the same GPU whatever the order.
GPU = collections.namedtuple("GPU", "index uuid bus name")
_GPUS = []  # [the list], once nvidia-smi has been asked

def bus_key(text):
	"""A PCI bus id as numbers, the same however nvidia-smi writes it ('00000000:C1:00.0', '0000:c1:00.0')."""
	try:
		return tuple(int(x, 16) for x in re.split(r"[:.]", text.strip()))
	except ValueError:
		return text.strip().lower()

def parse_gpu_list(text):
	"""[GPU] from nvidia-smi --query-gpu=index,uuid,pci.bus_id,name --format=csv,noheader, by index."""
	out = []
	for line in (text or "").splitlines():
		f = [x.strip() for x in line.split(",", 3)]
		if len(f) == 4 and number(f[0]) is not None:
			out.append(GPU(number(f[0]), f[1], f[2], f[3]))
	return sorted(out)

def gpu_list():
	"""[GPU] of this machine's NVIDIA GPUs; [] without nvidia-smi. Asked once: they don't change while rig.py runs."""
	if not _GPUS:
		_GPUS.append(parse_gpu_list(nvsmi("--query-gpu=index,uuid,pci.bus_id,name", "--format=csv,noheader")))
	return _GPUS[0]

def parse_gpu_placement(text, gpus=()):
	"""{pid: {GPU index}} from nvidia-smi -q -d PIDS, which lists the processes GPU by GPU: each GPU a process runs
	CUDA on (type C or C+G; a program that only draws, G, is not on it for this). A GPU's section starts 'GPU
	<bus id>'; its index is gpus' (gpu_list()) for that bus id, or else its place in the output (by index)."""
	index = {bus_key(g.bus): g.index for g in gpus}
	out, gpu, pid, n = {}, None, None, -1
	for line in (text or "").splitlines():
		if line.startswith("GPU "):
			n += 1
			gpu, pid = index.get(bus_key(line[4:]), n), None
			continue
		k, _, v = line.partition(":")
		k, v = k.strip(), v.strip()
		if k == "Process ID" and v.isdigit():
			pid = int(v)
		elif k == "Type" and pid is not None:
			if "C" in v and gpu is not None:
				out.setdefault(pid, set()).add(gpu)
			pid = None
	return out

def gpu_snapshot():
	"""({pid: type}, {pid: {GPU index}}) from one nvidia-smi -q -d PIDS ({} and {} without nvidia-smi, or when it fails:
	then SMI_FAILED says how)."""
	text = nvsmi("-q", "-d", "PIDS", failed=SMI_FAILED)
	return parse_gpu_processes(text), parse_gpu_placement(text, gpu_list() if text else ())

def number(s, base=10):
	try:
		return int(s.strip(), base)
	except ValueError:
		return None

def parse_clocks(text, reasons=True):
	"""[(gpu index, SM MHz, throttle reasons bitmask, pstate)] from nvidia-smi's csv (noheader, nounits)."""
	out = []
	for line in (text or "").splitlines():
		f = [x.strip() for x in line.split(",")]
		if len(f) < 3 or number(f[0]) is None:
			continue
		mask = number(f[2], 16) if reasons and len(f) >= 4 else None
		out.append((number(f[0]), number(f[1]), mask, f[-1]))
	return out

def gpu_clocks():
	"""parse_clocks for every NVIDIA GPU now; [] without nvidia-smi."""
	while CLOCK_QUERIES:
		text = nvsmi("--query-gpu=" + CLOCK_QUERIES[0], "--format=csv,noheader,nounits")
		if text is not None:
			return parse_clocks(text, "reasons" in CLOCK_QUERIES[0])
		if not NVSMI or len(CLOCK_QUERIES) == 1:
			return []
		CLOCK_QUERIES.pop(0)  # this driver doesn't know a field: ask for less
	return []

def throttle_text(mask):
	if mask is None:
		return ""
	names = [name for bit, name in THROTTLE if mask & bit] + (["0x%x" % (mask & ~0x1FF)] if mask & ~0x1FF else [])
	return ", ".join(names) or "none"

def clock_text(row):
	i, mhz, mask, pstate = row
	return "GPU %s: SM clock %s MHz, %s%s" % (i, "?" if mhz is None else mhz, pstate,
		"" if mask is None else ", held down by: " + throttle_text(mask))

class Clocks:
	"""The GPUs' SM clock and throttle reasons through a run: a line when they change, a summary at the end."""

	def __init__(self, log):
		self.log, self.rows, self.logged = log, {}, {}

	def sample(self):
		now = time.monotonic()
		for row in gpu_clocks():
			i, mhz, mask, pstate = row
			self.rows.setdefault(i, []).append((mhz, mask))
			last = self.logged.get(i)
			if last is None or ((mask != last[1] or abs((mhz or 0) - (last[0] or 0)) >= 100) and now - last[2] >= 10):
				self.logged[i] = (mhz, mask, now)
				self.log(clock_text(row))

	def summary(self):
		"""(lines for the log, a short note for the last line)."""
		lines, notes = [], []
		for i, rows in sorted(self.rows.items()):
			mhz = sorted(m for m, _ in rows if m is not None)
			if not mhz:
				continue
			median = mhz[len(mhz) // 2]
			seen = {}
			for _, mask in rows:
				for bit, name in THROTTLE:
					if mask is not None and mask & bit:
						seen[name] = seen.get(name, 0) + 1
			held = ", ".join("%s %d%%" % (n, round(100.0 * c / len(rows))) for n, c in sorted(seen.items(), key=lambda x: -x[1]))
			lines.append("GPU %s over the run: SM clock median %d MHz, %d-%d MHz in %d looks; held down by: %s" % (
				i, median, mhz[0], mhz[-1], len(rows), held or ("none" if any(m is not None for _, m in rows) else "?")))
			notes.append("GPU %s SM median %d MHz" % (i, median))
		return lines, "; ".join(notes)

# The CPU's top clock (Linux's cpufreq). A CPU whose boost (AMD, cpufreq/boost) or turbo (Intel, intel_pstate/no_turbo)
# is off, or whose top clock was lowered (scaling_max_freq below what the CPU can reach), runs every CPU-bound step
# slower, and nothing else in a run shows it: on a GMKtec EVO-X2 (Ryzen AI Max+ 395) boost was turned off for a
# build on 10 December 2026 and stayed off, every core stopped at 3.0 GHz of 5.19, and a 3D step that runs on the
# CPU took 0.91 ms at p50 instead of 0.63 in runs that all ended RIG_CLEAN. A run logs the CPU's top clock as it
# starts and puts a capped one on its last line; that changes no verdict. RIG_CPU_SYSFS: another folder (tests).
CPU_SYSFS = os.environ.get("RIG_CPU_SYSFS", "/sys/devices/system/cpu")

def cpu_clock(root=None):
	"""What cpufreq says of the CPU's top clock: {"cap": kHz, "top": kHz, "off": ["boost off", ...]}, cap the
	highest scaling_max_freq of any core and top the highest clock any core can reach (cpuinfo_max_freq, or with
	boost off amd_pstate_max_freq, as cpuinfo_max_freq then drops to the cap too). None where cpufreq isn't there
	(Windows, macOS, most virtual machines)."""
	root = root or CPU_SYSFS
	base = os.path.join(root, "cpufreq")
	def read(*parts):
		try:
			with open(os.path.join(*parts)) as f:
				return f.read().strip()
		except (OSError, UnicodeDecodeError):
			return None
	def khz(*parts):
		text = read(*parts)
		return int(text) if text and text.isdigit() else 0
	try:
		policies = sorted(n for n in os.listdir(base) if re.match(r"policy\d+$", n))
	except OSError:
		return None
	# A boost file reading 0 is boost off only where there is a boost clock to reach. cpufreq-dt (ARM boards) has a
	# boost file whatever the CPU, and lists its boost clocks in scaling_boost_frequencies: a Raspberry Pi 3B lists
	# none (its top clock, 1.2 GHz, is cpuinfo_max_freq) and reads boost 0 always. amd-pstate and acpi-cpufreq have no
	# such list, so their 0 is boost off
	def no_boost(p):
		text = read(base, p, "scaling_boost_frequencies")
		return text is not None and not text.split()
	off = []
	if (read(base, "boost") == "0" and not (policies and all(no_boost(p) for p in policies))) \
			or any(read(base, p, "boost") == "0" and not no_boost(p) for p in policies):
		off.append("boost off")
	if read(root, "intel_pstate", "no_turbo") == "1":
		off.append("turbo off")
	cap = max([khz(base, p, "scaling_max_freq") for p in policies] or [0])
	top = max([max(khz(base, p, "cpuinfo_max_freq"), khz(base, p, "amd_pstate_max_freq")) for p in policies] or [0])
	if not (cap or top or off):
		return None
	return {"cap": cap, "top": top, "off": off}

def cpu_capped(state):
	"""True when the CPU can't reach its top clock: boost or turbo off, or a top clock lowered by more than 2%."""
	return bool(state) and bool(state["off"] or (state["cap"] and state["top"] and state["cap"] < 0.98 * state["top"]))

def cpu_text(state):
	"""A line for the log and status: "CPU boost off: top clock 3.00 of 5.19 GHz", or "CPU top clock 5.19 GHz"."""
	if not state:
		return "CPU top clock: not known (no cpufreq)"
	ghz = lambda khz: "%.2f" % (khz / 1e6)
	if not cpu_capped(state):
		return "CPU top clock %s GHz" % ghz(state["top"] or state["cap"]) if state["top"] or state["cap"] else "CPU top clock: not known"
	what = "CPU " + " and ".join(state["off"]) if state["off"] else "CPU top clock lowered"
	if state["cap"] and state["top"] and state["cap"] < state["top"]:
		return "%s: top clock %s of %s GHz" % (what, ghz(state["cap"]), ghz(state["top"]))
	return what + (": top clock %s GHz" % ghz(state["cap"]) if state["cap"] else "")

def cpu_note(start, end):
	"""The run's last line's note on the CPU (start: cpu_clock as the run started, end: as it ended): None when it
	reached its top clock throughout, else what held it down, and when, if it changed during the run."""
	a, b = cpu_capped(start), cpu_capped(end)
	if not (a or b):
		return None
	if a and b:
		return cpu_text(end)
	return "%s (%s)" % (cpu_text(end if b else start), "by the run's end" if b else "at the run's start")

# A machine's known background load (ROOT/background.json): programs that always run there and that nobody
# can stop, above all an IT security agent, which on the Windows PCs reads 70-110 MB/s or uses 1-3 cores for a
# few seconds as a test starts. Each entry names the program (its file name or its full path, * and ? allowed,
# letter case ignored) and the most CPU (cores) and disk (MB/s) it may use:
#   {"processes": [{"name": "agent.exe", "cpu": 4, "io": 200, "why": "IT security agent"},
#                  {"path": "C:/Program Files/Vendor/*/scanner.exe", "cpu": 4, "io": 200}],
#    "share": 0.25, "looks": 3}
# Load from listed programs within their ceilings doesn't contaminate a run, for at most "share" of its looks
# or "looks" looks, whichever is more: a scan through a third of a run did slow it (the Pro Max Slim's p99
# 7.8 ms against 2.4 in the 2.5.0 round), so a run that background covers that much is still contaminated.
# Such a run ends RIG_CLEAN_BACKGROUND, saying what was seen. Load from anything else, or from a listed
# program above its ceiling, counts as before; device users always do. --strict ignores the file.

BACKGROUND = "background.json"
BACKGROUND_SHARE, BACKGROUND_LOOKS = 0.25, 3

def norm(text):
	"""A program's name or path, or a pattern for one, as compared: / for \\, lower case."""
	return (text or "").replace("\\", "/").strip().lower()

def first_word(cmd):
	"""The program a command line runs: its first word, or what its opening quotes hold."""
	cmd = (cmd or "").strip()
	if cmd.startswith('"'):
		return cmd[1:].split('"', 1)[0]
	return cmd.split(None, 1)[0] if cmd else ""

def program(p):
	"""(file name, full path or '') of p's program, normalised (norm). On Windows the name is the image's and
	the path is its command line's first word; on Linux the path is /proc/<pid>/exe (another user's process
	hides it: then the command line's first word)."""
	if WINDOWS:
		path = first_word(cmdline(p))
		return norm(p.cmd), norm(path if ("\\" in path or "/" in path) else "")
	if MACOS:  # ps's program path (every user's)
		path = getattr(p, "exe", None) or first_word(p.cmd)
		return norm(rig_macos.program_name(path)), norm(path if "/" in path else "")
	if p.cmd.startswith("[") and p.cmd.endswith("]"):  # no command line: [comm]
		return norm(p.cmd[1:-1]), ""
	try:
		path = os.readlink("/proc/%d/exe" % p.pid)
	except OSError:
		path = first_word(p.cmd)
	path = path[:-len(" (deleted)")] if path.endswith(" (deleted)") else path
	return norm(first_word(p.cmd).rsplit("/", 1)[-1]), norm(path if "/" in path else "")

class Background:
	"""The programs of background.json (entries: dicts with label, name, path, cpu, io), how much of a run
	they may cover (share of its looks, or looks), and what was wrong with the file (problems)."""

	def __init__(self, entries=(), share=BACKGROUND_SHARE, looks=BACKGROUND_LOOKS, problems=(), path=None):
		self.entries, self.share, self.looks = list(entries), share, looks
		self.problems, self.path = list(problems), path
		self.cache = {}  # (pid, start): entry index or None

	@classmethod
	def read(cls, root=None):
		"""ROOT/background.json; an empty list if there is none. A file that can't be read, or an entry
		without a program or a ceiling, excuses nothing (problems says why): a typo must not hide load."""
		path = os.path.join(root or ROOT, BACKGROUND)
		try:
			with open(path, encoding="utf-8") as f:
				cfg = json.load(f)
		except FileNotFoundError:
			return cls(path=path)
		except (OSError, ValueError) as e:
			return cls(problems=["%s can't be read (%s): no background excused" % (path, e)], path=path)
		if isinstance(cfg, list):
			cfg = {"processes": cfg}
		if not isinstance(cfg, dict) or not isinstance(cfg.get("processes", []), list):
			return cls(problems=["%s: not {\"processes\": [...]}: no background excused" % path], path=path)
		entries, problems = [], []
		for i, e in enumerate(cfg.get("processes", [])):
			try:
				if not isinstance(e, dict) or not (e.get("name") or e.get("path")):
					raise ValueError("no name or path")
				cpu, io = float(e["cpu"]), float(e["io"])
			except (KeyError, TypeError, ValueError) as err:
				problems.append("%s: entry %d (%s) left out: it needs a name or path, and cpu and io ceilings (%s)" % (
					path, i + 1, json.dumps(e)[:80], err))
				continue
			label = str(e.get("name") or e.get("path"))
			entries.append({"label": label, "name": norm(e.get("name")), "path": norm(e.get("path")), "cpu": cpu, "io": io,
				"why": str(e.get("why") or "")})
		try:
			share, looks = float(cfg.get("share", BACKGROUND_SHARE)), int(cfg.get("looks", BACKGROUND_LOOKS))
		except (TypeError, ValueError):
			problems.append("%s: share or looks isn't a number: the defaults (%s, %d) used" % (path, BACKGROUND_SHARE, BACKGROUND_LOOKS))
			share, looks = BACKGROUND_SHARE, BACKGROUND_LOOKS
		return cls(entries, share, looks, problems, path)

	def match(self, p):
		"""The index of the entry p's program is, or None."""
		key = (p.pid, p.start)
		if key not in self.cache:
			if len(self.cache) > 5000:
				self.cache.clear()
			name, path = program(p)
			self.cache[key] = next((i for i, e in enumerate(self.entries) if
				(e["name"] and fnmatch.fnmatchcase(name, e["name"])) or (e["path"] and path and fnmatch.fnmatchcase(path, e["path"]))), None)
		return self.cache[key]

	def allowed(self, looks):
		"""How many of a run's looks background load may cover."""
		return max(self.looks, int(self.share * looks))

	def text(self):
		"""What the log's start says about the list."""
		if not self.entries:
			return "none"
		return "%s (each within its ceiling, for up to %d%% of the run's looks or %d looks)" % ("; ".join(
			"%s up to %g cores, %g MB/s%s" % (e["label"], e["cpu"], e["io"], " (%s)" % e["why"] if e["why"] else "")
			for e in self.entries), round(100 * self.share), self.looks)

# One look's load outside the job: all of it (cpu cores, io MB/s), the processes with most ([(cores, MB/s,
# Proc)]), what all disks moved (MB/s, or None), what is left once listed background within its ceiling is
# taken out (rest_cpu, rest_io), and that background ([(label, cores, MB/s, within its ceiling)]). For a run
# holding one GPU, the jobs of runs holding other GPUs are not outside: their load is partner (cores, MB/s)
Load = collections.namedtuple("Load", "cpu io top disks rest_cpu rest_io background partner", defaults=(None,))

# The kinds that are the machine's, not a GPU's: a job holding one GPU uses none of them beside another
MACHINE_KINDS = {"camera", "trigger", "ephys"}

class Sides:
	"""Which run's job a process is in, among the runs holding single GPUs (holders, gpu_holders()): the GPU it
	holds, or None. A job's process carries its RIG_JOB (seen on Linux and macOS), or is one of those its rig.py
	lists in gpu<N>.pids (its Windows job object's, every look), or descends from one of them, from that
	rig.py or from the job's first process (a process started since the last list)."""

	def __init__(self, procs, holders):
		self.procs, self.holders, self.roots = procs, holders, {}
		for h in holders:
			keys = set(h["pids"]) | {k for k in (h["rig"], h["jobpid"]) if k}
			self.roots[h["gpu"]] = {pid for pid, start in keys if pid in procs and (start in (0, -1) or procs[pid].start == start)}
		self.rigs = {h["rig"][0]: h["gpu"] for h in holders if h["rig"]}

	def side(self, p):
		for h in self.holders:
			if h["job"] and p.job == h["job"]:
				return h["gpu"]
		for h in self.holders:
			if self.roots[h["gpu"]] and Watch.below(p, self.procs, self.roots[h["gpu"]]):
				return h["gpu"]
		return None

# Containers (Linux), Docker's and Podman's: which are the job's (Containers)
# Their command-line clients, by /proc/<pid>/comm (Docker's compose and buildx plugins run as programs of their own)
CONTAINER_CLIENTS = {"docker", "docker-compose", "docker-buildx", "podman", "podman-compose"}
# Daemons that work for whoever asks them: Docker's and containerd, BuildKit, and the rootless engines' network helpers
CONTAINER_ENGINES = {"dockerd", "containerd", "buildkitd", "docker-proxy", "rootlesskit", "slirp4netns", "pasta",
	"pasta.avx2", "rootlessport", "aardvark-dns"}
# Processes that each work for one container, which their command line names: containerd's shim (containerd-shim-runc-v2,
# whose comm the kernel cuts to 15 characters), the OCI runtimes, Podman's conmon
CONTAINER_HELPERS = {"containerd-shim", "runc", "crun", "conmon"}
# A container's cgroup, as /proc/<pid>/cgroup gives it: Docker's (systemd's cgroup driver, or cgroupfs), Podman's (and its
# conmon's), and a docker build's steps: BuildKit runs each RUN in a cgroup of its own, under no container docker lists
# (on the EVO-X2, /system.slice/system.slice:docker:<25 characters>)
CONTAINER_CGROUPS = (
	(re.compile(r"/docker-([0-9a-f]{64})\.scope(?:/|$)", re.M), "docker"),
	(re.compile(r"/docker/([0-9a-f]{64})(?:/|$)", re.M), "docker"),
	(re.compile(r"/libpod-(?:conmon-)?([0-9a-f]{64})(?:\.scope)?(?:/|$)", re.M), "podman"),
	(re.compile(r":docker:([0-9a-z]{16,})(?:/|$)", re.M), "build"),
	(re.compile(r"/docker/buildkit/([0-9a-z]{16,})(?:/|$)", re.M), "build"))
# An OCI runtime's bundle (runc --bundle <folder>): the container it creates or runs
CONTAINER_BUNDLES = (
	(re.compile(r"/moby/([0-9a-f]{64})/?$"), "docker"),
	(re.compile(r"/buildkit/executor/([0-9a-z]{16,})/?$"), "build"),
	(re.compile(r"/([0-9a-f]{64})/userdata/?$"), "podman"))
# The options a client takes before its command that take a value (docker's, podman's, compose's): any other takes none
CLIENT_VALUE_OPTIONS = {"-H", "--host", "-c", "--context", "-l", "--log-level", "--config", "--tlscacert", "--tlscert",
	"--tlskey", "--root", "--runroot", "--storage-driver", "--storage-opt", "--cgroup-manager", "--connection", "--url",
	"--identity", "--events-backend", "--conmon", "--runtime", "--runtime-flag", "--tmpdir", "--network-cmd-path",
	"--network-config-dir", "--hooks-dir", "--module", "--imagestore", "--volumepath", "--cni-config-dir", "--ssh",
	"--out", "-f", "--file", "-p", "--project-name", "--project-directory", "--env-file", "--profile", "--ansi",
	"--parallel", "--progress"}
# Commands that only look (list, inspect, follow logs, stats or events): a client running one gives the engines no work
# to speak of
LOOKING = {"events", "logs", "stats", "ps", "inspect", "top", "version", "info", "wait", "port", "diff", "images",
	"history", "search", "help", "ls", "login", "logout", "context", "config"}
COMPOSE_LABELS = ("com.docker.compose.project", "io.podman.compose.project")
JOB_LABEL = "rig.job"  # a container labelled rig.job=<the job's RIG_JOB> is the job's
RECENT = 3.0  # s the clients seen at a container's event stay candidates for its next events
GRACE = 2.0  # s (and at least a look) a container seen before its event waits for it: on a busy machine an event comes late
HEX_ID = re.compile(r"[0-9a-f]{64}")
IMAGE_ID = re.compile(r"sha256:[0-9a-f]{64}")
CONTAINERS_DIR = "rig-containers"  # RIG_ROOT/rig-containers/<job>.json: the running job's containers, for rig.py status

def read_small(path):
	"""A /proc file's bytes, or None (gone, or another user's to read)."""
	try:
		fd = os.open(path, os.O_RDONLY)
	except OSError:
		return None
	try:
		chunks = []
		while True:
			b = os.read(fd, 65536)
			if not b:
				return b"".join(chunks)
			chunks.append(b)
	except OSError:
		return None
	finally:
		os.close(fd)

def proc_stat(pid):
	"""(ppid, sid, start) of a Linux process, or None once it has ended."""
	data = read_small("/proc/%d/stat" % pid)
	try:
		fields = data.rsplit(b")", 1)[1].split()
		return None if fields[0] == b"Z" else (int(fields[1]), int(fields[3]), int(fields[19]))
	except (AttributeError, IndexError, ValueError):
		return None

PR_SET_PDEATHSIG, PR_SET_CHILD_SUBREAPER = 1, 36  # prctl(2)

def die_with_rig():
	"""A preexec_fn for a helper rig.py starts and follows for the whole run (podman events, Linux): the kernel ends the
	helper (SIGTERM) as soon as rig.py ends, however it ends. Without it a rig.py that is killed (SIGKILL, the OOM killer)
	leaves its podman events running for good, as init's, and every later run counts its CPU as load outside its job.
	The signal comes when the thread that started the helper ends, so start it from rig.py's main thread; and, since the
	child runs it between fork and exec, while rig.py has no other thread."""
	try:
		import ctypes
		parent, prctl = os.getpid(), ctypes.CDLL(None, use_errno=True).prctl
	except (OSError, AttributeError):  # no prctl: not Linux
		return None

	def child():
		prctl(PR_SET_PDEATHSIG, int(signal.SIGTERM), 0, 0, 0)
		if os.getppid() != parent:  # rig.py ended before the prctl
			os._exit(1)
	return child

def become_subreaper():
	"""Make rig.py the subreaper of what it starts from now on (Linux): a process whose parent ends while it runs (a
	daemon that forks twice; Podman's conmon, which every podman run leaves behind) becomes rig.py's child, not init's,
	and so still descends from the run. Whether it worked. rig.py must then wait for those that end (reap_orphans)."""
	try:
		import ctypes
		return ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) == 0
	except (OSError, AttributeError):
		return False

def reap_orphans(keep):
	"""Wait for each of rig.py's children that has ended, but those in keep (pids whose Popen waits for them: the job's
	first process, podman events): what rig.py adopted as a subreaper would stay a zombie until rig.py ends. By pid,
	never os.waitpid(-1), which could take the job's exit status from its Popen."""
	me = os.getpid()
	try:
		listed = [read_small("/proc/self/task/%s/children" % tid) for tid in os.listdir("/proc/self/task")]
		if None in listed:  # a kernel without CONFIG_PROC_CHILDREN: every process, by its parent
			pids = [int(n) for n in os.listdir("/proc") if n.isdigit()]
		else:
			pids = [int(w) for data in listed for w in data.split()]
	except (OSError, ValueError):
		return
	for pid in pids:
		if pid in keep:
			continue
		data = read_small("/proc/%d/stat" % pid)
		try:
			fields = data.rsplit(b")", 1)[1].split()
			ended = fields[0] == b"Z" and int(fields[1]) == me
		except (AttributeError, IndexError, ValueError):
			continue
		if ended:
			with contextlib.suppress(OSError):  # ChildProcessError: waited for already
				os.waitpid(pid, os.WNOHANG)

def option(words, name):
	"""The value of a command line's option name (name value, or name=value), or None."""
	for i, w in enumerate(words):
		if w == name:
			return words[i + 1] if i + 1 < len(words) else None
		if w.startswith(name + "="):
			return w[len(name) + 1:]
	return None

def cgroup_container(text):
	"""(engine, id) of the container, or docker build step ('build'), whose cgroup /proc/<pid>/cgroup's text names; or None."""
	for pattern, engine in CONTAINER_CGROUPS:
		m = pattern.search(text or "")
		if m:
			return engine, m.group(1)
	return None

def helper_container(comm, words):
	"""(engine, id) of the container a runtime helper works for, from its command line: containerd's shim (in Docker's
	namespace, moby), runc or crun (by their bundle's folder), Podman's conmon; else None."""
	if comm == "containerd-shim":
		cid = option(words, "-id")
		return ("docker", cid) if option(words, "-namespace") == "moby" and cid and HEX_ID.fullmatch(cid) else None
	if comm == "conmon":
		cid = option(words, "-c") or option(words, "--cid")
		return ("podman", cid) if cid and HEX_ID.fullmatch(cid) else None
	bundle = option(words, "--bundle") or option(words, "-b") or ""
	for pattern, engine in CONTAINER_BUNDLES:
		m = pattern.search(bundle)
		if m:
			return engine, m.group(1)
	return None

def container_of(pid, comm, cmd):
	"""What a Linux process is to the container engines: (engine, id) when it is in, or works for, a container of Docker's
	('docker') or Podman's ('podman'), or a docker build's step ('build'); ('engine', comm) for an engine's daemon; None
	for anything else. By its cgroup, or a helper's command line."""
	if comm in CONTAINER_ENGINES:
		return "engine", comm
	if comm in CONTAINER_HELPERS:
		key = helper_container(comm, cmd.split())
		if key:
			return key
	data = read_small("/proc/%d/cgroup" % pid)
	return cgroup_container(data.decode(errors="replace")) if data else None

def skip_options(words, i):
	"""The index of the first word from i on that is neither an option nor an option's value."""
	while i < len(words) and words[i].startswith("-") and words[i] != "-":
		if words[i] == "--":
			return i + 1
		i += 2 if "=" not in words[i] and words[i] in CLIENT_VALUE_OPTIONS else 1
	return i

def client_command(words):
	"""What a docker, podman or compose client was asked to do, from its command line (words, its program first):
	(command, the words after it). Management commands are unwrapped (docker container run: run; image build, builder
	build, buildx build and bake: build), and compose's are 'compose:<its command>' (docker compose up and docker-compose
	up: compose:up). (None, []) when there is none."""
	while words and words[0].rsplit("/", 1)[-1].startswith("python"):  # podman-compose is a Python script
		words = words[1:]
	if not words:
		return None, []
	program = words[0].rsplit("/", 1)[-1]
	i = skip_options(words, 1)
	if program in ("docker-compose", "podman-compose"):
		if i < len(words) and words[i] == "compose":  # Docker's compose plugin, which docker runs with its name first
			i = skip_options(words, i + 1)
		return ("compose:" + words[i], words[i + 1:]) if i < len(words) else (None, [])
	if i >= len(words):
		return None, []
	command = words[i]
	if command in ("container", "image", "builder", "buildx", "compose"):
		j = skip_options(words, i + 1)
		if j >= len(words):
			return None, []
		if command == "compose":
			return "compose:" + words[j], words[j + 1:]
		return ("build" if words[j] in ("build", "bake") else words[j]), words[j + 1:]
	return command, words[i + 1:]

def looking(command):
	"""Whether a client's command only looks (LOOKING): docker ps, compose logs, ..."""
	return command is not None and (command in LOOKING or (command.startswith("compose:") and command[8:] in LOOKING))

def building(command, words):
	"""Whether a client's command builds an image: docker build (buildx build, bake), compose build or up --build."""
	return command == "build" or command == "compose:build" or ((command or "").startswith("compose:") and "--build" in words)

def image_key(ref):
	"""An image's name as compared: without docker.io/library/ or localhost/, and with its tag (:latest)."""
	ref = (ref or "").strip().lower()
	for prefix in ("docker.io/library/", "index.docker.io/library/", "docker.io/", "index.docker.io/", "localhost/", "library/"):
		if ref.startswith(prefix):
			ref = ref[len(prefix):]
			break
	return ref if "@" in ref or ":" in ref.rsplit("/", 1)[-1] else ref + ":latest"

def could_start(command, words, event):
	"""Whether a client (command and words: client_command's) could have made a container's event (event: its kind, which
	is create, start or exec, and the container's id, name, image, and whether it is a compose project's): True, False,
	or None when its command line says too little to tell."""
	if command is None:
		return None
	kind, name = event["kind"], event["name"]
	if command.startswith("compose:"):
		if not event["compose"]:
			return False
		sub = command[len("compose:"):]
		return sub == "exec" if kind == "exec" else sub in ("up", "run", "start", "restart", "create")
	named = any(w and (w == name or (len(w) >= 4 and event["id"].startswith(w))) for w in words)
	if kind == "exec":
		return command == "exec" and named
	if command in ("run", "create"):
		if command == "create" and kind != "create":
			return False
		given = option(words, "--name")
		if given is not None:
			return given == name
		image = image_key(event["image"])
		return any(image_key(w) == image for w in words if not w.startswith("-"))
	if command in ("start", "restart"):
		return kind == "start" and named
	return False

Client = collections.namedtuple("Client", "pid start mine command words text ppid", defaults=(0,))
# A container's create, start or exec (kind) as the engines' events gave it, and the clients that could have made it:
# the job's (job) and anyone else's (other)
Sighting = collections.namedtuple("Sighting", "kind key name image label job other")

def step_builders(clients):
	"""The clients whose docker build could be making a container for one of its steps: those that build with Docker's old
	builder (all there is without docker's buildx plugin; or DOCKER_BUILDKIT=0). A build through BuildKit makes none, and
	shows: docker build (or compose build) has started the buildx plugin, docker-buildx. podman build's aren't docker's."""
	program = {c.pid: c.text.split(" ", 1)[0].rsplit("/", 1)[-1] for c in clients}
	parent, kit = {c.pid: c.ppid for c in clients}, set()
	for pid in [pid for pid, name in program.items() if name == "docker-buildx"]:
		while pid in parent and pid not in kit:  # it, and the docker and compose clients it descends from
			kit.add(pid)
			pid = parent[pid]
	return [c for c in clients if program[c.pid] in ("docker", "docker-compose") and c.pid not in kit and
		building(c.command, c.words)]

def client_text(c):
	return "%d (%s)" % (c.pid, c.text[:100])

def published_path(job):
	return os.path.join(ROOT, CONTAINERS_DIR, re.sub(r"[^\w.+-]", "_", job) + ".json")

class UnixHTTP(http.client.HTTPConnection):
	"""HTTP over a Unix socket: Docker's API."""

	def __init__(self, path, timeout=5.0):
		super().__init__("localhost", timeout=timeout)
		self.unix_path = path

	def connect(self):
		sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
		sock.settimeout(self.timeout)
		sock.connect(self.unix_path)
		self.sock = sock

def docker_get(path, url):
	"""What Docker's API at a Unix socket answers a GET with (JSON)."""
	conn = UnixHTTP(path)
	try:
		conn.request("GET", url)
		resp = conn.getresponse()
		body = resp.read()
		if resp.status != 200:
			raise OSError("HTTP %d %s" % (resp.status, body[:200].decode(errors="replace").strip()))
		return json.loads(body)
	finally:
		conn.close()

def docker_sockets():
	"""The Unix sockets Docker's daemons listen on here: DOCKER_HOST's (unix://), the system's, and this user's rootless
	daemon's."""
	host = os.environ.get("DOCKER_HOST", "")
	paths = [host[len("unix://"):]] if host.startswith("unix://") else []
	paths += ["/var/run/docker.sock", os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid(), "docker.sock")]
	out, seen = [], set()
	for path in paths:
		real = os.path.realpath(path)
		if real not in seen and os.path.exists(real):
			seen.add(real)
			out.append(path)
	return out

class Containers:
	"""Which containers are the job's (Linux): Docker's and Podman's, and Docker's build steps and the engines' daemons.

	A container's processes descend from nothing the job started (Docker's from containerd's shim, Podman's from conmon,
	both under systemd), in a session and an environment of their own, so Watch.own can't know them by those. Their
	cgroup names their container, or a helper's command line does (container_of; a process without either, from the
	shim or conmon it descends from: keys_of). Who started a container is what the engines' events tell, followed from
	before the job starts (Docker's API at its socket, podman events): at each of a container's events (its create, its
	network joined, its start, an exec), rig.py lists the docker, podman and compose clients running, the job's or not
	(by Watch.own's rules: RIG_JOB, the job's session, descent from the job or rig.py; or running in one of the job's
	containers), and keeps those that could have done it (could_start). A container is the job's when a client of the
	job's could have created or started it and no other client could; and when it is labelled rig.job=<the job's
	RIG_JOB>, for a program that starts it through the engine's API itself. When no client was seen at its create or
	start (a detached podman run can end before Podman's event comes), the container is the job's if its processes
	descend from the job's: rig.py is the job's subreaper (become_subreaper), so the conmon a podman run of the job's
	leaves behind is rig.py's child, not init's. Anything else is outside, as before: a container running since before
	the run, one another client started, one no client was seen starting and whose processes don't descend from the
	job's (a program using the API; it waits a look and GRACE s first), and, from then on, one a client outside the job
	ran a command in (exec). A later start whose client wasn't seen changes nothing.

	Docker's build steps (BuildKit runs each RUN in a cgroup of its own) are the job's while a client of the job's builds
	and nobody else's does. Docker's old builder runs each step in a container instead, made from the image so far, by its
	ID: when no client names such a container, whoever builds that way then made it (step_builders). The engines' daemons
	(dockerd, containerd, ...), and what they start (unpigz pulling an image), are the job's while the job's client or
	container runs and no other client is at work (one that only looks, such as docker ps, logs or stats, isn't), and for
	one look more if only the job's was at work at the last one."""

	def __init__(self, job=None):
		self.job, self.sid, self.roots = job, None, {os.getpid()}
		self.lock = threading.Lock()
		self.inbox = []  # Sightings since the last look, from the events' threads
		self.recent = {}  # key: [(t, [Client])], the clients at its events in the last RECENT s
		self.cache = (-1.0, [])  # (t, [Client]): the last list of clients, used again within 10 ms
		self.helpers = set()  # pids of rig.py's own clients (podman events), which are nobody's
		self.live = {}  # engine: how many of its event streams are followed now
		self.why = {}  # engine: why its events can't be followed
		self.followed = []  # what is followed, for the log
		self.socks, self.children = [], []
		self.stopping = self.publishing = False
		self.before = {}  # key: (name, image) of the containers there were as the events began to be followed
		self.names = {}  # key: (name, image), from its events
		self.verdicts = {}  # key: (the job's, why)
		self.first = {}  # key: (look, t) a container's processes were first seen at, its event still to come
		self.keys = {}  # (pid, start): what each process was to the engines at the last look (keys_of)
		self.looks = 0
		self.engine_own = self.build_own = False  # at the last look
		self.job_alone = False  # whether the job, and nobody else, had a client or container at work at the last look
		self.notes = []  # lines for the run's log
		self.unnoted = {}  # key: (look, t) its verdict changed at, its line waiting for an event to name it (note)
		self.t = 0.0  # the last look's time (Watch.sample's)
		self.published = None

	def start(self):
		"""Follow the engines' events from now on, and list the containers there are."""
		self.publishing = True
		# podman events first: it is started (die_with_rig) while rig.py has no other thread, which a fork's preexec_fn needs
		exe = shutil.which("podman")
		if exe:
			try:
				self.follow_podman(exe)
			except (OSError, ValueError, subprocess.SubprocessError) as e:
				self.why["podman"] = str(e)
		for path in docker_sockets():
			try:
				self.follow_docker(path)
			except (OSError, ValueError, http.client.HTTPException) as e:
				self.why["docker"] = "%s: %s" % (path, e)
		self.followed.sort(key=lambda s: s.startswith("podman"))  # docker's first in the log, as before
		return self

	def follow_docker(self, path):
		conn = UnixHTTP(path)
		conn.request("GET", "/events?" + urllib.parse.urlencode({"filters": json.dumps({"type": ["container", "network"]})}))
		resp = conn.getresponse()
		if resp.status != 200:
			raise OSError("HTTP %d %s" % (resp.status, resp.read(200).decode(errors="replace").strip()))
		conn.sock.settimeout(None)  # the stream waits as long as nothing happens
		try:
			listed = docker_get(path, "/containers/json?all=1")
		except BaseException:
			conn.close()
			raise
		for c in listed:
			self.before[("docker", c["Id"])] = ((c.get("Names") or ["/?"])[0].lstrip("/"), c.get("Image") or "?")
		self.socks.append(conn.sock)
		self.live["docker"] = self.live.get("docker", 0) + 1
		self.followed.append("docker's (%s)" % path)
		threading.Thread(target=self.read_docker, args=(conn, resp, path), daemon=True).start()

	def read_docker(self, conn, resp, path):
		why = "ended"
		try:
			while True:
				line = resp.readline()
				if not line:
					break
				try:
					ev = json.loads(line)
				except ValueError:
					continue
				action, actor = ev.get("Action") or ev.get("status") or "", ev.get("Actor") or {}
				attrs = actor.get("Attributes") or {}
				if ev.get("Type") == "network":
					if action == "connect":  # just before its start: the client starting it is still there
						self.event("docker", attrs.get("container"), None)
					continue
				if ev.get("Type") == "container":
					kind = ("create" if action == "create" else "start" if action in ("start", "restart") else
						"exec" if action.startswith(("exec_create", "exec_start")) else None)
					self.event("docker", actor.get("ID") or ev.get("id"), kind, attrs.get("name"), attrs.get("image"), attrs)
		except Exception as e:  # its socket shut (stop), or the daemon gone: nothing more comes either way
			why = "ended (%s: %s)" % (type(e).__name__, e)
		finally:
			with self.lock:
				self.live["docker"] -= 1
				if not self.stopping:
					self.notes.append("CONTAINERS docker's events (%s) %s: a container it starts from now on counts as "
						"outside the job" % (path, why))

	def follow_podman(self, exe):
		proc = subprocess.Popen([exe, "events", "--format", "json", "--filter", "type=container"], stdin=subprocess.DEVNULL,
			stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, preexec_fn=die_with_rig())
		self.helpers.add(proc.pid)
		self.children.append(proc)
		listed = subprocess.run([exe, "ps", "--all", "--no-trunc", "--format", "json"], stdin=subprocess.DEVNULL,
			capture_output=True, timeout=60)
		if listed.returncode or proc.poll() is not None:
			proc.kill()
			proc.wait()
			raise OSError("podman ps exited %s, podman events %s: %s" % (listed.returncode, proc.returncode,
				listed.stderr.decode(errors="replace").strip()[:200]))
		for c in json.loads(listed.stdout or b"[]") or []:
			self.before[("podman", c["Id"])] = ((c.get("Names") or ["?"])[0], c.get("Image") or "?")
		self.live["podman"] = self.live.get("podman", 0) + 1
		self.followed.append("podman's (podman events)")
		threading.Thread(target=self.read_podman, args=(proc,), daemon=True).start()

	def read_podman(self, proc):
		why = "ended"
		try:
			for line in proc.stdout:
				try:
					ev = json.loads(line)
				except ValueError:
					continue
				status = ev.get("Status") or ev.get("status") or ""
				kind = ("create" if status == "create" else "start" if status in ("start", "restart") else
					"exec" if status == "exec" else None)  # init comes just before a start: its client is still there
				self.event("podman", ev.get("ID") or ev.get("id"), kind, ev.get("Name"), ev.get("Image"), ev.get("Attributes"))
		except Exception as e:
			why = "ended (%s: %s)" % (type(e).__name__, e)
		finally:
			with self.lock:
				self.live["podman"] -= 1
				if not self.stopping:
					self.notes.append("CONTAINERS podman's events %s: a container it starts from now on counts as outside "
						"the job" % why)

	def event(self, engine, cid, kind, name=None, image=None, labels=None):
		"""One of a container's events, in an events' thread: the clients that could have made it, among those running
		now and those seen at the container's events in the last RECENT s (a docker start's client may have ended by the
		start's event, but was there as the container joined its network)."""
		if not cid:
			return
		key, now, labels = (engine, cid), time.monotonic(), labels or {}
		clients = self.clients_now(now)
		with self.lock:
			for k in [k for k, seen in self.recent.items() if now - seen[-1][0] > RECENT]:
				del self.recent[k]
			seen = [(t, cs) for t, cs in self.recent.get(key, ()) if now - t <= RECENT] + [(now, clients)]
			self.recent[key] = seen
		if kind is None:
			return
		event = {"kind": kind, "id": cid, "name": name or "", "image": image or "",
			"compose": any(label in labels for label in COMPOSE_LABELS)}
		job, other = [], []
		clients = list({(c.pid, c.start): c for _, cs in seen for c in cs}.values())
		for c in clients:
			could = could_start(c.command, c.words, event)
			if c.mine and could:
				job.append(c)
			elif not c.mine and could is not False:  # one whose command line says too little counts against
				other.append(c)
		# A build step's container (Docker's old builder): made from the image so far, by its ID, and no client names it.
		# Only as it is made: one that was there before and starts again now (a restart policy, docker's API) is no step
		if engine == "docker" and kind == "create" and IMAGE_ID.fullmatch(event["image"]) and not job and not other:
			for c in step_builders(clients):
				(job if c.mine else other).append(c)
		with self.lock:
			self.inbox.append(Sighting(kind, key, name, image, labels.get(JOB_LABEL), job, other))

	def clients_now(self, now):
		"""[Client] for every docker, podman or compose client running now, the newest first: one about to end (a docker
		start's, as its event comes) is read before it does."""
		with self.lock:
			t, clients = self.cache
		if now - t < 0.01:
			return clients
		try:
			pids = sorted((int(n) for n in os.listdir("/proc") if n.isdigit()), reverse=True)
		except OSError:
			pids = []
		clients = []
		for pid in pids:
			comm = read_small("/proc/%d/comm" % pid) if pid not in self.helpers else None
			if comm and comm.strip().decode(errors="replace") in CONTAINER_CLIENTS:
				c = self.client(pid)
				if c:
					clients.append(c)
		with self.lock:
			self.cache = (now, clients)
		return clients

	def client(self, pid):
		"""A Client for a docker, podman or compose client process, or None once it has ended (a zombie keeps its comm,
		but no command line)."""
		st, cmd = proc_stat(pid), read_small("/proc/%d/cmdline" % pid)
		if st is None or not cmd:
			return None
		words = [w for w in cmd.decode(errors="replace").split("\0") if w]
		command, rest = client_command(words)
		return Client(pid, st[2], self.mine(pid, st), command, rest, " ".join(words), st[0])

	def mine(self, pid, st):
		"""Whether a client process is the job's, by Watch.own's rules: it carries the job's RIG_JOB, is in the job's
		session, or is or descends from the job's first process or rig.py; or it runs in one of the job's containers."""
		if self.job:
			env = read_small("/proc/%d/environ" % pid)
			if env and re.search(rb"(?:^|\0)RIG_JOB=" + re.escape(self.job.encode()) + rb"(?:\0|$)", env):
				return True
		if self.sid and st[1] == self.sid:
			return True
		roots, q, (ppid, _, start) = self.roots, pid, st
		for _ in range(64):
			if q in roots:
				return True
			parent = proc_stat(ppid) if ppid > 1 else None
			if parent is None or parent[2] > start:  # ended, or a newer process that took its pid
				break
			q, (ppid, _, start) = ppid, parent
		data = read_small("/proc/%d/cgroup" % pid)
		key = cgroup_container(data.decode(errors="replace")) if data else None
		verdict = self.verdicts.get(key) if key else None
		return bool(verdict and verdict[0])

	@staticmethod
	def keys_of(procs):
		"""{(pid, start): what each process is to the engines}: its own (container_of), or else that of the nearest
		process it descends from that has one: a container's process outside its cgroup (Podman's, with no cgroups of
		its own) gets its conmon's, and what an engine starts (unpigz pulling an image) is the engine's."""
		memo = {}
		for p in procs.values():
			chain, q, key = [], p, None
			while q is not None and len(chain) < 64:
				if q.pid in memo:
					key = memo[q.pid]
					break
				chain.append(q)
				key = getattr(q, "ctr", None)
				if key is not None:
					break
				parent = procs.get(q.ppid)
				q = parent if parent is not None and parent.start <= q.start else None
			for c in chain:
				memo[c.pid] = key
		return {(p.pid, p.start): memo.get(p.pid) for p in procs.values()}

	def look(self, procs, own, t=None):
		"""At each look (Watch.sample), before any process is judged: what each process is to the engines, the events
		since the last look, the containers first seen, and whom the build steps and the engines' daemons work for now.
		own(p): Watch.own for a process; t: the look's time (time.perf_counter's, as Watch.sample's)."""
		self.t = t = time.perf_counter() if t is None else t
		self.keys = self.keys_of(procs)
		self.drain()
		job_on = job_works = job_builds = other_on = other_builds = False
		for p in procs.values():
			words = getattr(p, "client", None)
			if not words or p.pid in self.helpers:
				continue
			command, rest = client_command(words)
			if own(p):
				job_on, job_works = True, job_works or not looking(command)
				job_builds = job_builds or building(command, rest)
			else:  # one whose command line says too little counts against
				other_on = other_on or not looking(command)
				other_builds = other_builds or command is None or building(command, rest)
		members = {}  # key: [Proc] in that container
		for p in procs.values():
			key = self.keys.get((p.pid, p.start))
			if key and key[0] in ("docker", "podman"):
				members.setdefault(key, []).append(p)
		for key, ps in members.items():
			verdict = self.verdicts.get(key)
			if verdict:
				job_on, job_works = job_on or verdict[0], job_works or verdict[0]
			elif key in self.before:
				self.settle(key, False, "running since before the run")
			# No event decided it, but the job started it: Podman's conmon, which a podman run of the job's leaves behind,
			# is rig.py's child (become_subreaper) and the container's processes are conmon's. own(p) is Watch.own, which
			# is True here only by its own rules: this container has no verdict
			elif any(own(p) for p in ps):
				self.settle(key, True, "its processes descend from the job's")
				job_on = job_works = True
			elif self.looks == 0:
				self.settle(key, False, "running as the run began")
			elif not self.live.get(key[0]):
				self.settle(key, False, "%s's events aren't followed%s" % (key[0], " (%s)" % self.why[key[0]] if key[0] in self.why else ""))
			elif self.waited(key, t):  # its event would have come by now
				self.settle(key, False, "no docker or podman client was seen starting it")
		for key, (look, since) in list(self.unnoted.items()):  # decided a look and GRACE s ago, no event has named it
			if self.looks - look >= 1 and t - since >= GRACE:
				self.note(key)
		# An engine tidies up after a client or container that has just ended (containerd, 0.4 cores as a docker build did):
		# its work since the last look was the job's if only the job had one at work then, and nobody else has one now
		self.engine_own, self.build_own = (job_on or self.job_alone) and not other_on, job_builds and not other_builds
		self.job_alone = job_works and not other_on
		self.looks += 1
		self.publish()

	def waited(self, key, t):
		"""Whether a container first seen with no event yet has waited for its event long enough: a look and GRACE s
		(t: the look's time, Watch.sample's)."""
		t = time.perf_counter() if t is None else t
		look, since = self.first.setdefault(key, (self.looks, t))
		return self.looks - look >= 1 and t - since >= GRACE

	def drain(self):
		"""Judge the containers' events since the last look."""
		with self.lock:
			inbox, self.inbox = self.inbox, []
		for s in inbox:
			self.judge(s)

	def judge(self, s):
		"""A container's verdict after one of its events (a Sighting)."""
		if s.name or s.image:
			self.names[s.key] = (s.name or "?", s.image or "?")
		old = self.verdicts.get(s.key)
		if self.job and s.label == self.job:
			self.settle(s.key, True, "labelled %s=%s" % (JOB_LABEL, self.job))
		elif s.kind in ("create", "start"):
			did = "created" if s.kind == "create" else "started"
			if s.other:
				self.settle(s.key, False, "%s by %s%s" % (did, client_text(s.other[0]),
					" (or by the job's %s)" % client_text(s.job[0]) if s.job else ""))
			elif s.job:
				self.settle(s.key, True, "%s by the job's %s" % (did, client_text(s.job[0])))
			# else no client was seen: a detached podman run can end before its event comes. look() decides, by whether
			# its processes descend from the job's
		elif s.kind == "exec" and s.other and (old is None or old[0]):  # undecided too: else descent would make it the job's
			self.settle(s.key, False, "a client outside the job ran a command in it: %s" % client_text(s.other[0]))
		if s.key in self.unnoted and s.key in self.names:  # decided before any event named it: its line, by name
			self.note(s.key)

	def settle(self, key, own, why):
		"""A container's verdict, and a line for the log when it is a new one: at once when its name is known, else once
		an event names it, or a look and GRACE s later (look). A look can decide a container by its processes' descent
		before any of its events comes: Podman's can come seconds after its container starts."""
		old = self.verdicts.get(key)
		self.verdicts[key] = (own, why)
		self.first.pop(key, None)
		if old is None or old[0] != own:
			self.unnoted[key] = (self.looks, self.t)
			if key in self.names or key in self.before:
				self.note(key)

	def note(self, key):
		"""A container's line for the log, from its verdict now."""
		self.unnoted.pop(key, None)
		own, why = self.verdicts[key]
		name, image = self.names.get(key) or self.before.get(key) or ("?", "?")
		with self.lock:
			self.notes.append("CONTAINER %s %s %s (%s): %s, %s" % (key[0], key[1][:12], name, image,
				"the job's" if own else "outside the job", why))

	def owns(self, p):
		"""Whether p works for the job, at the last look: True or False for a container's process, a docker build step's or
		an engine's; None for any other."""
		key = self.keys.get((p.pid, p.start))
		if not key:
			return None
		if key[0] == "engine":
			return self.engine_own
		if key[0] == "build":
			return self.build_own
		verdict = self.verdicts.get(key)
		return bool(verdict and verdict[0])

	def unsure(self, p):
		"""Whether p is in a container whose start is still to be judged (its event on the way): it doesn't count at this
		look, either way."""
		key = self.keys.get((p.pid, p.start))
		return bool(key) and key in self.first and key not in self.verdicts

	def take_notes(self, final=False):
		"""The lines for the log since the last call; final (the run has ended): with those still waiting for a name."""
		for key in list(self.unnoted) if final else ():
			self.note(key)
		with self.lock:
			notes, self.notes = self.notes, []
		return notes

	def rules(self):
		"""What the log says about containers before the job starts; None where no engine is to be seen."""
		if not self.followed and not self.why:
			return None
		text = ("containers: %s events followed. A container that a docker, podman or compose client of the job's creates "
			"or starts during the run (and no other client could have), or that no client was seen making and whose "
			"processes descend from the job's (a detached podman run's), or one labelled %s=%s, is the job's, and so is all "
			"it uses; so are docker's build steps and engine while only the job's clients use them. Any other container is "
			"outside the job" % (" and ".join(self.followed) or "no engine's", JOB_LABEL, self.job))
		for engine, why in sorted(self.why.items()):
			text += ("; %s's events can't be followed (%s): its containers count as outside the job, but those whose "
				"processes descend from the job's" % (engine, why))
		return text

	def jobs_container_pids(self, procs):
		"""The pids of procs in the job's containers (after the job ends: what it left running)."""
		self.drain()
		return {pid for (pid, _), key in self.keys_of(procs).items()
			if key and key[0] in ("docker", "podman") and self.verdicts.get(key, (False,))[0]}

	def left_running(self, procs):
		"""Log lines for the job's containers still running after the job ended."""
		self.drain()
		keys = {key for key in self.keys_of(procs).values()
			if key and key[0] in ("docker", "podman") and self.verdicts.get(key, (False,))[0]}
		return ["CONTAINER still running after the job: %s %s %s (%s); a run that starts while it runs counts it as "
			"outside its job" % ((key[0], key[1][:12]) + (self.names.get(key) or self.before.get(key) or ("?", "?")))
			for key in sorted(keys)]

	def publish(self):
		"""The job's containers, for rig.py status: RIG_ROOT/rig-containers/<job>.json, rewritten when they change."""
		own = sorted([k[0], k[1]] for k, v in self.verdicts.items() if v[0])
		if not self.publishing or not self.job or own == (self.published or []):  # nothing written for a run with none
			return
		self.published = own
		path = published_path(self.job)
		with contextlib.suppress(OSError):
			os.makedirs(os.path.dirname(path), exist_ok=True)
			with open(path + ".tmp", "w", encoding="utf-8") as f:
				json.dump({"job": self.job, "own": own}, f)
			os.replace(path + ".tmp", path)

	@classmethod
	def published_by(cls, job):
		"""For rig.py status: a Containers knowing the containers the running job's rig.py found to be the job's."""
		c = cls(job)
		with contextlib.suppress(OSError, ValueError, TypeError, AttributeError):
			with open(published_path(job), encoding="utf-8") as f:
				data = json.load(f)
			for engine, cid in data["own"] if data.get("job") == job else ():
				c.verdicts[(engine, cid)] = (True, "the job's, as its rig.py found")
		return c

	def stop(self):
		"""Stop following the events (the run has ended)."""
		self.stopping = True
		for sock in self.socks:
			with contextlib.suppress(OSError):
				sock.shutdown(socket.SHUT_RDWR)
		for proc in self.children:
			with contextlib.suppress(OSError):
				proc.terminate()
			try:
				proc.wait(5)
			except subprocess.TimeoutExpired:
				proc.kill()
				proc.wait()
		if self.published is not None:
			with contextlib.suppress(OSError):
				os.remove(published_path(self.job))

def container_tag(p):
	"""' [docker container 3f2a1b4c5d6e]', ' [docker build step]' or ' [container engine]' for a process that is one."""
	key = getattr(p, "ctr", None)
	if not key:
		return ""
	return " [%s]" % ("container engine" if key[0] == "engine" else "docker build step" if key[0] == "build" else
		"%s container %s" % (key[0], key[1][:12]))

# s after the last look before the load can be measured again (half a PERIOD if that is less): CPU time comes in steps of
# 1/100 s, so a look 0.04 s after the last took a program on one core for 2.7
MIN_LOOK = 0.2
CPU_SLACK = 0.1  # cores (Linux): what rounding (CPU time comes in steps of 1/100 s) may add to what the machine used
UNSEEN_CPU = 0.25  # cores (Windows): less than this that no program seen used isn't counted: rig.py's own nvidia-smi, rounding

def nobody(text):
	"""A Proc for load that belongs to no process seen."""
	p = Proc()
	p.pid, p.ppid, p.sid, p.start, p.cpu, p.io = 0, 0, None, 0, 0.0, None
	p.kinds, p.cmd, p.job, p.user = set(), text, None, None
	return p

class Watch:
	"""Which processes are outside the job, and the CPU and disk they use. gpu: the GPU a run holding one GPU
	holds; partners: a function giving the runs holding other GPUs (gpu_holders()), whose jobs are not outside.
	containers: a Containers (Linux), which says which containers, docker build steps and engines are the job's."""

	def __init__(self, job=None, sid=None, root_pid=None, background=None, allow=(), gpu=None, partners=None, containers=None):
		self.job, self.sid, self.root_pid = job, sid, root_pid
		self.containers = containers
		self.background = background
		self.allow = set(allow)  # kinds neither waited for nor counted (--allow): only noted, in self.allowed
		self.allowed = []  # outside the job at the last sample, using only allowed kinds
		self.me = {os.getpid()}
		self.prev, self.prev_t, self.prev_disk = {}, None, None  # prev: {(pid, start): (CPU s, bytes, kids, ppid)}
		self.newest = None  # the latest start at the last look: a process started since is new
		self.cpu_marks = []  # Linux: cpu_times before each of the last two looks (at_most)
		self.owed, self.mute = {}, set()  # children that have ended (ended_children)
		self.prev_cpu = None  # Windows: (all of Windows' CPU s, the job's), at the last look
		self.unseen = None  # how nvidia-smi failed at the last look, so nobody knows who used the GPU, or None
		self.others = {}  # {(pid, start): (Proc, cores)}: programs of another run's job still at work, at the last look
		self.desktops = {}  # (pid, start): Proc, every desktop up at the last sample but the job's own
		self.ancestors = set()
		self.own_pids = set()
		self.own_keys = set()  # (pid, start) of the job's processes at the last sample (gpu<N>.pids), not rig.py's ancestors
		self.pending = {}  # (pid, start): (Proc, first seen): held back at the last sample (holds), not judged yet
		self.gpu, self.partners = gpu, partners
		self.off = []  # the job's processes on a GPU this run doesn't hold, at the last sample
		self.shared = {}  # {GPU: holder} of the runs on other GPUs whose job ran at the last sample
		self.reap = None  # when rig.py adopts what the job leaves behind: the pids its Popens wait for (reap_orphans)

	def own(self, p, procs):
		if p.pid in self.me or (self.job and p.job == self.job) or (self.sid and p.sid == self.sid):
			return True
		if WINDOWS and p.pid in self.ancestors:  # what started rig.py waits for it, and may be a python.exe
			return True
		if self.below(p, procs, self.me | {self.root_pid}):
			return True
		# a process of the job's container, or a docker build step or an engine's daemon working for the job alone
		return bool(self.containers and self.containers.owns(p))

	@staticmethod
	def below(p, procs, roots):
		"""Whether p is one of the pids in roots or descends from one."""
		q, seen = p, 0
		while q and seen < 64:
			if q.pid in roots:
				return True
			parent = procs.get(q.ppid)
			if parent and parent.start > q.start:  # a newer process that reused the parent's pid
				return False
			q, seen = parent, seen + 1
		return False

	def foreign(self, p):
		"""The kinds p uses that count against a run: all but desktop and the allowed ones. For a process of another
		GPU's run's job (Proc.partner), only this run's GPU and the machine's own devices (MACHINE_KINDS)."""
		if getattr(p, "partner", None) is not None:
			on_mine = self.gpu is not None and self.gpu in (getattr(p, "gpus", None) or ())
			return ((p.kinds & MACHINE_KINDS) | ({"gpu"} if on_mine else set())) - self.allow
		return p.kinds - {"desktop"} - self.allow

	def holds(self, p, t):
		"""Whether p, a python.exe whose command line can't be read and that has no rig.py marker (unsure), is
		held back from counting at this look (t: perf_counter): it may be a rig.py that started a moment ago,
		yet to mark itself. Held while it is under MARK_WAIT s old, and first seen under MARK_WAIT s ago (should
		the clock jump back); then it counts as any other. One that ends while held counts at the next look,
		unless it marked itself (sample). Never exempts it."""
		if not getattr(p, "unsure", False):
			return False
		first = self.pending.get((p.pid, p.start), (p, t))[1]
		return t - first < MARK_WAIT and filetime_now() - p.start < MARK_WAIT * 1e7

	def ended_children(self, procs):
		"""{(pid, start): [CPU s, bytes]} to take off what a process's count of its ended children grew by since the
		last look. The kernel adds an ended child's whole use to the parent that waited for it (Linux: CPU and disk;
		macOS: CPU), so a program too short-lived to be seen at two looks shows there. But a child that was seen
		was counted while it ran: that part is owed (self.owed, until its parent has waited for it), so it doesn't
		count twice. When its parent ended too, another ancestor or init got it: it is taken off every ancestor still
		there, for this look. The last moments of the job's own process never count against a parent outside the
		job (self.mute: a held pid's shell)."""
		at, once = {key[0]: key for key in self.prev}, {}
		now = {(p.pid, p.start) for p in procs.values()}
		for key in [k for k in self.owed if k not in now]:
			del self.owed[key]
		self.mute &= now
		for key, (cpu, io, kids, ppid) in self.prev.items():
			if key in now:
				continue
			up, waited = at.get(ppid), True
			for _ in range(64):
				if up is None:
					break
				if up in now:
					o = (self.owed if waited else once).setdefault(up, [0.0, 0.0])
					o[0], o[1] = o[0] + cpu + (kids or 0.0), o[1] + (io or 0)
					if key[0] in self.own_pids:
						self.mute.add(up)
					if waited:
						break
				up, waited = at.get(self.prev[up][3]), False
		return once

	def used(self, p, once):
		"""(CPU s, bytes, the CPU s of them that were children's that have ended) p used since the last look."""
		key, kids = (p.pid, p.start), getattr(p, "kids", None)
		if key not in self.prev:  # started since: all it used. Or missed at the last look: unknown, so nothing
			if self.newest is None or p.start < self.newest:
				return 0.0, 0.0, 0.0
			return p.cpu + (kids or 0.0), p.io or 0, kids or 0.0
		cpu, io, before, _ = self.prev[key]
		io = max(0, p.io - io) if p.io is not None and io is not None else 0
		ended = max(0.0, kids - before) if kids is not None and before is not None else 0.0
		if key in self.mute and ended:
			self.mute.discard(key)
			self.owed.pop(key, None)
			return p.cpu - cpu, 0, 0.0
		owed, now = self.owed.get(key), once.get(key, (0.0, 0.0))
		if owed:
			paid = min(owed[0], ended), min(owed[1], io) if LINUX else 0
			owed[0], owed[1] = owed[0] - paid[0], owed[1] - paid[1]
			ended, io = ended - paid[0], io - paid[1]
		ended = max(0.0, ended - now[0])
		return p.cpu - cpu + ended, max(0, io - now[1]) if LINUX else io, ended

	def at_most(self, load, dt, now):
		"""load ([(cores, MB/s, Proc)]) with what programs that have ended used (Proc.brief) cut to what the whole machine
		can have used by now (cpu_times), and {(pid, start): the cores cut}; Linux. A process's count of its ended children
		takes in all that a child ever used, when it collects it: one that a look missed as it ended (the run before this
		one, its hours of tests included, as it hands over the rig) would else be thousands of cores at the next look. What
		the machine used is counted from before the look before the last one: a program can end at one look and be collected
		by the next."""
		if not self.cpu_marks or not self.cpu_marks[0] or not now:
			return load, {}
		over = sum(getattr(p, "brief", None) or 0.0 for _, _, p in load) - cpu_used(self.cpu_marks[0], now) / dt - CPU_SLACK
		out, cut = [], {}
		for c, b, p in sorted(load, key=lambda x: -(getattr(x[2], "brief", None) or 0.0)):
			x = min(getattr(p, "brief", None) or 0.0, max(0.0, over))
			if x:
				over, p.brief, cut[(p.pid, p.start)] = over - x, p.brief - x, x
			if c - x > 0.05 or b > 1:
				out.append((c - x, b, p))
		return out, cut

	def windows_cpu(self):
		"""Windows: (all of Windows' CPU s, the job's), both with the programs that have ended; None where the job's
		isn't known (a held pid, no job object, a job on another GPU beside it)."""
		if not WINDOWS or (self.partners and self.partners()):
			return None
		job = JOBS.get(self.job)
		if job is None and (self.job or self.root_pid):
			return None
		busy, own = rig_windows.cpu_busy(), job.cpu() if job else 0.0
		return None if busy is None or own is None else (busy, own)

	def sample(self):
		"""(foreign device users, foreign load) now: [(Proc, kinds)], (cores, MB/s, [(cores, MB/s, Proc)],
		MB/s all disks moved or None). The load is None at the first look, and at one too soon after the last to
		measure it (MIN_LOOK): the next one covers that time too."""
		holders = self.partners() if self.partners else []
		if self.reap is not None:  # what rig.py adopted from the job (become_subreaper) and has ended
			reap_orphans(self.reap)
		# Windows' monotonic() ticks every 15.6 ms
		t, mark = time.perf_counter(), cpu_times() if LINUX else None
		procs = scan(self.own_pids, gpus=True) if self.gpu is not None or holders else scan(self.own_pids)
		self.unseen = SMI_FAILED[0]
		disk, all_cpu = disk_bytes(), self.windows_cpu()
		users, load, cpu, io, own_io = [], [], 0.0, 0.0, 0.0
		sides = Sides(procs, holders) if holders else None
		off, own_keys, shared, part_cpu, part_io = [], set(), {}, 0.0, 0.0
		self.allowed = []
		self.ancestors, q = set(), procs.get(os.getpid())
		while q and q.ppid in procs and procs[q.ppid].start <= q.start and q.ppid not in self.ancestors:
			self.ancestors.add(q.ppid)
			q = procs[q.ppid]
		# Before anything is judged: which containers are the job's, and whom docker's build steps and engine work for
		if self.containers:
			self.containers.look(procs, lambda p: self.own(p, procs), t)
		unsure = self.containers.unsure if self.containers else (lambda p: False)
		own, measured = set(), self.prev_t is not None and t > self.prev_t and t - self.prev_t >= min(MIN_LOOK, PERIOD / 2)
		held, self.others, once, own_cpu = {}, {}, self.ended_children(procs) if measured else {}, 0.0
		for p in procs.values():
			if unsure(p):  # in a container whose start's event is still on its way: judged at the next look
				continue
			key, c, b = (p.pid, p.start), 0.0, 0.0
			if measured:
				dt = t - self.prev_t
				c, b, ended = self.used(p, once)
				c, b, p.brief = c / dt, b / 1e6 / dt, ended / dt
			if self.own(p, procs):
				own.add(p.pid)
				if p.job is None or p.job != self.job:  # not in the job object (Windows): rig.py and what started it
					own_cpu += c
				if p.pid not in self.ancestors:  # what started rig.py (a shell, explorer.exe) is no job's to list
					own_keys.add(key)
				own_io += b
				if self.gpu is not None and set(getattr(p, "gpus", None) or ()) - {self.gpu}:
					off.append(p)
				continue
			side = sides.side(p) if sides else None
			if side is not None:  # another GPU's run's job: its load is its own, and only some uses count
				p.partner = side
				part_cpu, part_io = part_cpu + c, part_io + b
				if p.pid not in sides.rigs:
					shared[side] = next(h for h in holders if h["gpu"] == side)
				if self.foreign(p):
					users.append(p)
				continue
			if self.foreign(p):
				if self.holds(p, t):  # its load still counts
					held[key] = (p, self.pending.get(key, (p, t))[1])
				else:
					users.append(p)
			elif p.kinds & self.allow:
				self.allowed.append(p)
			cpu, io = cpu + c, io + b
			if c > 0.05 or b > 1:
				load.append((c, b, p))
				if p.job and p.job != self.job and p.pid not in self.ancestors:
					self.others[key] = (p, c)
		if measured and LINUX:
			load, cut = self.at_most(load, t - self.prev_t, cpu_times())
			cpu -= sum(cut.values())
			left = {(p.pid, p.start) for _, _, p in load}  # one with nothing left of its load isn't at work
			self.others = {key: (p, c - cut.get(key, 0.0)) for key, (p, c) in self.others.items() if key in left}
		# One held back at the last look that has ended since: another rig.py if it marked itself, else it counts
		ended = [p for key, (p, first) in self.pending.items()
			if key not in held and (key[0] not in procs or procs[key[0]].start != key[1])]
		if ended:
			marked = rig_marks()
			users += [p for p in ended if (p.pid, p.start) not in marked]
		self.pending = held
		self.own_pids, self.own_keys, self.off, self.shared = own, own_keys, off, shared
		# The desktops up, but the job's own: a desktop in the job's container (or one the job started) is the job's
		self.desktops = {(p.pid, p.start): p for p in procs.values() if "desktop" in p.kinds and p.pid not in own and not unsure(p)}
		if measured or self.prev_t is None:
			self.prev = {(p.pid, p.start): (p.cpu, p.io, getattr(p, "kids", None), p.ppid) for p in procs.values()}
			self.newest = max([p.start for p in procs.values() if p.start is not None], default=None)
			self.cpu_marks = self.cpu_marks[-1:] + [mark]
		# Known background (background.json), each entry's processes together: within its ceilings it is
		# taken out of what is left (rest); above them it stays in, as anything else's load would. Only
		# processes in load (over 0.05 cores or 1 MB/s) are looked at: the rest of a listed program stays in
		bg, seen = self.background, {}
		for c, b, p in load if bg and bg.entries else ():
			i = bg.match(p)
			if i is not None:
				s = seen.setdefault(i, [0.0, 0.0])
				s[0], s[1] = s[0] + c, s[1] + b
		disks = None
		if measured and disk is not None and self.prev_disk is not None:
			disks = max(0.0, (disk - self.prev_disk) / 1e6 / (t - self.prev_t))
		# On Windows a program's count is all its I/O, disk or not (a security agent's reached 6,102 MB/s with
		# the disks at a few): against its ceiling goes at most what the disks moved
		background, bg_cpu, bg_io = [], 0.0, 0.0
		for i, (c, b) in sorted(seen.items()):
			e, disk_b = bg.entries[i], b if disks is None else min(b, disks)
			ok = c <= e["cpu"] and disk_b <= e["io"]
			background.append((e["label"], c, disk_b, ok))
			if ok:  # taken out of the load: all its CPU, and all its I/O as counted
				bg_cpu, bg_io = bg_cpu + c, bg_io + b
		if measured and all_cpu and self.prev_cpu:
			# Windows doesn't add an ended program's CPU to its parent's, but its own total and the job object's have it:
			# what neither the job nor any program seen used was by programs too short-lived to be seen
			c = (all_cpu[0] - self.prev_cpu[0] - all_cpu[1] + self.prev_cpu[1]) / (t - self.prev_t) - own_cpu - cpu
			if c > UNSEEN_CPU:
				cpu += c
				load.append((c, 0.0, nobody("[programs that ended between two looks]")))
		rest_cpu, rest_io = cpu - bg_cpu, io - bg_io
		if disks is not None:
			# What outside programs read and wrote, as far as it reached a disk; and at least what the
			# disks moved beyond the job's own reads and writes, which catches writes that Windows'
			# file cache took and the kernel wrote out later, after their program had gone. What is left
			# once the background is out: the same, with its reads and writes taken off the disks' too. Another
			# GPU's run's job's reads and writes are its own, as the job's are
			io = max(min(io, disks), disks - own_io - part_io)
			rest_io = max(min(rest_io, disks), disks - own_io - part_io - bg_io)
			part_io = min(part_io, disks)
		if measured or self.prev_t is None:
			self.prev_disk, self.prev_t, self.prev_cpu = disk, t, all_cpu
		load.sort(key=lambda x: -(x[0] + x[1] / 50))
		return users, Load(cpu, io, load, disks, max(0.0, rest_cpu), max(0.0, rest_io), background,
			(part_cpu, part_io) if holders else None) if measured else None

def describe(p, width=150):
	gpus, side = getattr(p, "gpus", None), getattr(p, "partner", None)
	return "%d %s %s%s%s%s%s" % (p.pid, ",".join(sorted(p.kinds)) or "-", cmdline(p)[:width],
		" (command line unreadable, no rig.py marker)" if getattr(p, "unsure", False) else "",
		" [on GPU %s]" % ",".join(str(i) for i in sorted(gpus)) if gpus else "",
		" [the job of the run holding GPU %d]" % side if side is not None else "", container_tag(p))

def desktop_text(desktops, short=False):
	if WINDOWS:
		names = sorted(set(p.cmd for p in desktops.values()), key=str.lower)
		return "none" if not names else "%d processes" % len(desktops) if short else "%d processes: %s" % (
			len(desktops), ", ".join(names))
	return ", ".join(sorted(set("%s (%s%s)" % (p.cmd.split()[0].rsplit("/", 1)[-1], p.user or "?",
		", the login screen" if p.user == "gdm" else "") for p in desktops.values()))) or "none"

def background_text(background):
	return "; ".join("%s %.1f cores %.0f MB/s%s" % (label, c, b, "" if ok else " ABOVE its ceiling")
		for label, c, b, ok in background)

def brief_text(p):
	"""' (0.9 cores of it by programs it started, which have ended)', when that is what a process's load was."""
	brief = getattr(p, "brief", None) or 0.0
	return " (%.1f cores of it by programs it started, which have ended)" % brief if brief >= 0.05 else ""

def load_text(load, n=3):
	cpu, io, top, disks = load[:4]
	text = "cpu %.1f cores, disk %.0f MB/s%s; %s" % (cpu, io, "" if disks is None else " (all disks %.0f)" % disks, "; ".join(
		"%d %.1f cores %.0f MB/s %s%s%s" % (p.pid, c, b, cmdline(p)[:80], container_tag(p), brief_text(p)) for c, b, p in top[:n])
		or "nothing")
	background = getattr(load, "background", None)
	if background:
		text += "; background (background.json): %s; the rest: cpu %.1f cores, disk %.0f MB/s" % (
			background_text(background), load.rest_cpu, load.rest_io)
	return text

def overloaded(load, args):
	"""All the load outside the job is above --cpu or --io (a LOAD line in the log)."""
	return load is not None and (load[0] > args.cpu or load[1] > args.io)

def foreign_load(load, args):
	"""What is left of the load once listed background within its ceiling is out is above --cpu or --io; with
	--strict, all of it."""
	if getattr(args, "strict", False) or not hasattr(load, "rest_cpu"):
		return overloaded(load, args)
	return load is not None and (load.rest_cpu > args.cpu or load.rest_io > args.io)

def streak(flags):
	"""The most True in a row."""
	best = run = 0
	for f in flags:
		run = run + 1 if f else 0
		best = max(best, run)
	return best

def looks_text(n, period=None):
	period = PERIOD if period is None else period
	return "%d look%s (%s s)" % (n, "" if n == 1 else "s", "%g" % round(n * period, 1))

class LoadTrack:
	"""The CPU and disk load outside the job, look by look through a run, for its last line.

	A look is 'load' when what is left once listed background is out is above --cpu or --io, 'background'
	when only listed background (within its ceilings) took the load above them. Load counts (contaminates)
	only when it lasts: --load-looks looks in a row (2), or more than --load-share of the run's looks (0.2);
	a moment of it is logged and named on the last line, but the run stays clean. Background contaminates
	only when it covers more of the run than background.json allows. --strict: every look above the limits
	counts at once, background or not, as before 13 November 2026."""

	def __init__(self, args, background=None):
		self.args, self.bg = args, background or Background()
		self.strict = getattr(args, "strict", False)
		self.need, self.share = getattr(args, "load_looks", 2), getattr(args, "load_share", 0.2)
		self.states = []  # per look: None, "load" or "background"
		self.peak = [0.0, 0.0]  # the most cores and MB/s of 'load' looks (what is left)
		self.bg_peak = {}  # label: [cores, MB/s] at most, within its ceiling

	def add(self, load):
		if load is None:
			return None
		state = None
		if foreign_load(load, self.args):
			state = "load"
			cpu, io = (load.cpu, load.io) if self.strict else (load.rest_cpu, load.rest_io)
			self.peak = [max(self.peak[0], cpu), max(self.peak[1], io)]
		elif overloaded(load, self.args):
			state = "background"
			for label, c, b, ok in load.background:
				if ok:
					p = self.bg_peak.setdefault(label, [0.0, 0.0])
					p[0], p[1] = max(p[0], c), max(p[1], b)
		self.states.append(state)
		return state

	def verdict(self):
		"""(load sightings that count, background contaminates, notes for the last line)."""
		looks = len(self.states)
		n = self.states.count("load")
		longest = streak(s == "load" for s in self.states)
		notes, counted = [], 0
		if n:
			lasts = self.strict or longest >= self.need or n > self.share * looks
			counted = n if lasts else 0
			notes.append("%sload outside the job in %d of %d looks, longest %s in a row, peak %.1f cores, %.0f MB/s%s" % (
				"" if lasts else "brief ", n, looks, looks_text(longest), self.peak[0], self.peak[1],
				"" if lasts else " (not counted: under %d looks in a row and %d%% of the run)" % (
					self.need, round(100 * self.share))))
		b = self.states.count("background")
		too_much = False
		if b:
			allowed = self.bg.allowed(looks)
			too_much = b > allowed
			notes.append("background (background.json) above the limits in %d of %d looks, longest %s in a row%s: %s" % (
				b, looks, looks_text(streak(s == "background" for s in self.states)),
				", more than the %d allowed" % allowed if too_much else "",
				", ".join("%s peak %.1f cores, %.0f MB/s" % (k, c, io) for k, (c, io) in self.bg_peak.items())))
		return counted, too_much, notes

# The locks. Each has acquire (wait for it, or exit 75), record (say who holds it and for which job),
# ours (still held by this rig.py), release, and state/describe for status and break.

ENDED = " (its rig.py has ended, but its job runs on"

class Flock:
	"""Linux: a flock on LOCK while a run holds the rig (released by the kernel if rig.py dies), and
	RIG_BUSY saying who, from the moment its rig.py has the flock, and the pid and start of its job
	('<owner> <tag> since <date time> rigpid=<pid> [job=<job> pid=<pid> pidstart=<t>]'). A rig.py that
	was killed (SIGKILL, the OOM killer) loses its flock but leaves its job running, so the rig stays
	held, by RIG_BUSY, until that job ends (as FileLock does). It holds the whole machine only: one GPU at a
	time needs the file lock."""

	gpu = None

	def __init__(self):
		self.fd, self.orphan = None, False

	def tick(self, own):
		pass

	def text(self):
		try:
			with open(INFO) as f:
				return f.read().strip()
		except OSError:
			return ""

	def state(self):
		"""('held' or 'free', what RIG_BUSY says). Held while a rig.py holds the flock, or while the job
		RIG_BUSY names runs on after its rig.py ended (self.orphan)."""
		os.makedirs(ROOT, exist_ok=True)
		fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o664)
		try:
			fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
			held = False
		except OSError:
			held = True
		finally:
			os.close(fd)
		text = self.text()
		self.orphan = not held and job_runs(text)
		return ("held" if held or self.orphan else "free"), text

	def describe(self, state, text):
		text = text or "(no RIG_BUSY)"
		if state == "held" and self.orphan and ENDED not in text:
			text += ENDED + "; the rig is free once it ends)"
		return text

	def acquire(self, owner, tag, no_wait):
		os.makedirs(ROOT, exist_ok=True)
		self.owner, self.tag = owner, tag
		self.fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o664)
		try:
			fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
		except OSError:
			if no_wait:
				say("rig busy: %s" % (self.text() or "(no RIG_BUSY)"))
				sys.exit(75)
			say("rig busy: %s; waiting..." % (self.text() or "(no RIG_BUSY)"))
			fcntl.flock(self.fd, fcntl.LOCK_EX)
		# The flock is ours. But a rig.py that was killed lost its flock and left its job running: the rig
		# is that job's until it ends. RIG_BUSY goes on naming it (a guarded script it starts looks for its
		# job there), and says who waits for it
		text, said, self.orphan = self.text(), None, True
		while job_runs(text):
			if no_wait:
				say("rig busy: %s" % self.describe("held", text))
				os.close(self.fd)
				self.fd = None
				sys.exit(75)
			if said is None:
				self.write(text.split(ENDED)[0] + ENDED + ", and %s %s waits for it since %s rigpid=%d)" % (
					owner, tag, time.strftime("%F %T"), os.getpid()))
			if said is None or time.monotonic() - said > 300:
				say("rig busy: %s; waiting..." % self.describe("held", text))
				said = time.monotonic()
			time.sleep(PERIOD)
			text = self.text()
		self.orphan = False
		self.since = time.strftime("%F %T")
		self.record()

	def record(self, job=None, pid=None, note=""):
		"""pid None: the job is about to start (its name is known before its pid)."""
		line = "%s %s since %s rigpid=%d" % (self.owner, self.tag, self.since, os.getpid())
		if job:
			line += " job=%s %s" % (job, "starting" if pid is None else "pid=%d pidstart=%d" % (pid, proc_start(pid) or 0))
		self.write(line + note)

	def write(self, line):
		tmp = INFO + ".tmp"
		with open(tmp, "w") as f:
			f.write(line + "\n")
		os.replace(tmp, INFO)

	def ours(self):
		return True

	def clear(self):
		try:
			with open(INFO, "w"):
				pass
		except OSError:
			pass

	def clear_stale(self):
		"""Empty RIG_BUSY if nothing holds the rig (status, break): under the flock, so that the line of a
		rig.py taking the rig this moment stays. False if the rig is held."""
		fd = os.open(LOCK, os.O_RDWR | os.O_CREAT, 0o664)
		try:
			try:
				fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
			except OSError:
				return False
			if job_runs(self.text()):
				return False
			self.clear()
			return True
		finally:
			os.close(fd)

	def release(self):
		if self.fd is not None:
			self.clear()
			os.close(self.fd)
			self.fd = None

@contextlib.contextmanager
def guarded(path):
	"""Only one rig.py at a time between reading the lock file and replacing it: an OS lock on
	<path>.guard, which the OS releases if rig.py dies."""
	fd = os.open(path + ".guard", os.O_RDWR | os.O_CREAT, 0o664)
	try:
		if WINDOWS:
			while True:
				try:
					msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
					break
				except OSError:
					time.sleep(0.05)
		else:
			fcntl.flock(fd, fcntl.LOCK_EX)
		yield
	finally:
		if WINDOWS:
			try:
				os.lseek(fd, 0, 0)
				msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
			except OSError:
				pass
		os.close(fd)

def retry(f, *args):
	"""f(*args), again for up to 2 s while Windows says another process has the file open."""
	for i in range(40):
		try:
			return f(*args)
		except PermissionError:
			if i == 39:
				raise
			time.sleep(0.05)

# The file lock's other files, in ROOT beside gpu.lock (one GPU at a time, and who waits; see the docstring)
SHARED = "per-gpu"  # the first word of gpu.lock's line while runs hold single GPUs
QUEUE = "rig-queue"  # one ticket per waiting rig.py (or rig_hold.ps1): '<time ns since 1970, 20 digits>-<pid>'

def read_text(path):
	"""A lock file's line; None if there is no file, '' if it is empty (written so by hand, or by an older
	rig_hold.ps1, which wrote its line once it had created the file; rig.py's and rig_hold.ps1's are whole at once)
	or can't be read. On Windows a file that another process is replacing or deleting refuses to open for that
	moment (PermissionError): it is read again 10 ms later, for up to 0.2 s, as rig_hold.ps1, rig_desktop.ps1 and
	rig_guard.ps1 read it again."""
	for i in range(20):
		try:
			with open(path, encoding="utf-8", errors="replace") as f:
				return f.read().strip()
		except FileNotFoundError:
			return None
		except PermissionError:
			if not WINDOWS or i == 19:
				return ""
			time.sleep(0.01)
		except OSError:
			return ""

def file_age(path):
	try:
		return time.time() - os.path.getmtime(path)
	except OSError:
		return 0.0

def line_file(path, line):
	"""A new file beside path holding line, whole, for write_line or create_line to put in its place. A file of the
	same name left by a rig.py that died is removed first, never opened: it may be another name of a lock file."""
	tmp = "%s.%d.tmp" % (path, os.getpid())
	with contextlib.suppress(FileNotFoundError):
		retry(os.remove, tmp)
	with open(tmp, "x", encoding="utf-8") as f:
		f.write(line + "\n")
	return tmp

def write_line(path, line):
	"""Replace path's line at once: a reader without the guard (rig.py status, rig_guard.ps1, rig_hold.ps1,
	rig_desktop.ps1) finds the old line or the new one, never an empty file or half a line, as it would if the
	file were truncated and written in place. On Windows a reader's open handle stops the replace; one that keeps
	it open past retry's 2 s (Get-Content -Wait) doesn't stop the write: the line is then written in place."""
	tmp = line_file(path, line)
	try:
		retry(os.replace, tmp, path)
		return
	except PermissionError:
		pass
	finally:
		with contextlib.suppress(OSError):
			os.remove(tmp)  # there still if the replace failed
	def write():
		with open(path, "w", encoding="utf-8") as f:
			f.write(line + "\n")
	retry(write)

def create_line(path, line):
	"""Create path holding line, whole, only if it is absent (as O_EXCL would, without the moment an O_EXCL file
	is empty): True if created, False if path exists. Something without the guard (a line written by hand) may
	create it at the same moment; its line is never written over. POSIX: a hard link, which fails if path exists.
	Windows: a rename, which fails there if path exists, and leaves no second name of the file, which a reader's
	open handle would keep rig.py from removing. rig_hold.ps1's CreateLine does the same with a .NET File.Move."""
	tmp = line_file(path, line)
	try:
		if WINDOWS:
			retry(os.rename, tmp, path)
		else:
			os.link(tmp, path)
		return True
	except FileExistsError:
		return False
	finally:
		with contextlib.suppress(OSError):
			os.remove(tmp)

def line_state(text, age):
	"""A lock line's state, as rig.py has always read gpu.lock: 'free' (no file), 'held' (its rig.py or its job
	runs), 'stale' (both have ended), 'hand' (no rigpid: written by hand; an empty one over 60 s old is stale)."""
	if text is None:
		return "free"
	m = re.search(r"\brigpid=(\d+) rigstart=(-?\d+)", text)
	if not m:
		return "stale" if text == "" and age > 60 else "hand"
	pids = [(int(m.group(1)), int(m.group(2)))] + ([named_job(text)] if named_job(text) else [])
	return "held" if any(alive(pid, start) for pid, start in pids) else "stale"

def is_shared(text):
	return bool(text) and text.split(" ", 1)[0] == SHARED

def lock_holder(text):
	"""What a lock line says: owner, tag, since, job, rig (rig.py's (pid, start)) and jobpid (the job's, or None)."""
	text = text or ""
	words = text.split()
	m = re.search(r"\brigpid=(\d+) rigstart=(-?\d+)", text)
	job, since = re.search(r"\bjob=(\S+)", text), re.search(r"\bsince (\S+ \S+)", text)
	return {"owner": words[0] if words else "?", "tag": words[1] if len(words) > 1 else "?",
		"since": since.group(1) if since else "?", "job": job.group(1) if job else None,
		"rig": (int(m.group(1)), int(m.group(2))) if m else None, "jobpid": named_job(text)}

def gpu_lock_path(i):
	return os.path.join(ROOT, "gpu%d.lock" % i)

def gpu_pids_path(i):
	return os.path.join(ROOT, "gpu%d.pids" % i)

def gpu_locks():
	"""[(GPU, path, state, line)] of every gpu<N>.lock (line_state), by GPU."""
	try:
		names = os.listdir(ROOT)
	except OSError:
		return []
	out = []
	for name in names:
		m = re.match(r"gpu(\d+)\.lock$", name)
		if m:
			path = os.path.join(ROOT, name)
			text = read_text(path)
			if text is not None:
				out.append((int(m.group(1)), path, line_state(text, file_age(path)), text))
	return sorted(out)

def published(i):
	"""{(pid, start)} of the job's processes that the run holding GPU i lists in gpu<i>.pids."""
	out = set()
	for line in (read_text(gpu_pids_path(i)) or "").splitlines():
		f = line.split()
		if len(f) == 2 and f[0].isdigit() and re.match(r"-?\d+$", f[1]):
			out.add((int(f[0]), int(f[1])))
	return out

def gpu_holders():
	"""The runs holding single GPUs: [lock_holder(line) plus gpu, line, state ('held', or 'hand' for a line being
	written) and pids (published)], by GPU."""
	out = []
	for i, path, state, text in gpu_locks():
		if state in ("held", "hand"):
			h = lock_holder(text)
			h.update(gpu=i, line=text, state=state, pids=published(i))
			out.append(h)
	return out

def holders_but(gpu):
	"""A function giving the runs holding GPUs other than gpu (Watch's partners)."""
	return lambda: [h for h in gpu_holders() if h["gpu"] != gpu and h["state"] == "held"]

def shared_line(holders):
	"""gpu.lock's line while runs hold single GPUs (holders, all 'held'), or None without one. Read as rig.py has
	always read gpu.lock (by rig_hold.ps1, a GPU queue, an older rig.py, rig_guard's check for its job=), it holds
	the machine while a holder runs: its rigpid and pid are the one holder's rig.py and job, or a live process of
	each of the first two (no more fit; each gpu<N>.lock still holds its own GPU), and it names every holder's job=."""
	if not holders:
		return None
	if len(holders) == 1:
		pair = [holders[0]["rig"], holders[0]["jobpid"]]
	else:
		pair = [h["rig"] if h["rig"] and alive(*h["rig"]) else (h["jobpid"] or h["rig"]) for h in holders[:2]]
	pair = [x for x in pair if x]
	if not pair:
		return None
	def clean(text):
		return str(text).replace("=", "-")  # nothing in the list that a reader would take for a pid=
	line = "%s %s since %s rigpid=%d rigstart=%d" % (SHARED, "+".join(str(h["gpu"]) for h in holders),
		min(h["since"] for h in holders), pair[0][0], pair[0][1])
	if len(pair) > 1:
		line += " pid=%d pidstart=%d" % pair[1]
	return line + " (GPUs held one at a time, each in its gpu<N>.lock: %s)" % "; ".join("GPU %d %s %s%s" % (
		h["gpu"], clean(h["owner"]), clean(h["tag"]), " job=%s " % h["job"] if h["job"] else "") for h in holders)

def queue_folder():
	return os.path.join(ROOT, QUEUE)

def tickets(prune=False):
	"""[(name, fields)] of who waits in line, oldest first: the tickets whose rig.py (or rig_hold.ps1) still runs.
	prune (under the guard): remove the others, and any <ticket>.tmp over 60 s old (one whose rename failed)."""
	try:
		listed = os.listdir(queue_folder())
	except OSError:
		return []
	names = sorted(n for n in listed if re.match(r"\d+-\d+$", n))
	for name in listed if prune else ():
		path = os.path.join(queue_folder(), name)
		if name.endswith(".tmp") and file_age(path) > 60:
			with contextlib.suppress(OSError):
				os.remove(path)
	out = []
	for name in names:
		path = os.path.join(queue_folder(), name)
		f = fields(read_text(path) or "")
		try:
			who = (int(f["rigpid"]), int(f["rigstart"]))
		except (KeyError, ValueError):
			who = None
		if (who and alive(*who)) or (who is None and file_age(path) < 60):
			out.append((name, f))
		elif prune:
			with contextlib.suppress(OSError):
				os.remove(path)
	return out

def want_text(want):
	return "the whole machine" if want in ("whole", None) else "GPU %s" % want[3:]

def conflicts(a, b):
	"""Whether two waiters want the same: the whole machine wants every GPU."""
	return a == "whole" or b == "whole" or a == b

def ticket_text(f):
	return "%s %s for %s, waiting since %s" % (f.get("owner", "?"), f.get("tag", "?"), want_text(f.get("want", "whole")),
		f.get("since", "?"))

class FileLock:
	"""Windows (or RIG_LOCK=file): ROOT/gpu.lock, created only if it is absent (create_line; rig_hold.ps1's
	CreateLine), and written whole at once (create_line, write_line), so a reader never finds it empty; one line
	long: '<owner> <tag> since <date time> rigpid=<pid> rigstart=<t> [job=<job> pid=<pid> pidstart=<t>]'.
	It counts as free once both pids have ended, so a crash leaves nothing to clean up. A line
	without rigpid was written by hand, and holds the rig until its writer deletes it (or break).

	gpu: hold that GPU alone, in ROOT/gpu<N>.lock (the same line), while gpu.lock carries the per-gpu line
	(shared_line), kept current under the guard by every rig.py that looks (sync). Every lock file changes under
	one guard, gpu.lock.guard's (as rig_hold.ps1 and the GPU queue take it). A waiting rig.py has a ticket in
	ROOT/rig-queue, and takes what it waits for only when no earlier ticket wants the same (conflicts)."""

	def __init__(self, gpu=None):
		self.path = os.path.join(ROOT, "gpu.lock")
		self.gpu = gpu
		self.mine = self.path if gpu is None else gpu_lock_path(gpu)  # the file this lock holds
		self.want = "whole" if gpu is None else "gpu%d" % gpu
		self.line = self.ticket = self.published = None

	def text(self):
		"""gpu.lock's line; None if there is no lock."""
		return read_text(self.path)

	def age(self):
		return file_age(self.path)

	def state(self):
		"""(state, line) of the machine: 'free', 'held' (a live rig.py or job), 'stale' (both ended), 'hand' (written
		by hand), or 'shared': runs hold single GPUs, and line is what gpu.lock says of them (shared_line)."""
		text = self.text()
		if text is not None and not is_shared(text):
			return line_state(text, self.age()), text
		holders = gpu_holders()
		if holders:
			return "shared", shared_line([h for h in holders if h["state"] == "held"]) or text or holders[0]["line"]
		return ("free", "") if text is None else ("stale", text)

	def describe(self, state, text):
		if state == "hand":
			return "%s (gpu.lock written by hand %s, %.1f h ago: it holds the rig until whoever wrote it " \
				"deletes it, or rig.py break)" % (repr(text), time.strftime("%F %T", time.localtime(time.time() - self.age())),
				self.age() / 3600)
		return text

	def sync(self):
		"""Under the guard: remove the GPUs' locks whose rig.py and job have ended (and their gpu<N>.pids), and the
		tickets of rig.py processes that have ended; then make gpu.lock say what the GPUs' locks hold (shared_line),
		or remove its per-gpu line once none is held. A whole-machine line in gpu.lock is left alone. Returns what
		it removed, to say."""
		notes = []
		for i, path, state, text in gpu_locks():
			if state == "stale":
				notes.append("%s stale gpu%d.lock removed (its rig.py and job have ended): %s" % (time.strftime("%T"), i, text))
				retry(os.remove, path)
				with contextlib.suppress(OSError):
					os.remove(gpu_pids_path(i))
		tickets(prune=True)
		want = shared_line([h for h in gpu_holders() if h["state"] == "held"])
		text = self.text()
		if want and text is None:
			if not create_line(self.path, want):  # written this moment by something that doesn't use the guard
				return notes
		elif want and is_shared(text) and text != want:
			write_line(self.path, want)
		elif not want and is_shared(text) and not gpu_holders():
			retry(os.remove, self.path)
		return notes

	def ahead(self):
		"""The tickets before this rig.py's (all of them, if it has none) that want what it wants, or the whole machine."""
		me = str(os.getpid())
		return [f for name, f in tickets() if (self.ticket is None or name < self.ticket) and f.get("rigpid") != me
			and conflicts(self.want, f.get("want", "whole"))]

	def try_take(self):
		"""Under the guard: take what this lock is for, if it is free and nobody earlier in line wants it too. None
		once taken; else what keeps it, for 'rig busy: ...'."""
		text = self.text()
		if text is not None and not is_shared(text) and line_state(text, self.age()) == "stale":
			say("%s stale gpu.lock removed (its rig.py and job have ended): %s" % (time.strftime("%T"), text))
			retry(os.remove, self.path)
		for note in self.sync():
			say(note)
		text = self.text()
		if text is not None and not is_shared(text):  # the whole machine is held, or gpu.lock was written by hand
			return self.describe(line_state(text, self.age()), text)
		holders = gpu_holders()
		if self.gpu is None and holders:
			return self.state()[1]
		mine = [h for h in holders if h["gpu"] == self.gpu]
		if mine:
			return "GPU %d: %s" % (self.gpu, mine[0]["line"])
		ahead = self.ahead()
		if ahead:
			return "%s is free, but in line before this run: %s" % (want_text(self.want), "; ".join(ticket_text(f) for f in ahead))
		self.since = time.strftime("%F %T")
		line = self._line()
		if not create_line(self.mine, line):  # written this moment by something that doesn't use the guard
			return self.describe("hand", read_text(self.mine) or "")
		self.line = line
		if self.gpu is not None:
			self.sync()
			if not is_shared(self.text()):  # gpu.lock written this moment by something without the guard
				retry(os.remove, self.mine)
				self.line = None
				return self.describe("hand", self.text() or "")
		return None

	def write_ticket(self):
		"""Stand in line: ROOT/rig-queue/<now in ns>-<pid>, saying what this rig.py waits for."""
		os.makedirs(queue_folder(), exist_ok=True)
		name = "%020d-%d" % (time.time_ns(), os.getpid())
		path = os.path.join(queue_folder(), name)
		def clean(text):
			return re.sub(r"[;=\s]", "-", str(text))
		with open(path + ".tmp", "w", encoding="utf-8") as f:
			f.write("want=%s; owner=%s; tag=%s; since=%s; rigpid=%d; rigstart=%d\n" % (self.want, clean(self.owner),
				clean(self.tag), time.strftime("%F %T"), os.getpid(), proc_start(os.getpid()) or 0))
		retry(os.replace, path + ".tmp", path)
		self.ticket = name

	def drop_ticket(self):
		if self.ticket:
			with contextlib.suppress(OSError):
				os.remove(os.path.join(queue_folder(), self.ticket))
			self.ticket = None

	def acquire(self, owner, tag, no_wait):
		os.makedirs(ROOT, exist_ok=True)
		self.owner, self.tag, said, last = owner, tag, None, None
		try:
			while True:
				with guarded(self.path):
					busy = self.try_take()
					if busy is None:
						self.drop_ticket()
						return
					if not no_wait and self.ticket is None:
						self.write_ticket()
				if no_wait:
					say("rig busy: %s" % busy)
					sys.exit(75)
				if busy != last or time.monotonic() - said > 300:
					say("rig busy: %s; waiting..." % busy)
					said, last = time.monotonic(), busy
				time.sleep(PERIOD)
		except BaseException:
			self.drop_ticket()
			raise

	def _line(self, job=None, pid=None, note=""):
		line = "%s %s since %s rigpid=%d rigstart=%d" % (self.owner, self.tag, self.since, os.getpid(), proc_start(os.getpid()) or 0)
		if job:  # pid None: the job is about to start
			line += " job=%s %s" % (job, "starting" if pid is None else "pid=%d pidstart=%d" % (pid, proc_start(pid) or 0))
		return line + note

	def _record(self, job=None, pid=None, note=""):
		line = self._line(job, pid, note)
		write_line(self.mine, line)
		self.line = line

	def record(self, job=None, pid=None, note=""):
		if self.gpu is None:
			self._record(job, pid, note)
			return
		with guarded(self.path):  # gpu.lock's per-gpu line names the job too
			self._record(job, pid, note)
			self.sync()

	def tick(self, own):
		"""Every look of a run holding one GPU: list its job's processes (own: {(pid, start)}) in gpu<N>.pids, for the
		runs on other GPUs to know them by, and keep gpu.lock's line current (a holder whose rig.py was killed)."""
		if self.gpu is None or self.line is None:
			return
		with contextlib.suppress(OSError):
			text = "".join("%d %d\n" % k for k in sorted(own))
			if text != self.published:
				path = gpu_pids_path(self.gpu)
				tmp = "%s.%d.tmp" % (path, os.getpid())
				with open(tmp, "w", encoding="utf-8") as f:
					f.write(text)
				retry(os.replace, tmp, path)
				self.published = text
			with guarded(self.path):
				self.sync()

	def ours(self):
		"""Whether the lock is still this run's; for one GPU, also whether gpu.lock still says GPUs are held one at
		a time (a whole-machine line written over it means someone took the machine meanwhile)."""
		if self.line is None:
			return True
		if read_text(self.mine) not in (self.line, ""):
			return False
		text = self.text() if self.gpu is not None else None
		return text is None or text == "" or is_shared(text)

	def release(self):
		self.drop_ticket()
		if self.line is None:
			return
		with guarded(self.path):
			text = read_text(self.mine)
			if text == self.line:
				retry(os.remove, self.mine)
			elif text is not None:
				say("%s is no longer this run's, so it was left as it is: %s" % (os.path.basename(self.mine), text))
			if self.gpu is not None:
				with contextlib.suppress(OSError):
					os.remove(gpu_pids_path(self.gpu))
				self.sync()
		self.line = None

def file_lock():
	"""Whether this machine's lock is the file lock (gpu.lock), not the flock."""
	return WINDOWS or os.environ.get("RIG_LOCK") == "file"

def make_lock(gpu=None):
	"""The machine's lock; gpu: the file lock for that GPU alone."""
	return FileLock(gpu) if file_lock() else Flock()

WAITING = " (waiting for the rig to be quiet)"

def background_for(args):
	"""The machine's background list (background.json), or none with --strict."""
	return Background() if getattr(args, "strict", False) else Background.read()

def allowed_kinds(args):
	"""The kinds --allow (RIG_ALLOW) leaves out: neither waited for nor counted."""
	return set(getattr(args, "allow", None) or ())

def parse_allow(text):
	kinds = {k.strip().lower() for k in (text or "").split(",") if k.strip()}
	bad = kinds - set(KINDS)
	if bad:
		raise argparse.ArgumentTypeError("not a kind: %s (the kinds: %s)" % (", ".join(sorted(bad)), ", ".join(KINDS)))
	return kinds

def log_rules(log, args, bg):
	"""The log says, before the job starts, what will count against the run."""
	if allowed_kinds(args):
		log("allowed outside the job, not waited for and not counted (--allow): %s" % ", ".join(sorted(allowed_kinds(args))))
	if getattr(args, "strict", False):
		log("--strict: any look with load outside the job above %g cores or %g MB/s contaminates the run; "
			"background.json is not used" % (args.cpu, args.io))
		return
	log("load outside the job above %g cores or %g MB/s counts when it lasts %d looks in a row or more than %d%% "
		"of the run's looks; known background (%s): %s" % (args.cpu, args.io, getattr(args, "load_looks", 2),
		round(100 * getattr(args, "load_share", 0.2)), BACKGROUND, bg.text()))
	for problem in bg.problems:
		log(problem)

def log_containers(log, ctrs, error=None):
	"""The log says, before the job starts, what it follows of the container engines (Containers.rules)."""
	if error:
		log("containers: the engines' events can't be followed (%s): every container counts as outside the job" % error)
	elif ctrs and ctrs.rules():
		log(ctrs.rules())

MEMINFO = os.environ.get("RIG_MEMINFO", "/proc/meminfo")  # another file: tests

def unwritten():
	"""The MB that programs have written and Linux has yet to put on the disk (Dirty and Writeback); 0 where that isn't
	known (macOS, Windows)."""
	data = read_small(MEMINFO) if LINUX else None
	return sum(int(kb) for kb in re.findall(rb"^(?:Dirty|Writeback):\s+(\d+) kB", data or b"", re.M)) * 1024 / 1e6

def write_out(args, limit=None):
	"""Linux: what programs wrote earlier (the last run's job, often) is still in memory when they have ended, and goes
	to the disk up to 30 s later, for no program: on an Ubuntu VM on 28 December 2026 a run that started after one
	that wrote 4 GB had 800 MB/s beside it for 4 s and ended RIG_CLEAN. So before the job starts, more than --io
	allows in one look is put on the disk (sync), and waited for: at most 5 minutes, or 10 s with --no-wait, which
	then exits 75. Whether it had to wait."""
	limit = args.io * PERIOD if limit is None else limit
	mb = unwritten()
	if mb <= limit:
		return False
	say("%s %.0f MB written earlier has yet to reach the disk: waiting for it" % (time.strftime("%H:%M:%S"), mb))
	t0, most = time.monotonic(), 10 if args.no_wait else 300
	try:
		sync = subprocess.Popen(["sync"], stdin=subprocess.DEVNULL)
	except OSError:  # no sync program: Linux writes it by itself within 30 s or so
		sync = None
	while unwritten() > limit and (sync is None or sync.poll() is None):
		if time.monotonic() - t0 > most:
			if args.no_wait:
				say("rig in use outside rig.py: the disk is still taking what was written earlier (%.0f MB to go)" % unwritten())
				sys.exit(75)
			say("the disk is still taking what was written earlier after %d s (%.0f MB to go): not waited for any longer" % (
				most, unwritten()))
			return False
		time.sleep(0.2)
	return True

def wait_quiet(w, args):
	"""Wait until nothing outside w's job uses a device or loads the CPU or disk; exit 75 instead with --no-wait.
	The rig is ours by then, but something started without rig.py may still be at work."""
	said = None  # time.monotonic()'s zero is any time: macOS's own Python 3.9 starts it near 0 in each process
	unseen = written = 0
	w.sample()
	while True:
		time.sleep(PERIOD)
		users, load = w.sample()
		if not users and not foreign_load(load, args):
			if w.unseen and unseen < 3:  # not quiet: not known. Some more looks; if it lasts, the run ends RIG_UNSURE
				unseen += 1
				say("%s nvidia-smi fails (%s): who uses the GPU isn't known, looking again" % (time.strftime("%H:%M:%S"), w.unseen))
				continue
			if not w.pending:
				if written < 3 and write_out(args):  # three times: somebody may go on writing
					written += 1
					continue  # look again: that took a while
				return
			continue  # a python.exe that may be a rig.py yet to mark itself: judged within MARK_WAIT s, --no-wait too
		if args.no_wait:
			say("rig in use outside rig.py:")
			for p in users:
				say("  " + describe(p))
			say("  load: " + load_text(load))
			sys.exit(75)
		if said is None or time.monotonic() - said > 30:
			said = time.monotonic()
			say("%s in use outside rig.py, waiting:" % time.strftime("%H:%M:%S"))
			for p in users:
				say("  " + describe(p))
			if foreign_load(load, args):
				say("  load: " + load_text(load))

def watch(w, alive, log, args, on_signal, lock, stopper=None, ended=lambda: False):
	"""Log what is outside the job every PERIOD s until alive() is False; returns the sighting counts. ended(), asked
	every 0.2 s, says at once that the job has ended, so that the last look is at the job's time, not at what came after.
	With a stopper (an experiment machine), it ends as soon as the stopper says why, its STOP file
	looked for every 0.2 s. Load outside the job counts as LoadTrack says."""
	counts = dict.fromkeys(KINDS + ("desktop", "load", "lock") + (("wrong-gpu",) if w.gpu is not None else ()), 0)
	track = LoadTrack(args, w.background)
	# A run holding one GPU: the looks at which another GPU's run's job ran beside it, who, and its load at most
	shared, looks, beside = {"looks": 0, "who": {}, "peak": [0.0, 0.0]}, 0, {}
	blind, why, others = [], [], {}  # per look, whether nvidia-smi failed; how; and other runs' programs still at work
	last = {}  # what was logged when, so a process that stays is logged every 30 s, not every 2 s
	def note(key, text):
		now = time.monotonic()
		if now - last.get(key, -1e9) >= 30:
			last[key] = now
			log(text)
	clocks = Clocks(log)
	def containers():  # what the last look found about containers (CONTAINER lines)
		for line in w.containers.take_notes() if w.containers else ():
			log(line)
	w.sample()
	containers()
	before = dict(w.desktops)
	log("desktop on the GPU: %s" % desktop_text(before))
	cpu = cpu_clock()
	if cpu:
		log(cpu_text(cpu))
	def look():
		nonlocal before, looks, beside
		users, load = w.sample()
		looks += 1
		containers()
		clocks.sample()
		if w.gpu is not None:
			lock.tick(w.own_keys)
			for p in w.off:
				counts["wrong-gpu"] += 1
				note(("off", p.pid, p.start), "WRONG GPU the job runs CUDA on GPU %s, which this run doesn't hold (it holds GPU %d): %s" % (
					",".join(str(i) for i in sorted(p.gpus)), w.gpu, describe(p)))
			for side in sorted(set(beside) ^ set(w.shared)):
				h = w.shared.get(side) or beside[side]
				log("SHARED %s: the job of the run holding GPU %d (%s %s, job %s)" % (
					"from now" if side in w.shared else "no more", side, h["owner"], h["tag"], h["job"]))
			beside = dict(w.shared)
			if beside:
				shared["looks"] += 1
				for side, h in beside.items():
					shared["who"][side] = "%s %s on GPU %d" % (h["owner"], h["tag"], side)
				part = getattr(load, "partner", None) if load is not None else None
				if part:
					shared["peak"] = [max(shared["peak"][0], part[0]), max(shared["peak"][1], part[1])]
		for key in set(before) ^ set(w.desktops):
			if not WINDOWS:  # Windows starts and ends programs that draw (WebView, search) by itself
				counts["desktop"] += 1
			p = w.desktops.get(key) or before[key]
			log("DESKTOP %s: %s" % ("started" if key in w.desktops else "ended", describe(p)))
		before = dict(w.desktops)
		for p in users:
			for k in w.foreign(p):
				counts[k] += 1
			note(("dev", p.pid, p.start), "FOREIGN %s" % describe(p))
		for p in w.allowed:
			if ("allowed", p.pid, p.start) not in last:  # once each: it is no contamination
				last[("allowed", p.pid, p.start)] = time.monotonic()
				log("ALLOWED (--allow) %s" % describe(p))
		if track.add(load):
			note(("load",), "LOAD %s" % load_text(load))
		if not lock.ours():
			counts["lock"] += 1
			note(("lock",), "LOCK changed by someone else during the run: %s" % lock.text())
		blind.append(bool(w.unseen))
		if w.unseen:
			why[:] = [w.unseen]
			note(("unseen",), "GPU NOT SEEN: nvidia-smi fails (%s), so who used the GPU at this look isn't known" % w.unseen)
		for key, (p, c) in w.others.items():
			others[key] = (p, max(c, others.get(key, (p, 0.0))[1]))
			note(("other", p.pid, p.start), "LEFTOVER of another run (job %s), %.1f cores: %s" % (p.job, c, describe(p)))
		return users
	while alive():
		users = look()
		if on_signal[0]:
			break
		if stopper is None:  # a signal (a console closing: seconds to go) ends the wait at once
			t = time.monotonic() + PERIOD
			while time.monotonic() < t and not on_signal[0] and not ended():
				time.sleep(0.2)
			continue
		if stopper.check(users):
			break
		t = time.monotonic() + PERIOD
		while time.monotonic() < t and not on_signal[0] and not stopper.stop_file() and not ended():
			time.sleep(0.2)
		if stopper.why:
			break
	# The job has ended: a last look, at what ran beside it since the look before, so that a job shorter than a look
	# isn't clean for want of one. It waits until LAST_LOOK s after the look before when that is all there was
	if not on_signal[0] and not (stopper and stopper.why):
		gap = time.perf_counter() - w.prev_t if w.prev_t is not None else LAST_LOOK
		if gap >= LAST_LOOK or not track.states:
			time.sleep(max(0.0, LAST_LOOK - gap))
			look()
	# A python.exe held back at the last look (Watch.holds) ran during the run: it is judged before the
	# verdict, within MARK_WAIT s, so that the run's end exempts nothing. What starts after the end doesn't count
	held = set(w.pending)
	while held and not on_signal[0] and not (stopper and stopper.why):
		time.sleep(min(PERIOD, 0.5))
		users, _ = w.sample()
		for p in users:
			if (p.pid, p.start) in held:
				for k in w.foreign(p):
					counts[k] += 1
				note(("dev", p.pid, p.start), "FOREIGN %s" % describe(p))
		held &= set(w.pending)
	counts["desktops"] = desktop_text(w.desktops, short=True)
	if w.gpu is not None:
		counts["shared"] = (shared["looks"], looks, w.gpu, [shared["who"][k] for k in sorted(shared["who"])], shared["peak"])
	counts["clocks"] = clocks.summary()
	end = cpu_clock()
	if cpu and end and cpu_capped(end) != cpu_capped(cpu):
		log(cpu_text(end) + " (at the run's end)")
	counts["cpu"] = cpu_note(cpu, end)
	counts["load"], counts["background"], counts["loadnotes"] = track.verdict()
	counts["unseen"] = unseen_note(blind, why, track)
	counts["others"] = others
	return counts

def unseen_note(blind, why, track):
	"""(whether nvidia-smi failed for so long that who used the GPU isn't known, a note for the last line), or None. As
	load: 2 looks in a row, or over a fifth of them; one that comes back shows a program that was there meanwhile."""
	n = sum(blind)
	if not n:
		return None
	lasts = track.strict or streak(blind) >= track.need or n > track.share * len(blind)
	return lasts, "nvidia-smi failed at %d of %d looks (%s)%s" % (n, len(blind), why[0],
		": who used the GPU isn't known" if lasts else "")

def programs(found, n=3):
	"""The names of some programs, the most frequent first: 'bash (8), python3 and 2 more'."""
	names = collections.Counter(os.path.basename((cmdline(p).split() or ["?"])[0]) for p in found).most_common()
	return ", ".join(name + (" (%d)" % k if k > 1 else "") for name, k in names[:n]) + (
		" and %d more" % sum(k for _, k in names[n:]) if len(names) > n else "")

def finish(counts, log, aborted=None, stopped=None):
	"""The run's last line: RIG_CLEAN, RIG_CLEAN_BACKGROUND (clean but for a machine's listed background
	load, within what background.json allows), RIG_SHARED (a run holding one GPU, clean but for another GPU's
	run's job beside it: not RIG_CLEAN, as its timings aren't a benchmark's) or RIG_CONTAMINATED; or, for a run stopped before its job
	ended, RIG_ABORTED with what was seen until then, never RIG_CLEAN; or RIG_STOPPED for one stopped at an
	experiment machine (stopped says how); or RIG_UNSURE where nothing was seen but nvidia-smi failed for long enough
	that a program on the GPU could have been missed. Load notes (LoadTrack) give how long and how much. Programs the
	job left running, and those of another run, are named; they change no verdict by themselves."""
	desktops = counts.pop("desktops", "none")
	lines, gpu = counts.pop("clocks", ([], ""))
	too_much = counts.pop("background", False)
	load_notes = counts.pop("loadnotes", [])
	shared = counts.pop("shared", None)  # a run holding one GPU: (looks shared, looks, its GPU, who, their peak load)
	cpu = counts.pop("cpu", None)  # cpu_note: a CPU that couldn't reach its top clock
	unsure, unseen = counts.pop("unseen", None) or (False, None)
	left, others = counts.pop("left", None), counts.pop("others", None)
	for line in lines:
		log(line)
	n = sum(counts.values())
	background = any(t.startswith("background") for t in load_notes)
	notes = load_notes + ([cpu] if cpu else []) + ([] if desktops == "none" else ["desktop on the GPU: " + desktops]) + ([gpu] if gpu else [])
	if shared and shared[0]:
		notes.insert(0, "shared the machine with %s in %d of %d looks (their load: up to %.1f cores, %.0f MB/s); "
			"this run held GPU %d only, so its results stand but its timings are not a benchmark's" % (
			" and ".join(shared[3]), shared[0], shared[1], shared[4][0], shared[4][1], shared[2]))
	elif shared:
		notes.insert(0, "held GPU %d only; no job on another GPU ran beside it" % shared[2])
	if others:
		notes.append("still at work from another run: %s, up to %.1f cores" % (
			programs([p for p, _ in others.values()]), sum(c for _, c in others.values())))
	if left:
		notes.append("the job left running: %s" % programs(left))
	if unseen:
		notes.insert(0, unseen)
	if n:
		notes.insert(0, "%d sightings: %s" % (n, ", ".join("%s %d" % kv for kv in counts.items())))
	clean = "not known to be clean" if unsure else "clean but for background" if background else "clean"
	if stopped:
		log("RIG_STOPPED at the machine by %s (until then: %s)" % (stopped, "; ".join(notes if n or too_much else [clean] + notes)))
	elif aborted:
		log("RIG_ABORTED by %s (until then: %s)" % (aborted, "; ".join(notes if n or too_much else [clean] + notes)))
	elif n or too_much:
		log("RIG_CONTAMINATED (%s)" % "; ".join(notes))
	elif unsure:
		log("RIG_UNSURE (%s)" % "; ".join(notes))
	elif shared and shared[0]:
		log("RIG_SHARED (%s)" % "; ".join(notes))
	elif background:
		log("RIG_CLEAN_BACKGROUND (%s)" % "; ".join(notes))
	else:
		log("RIG_CLEAN" + (" (%s)" % "; ".join(notes) if notes else ""))

def logger(path):
	def log(text):
		line = "%s %s" % (time.strftime("%H:%M:%S"), text)
		with open(path, "a", encoding="utf-8") as f:
			f.write(line + "\n")
		say(line)
	return log

def make_log_dir(args, who):
	"""--log-dir's folder, made (parents too) before anything is written to it or the rig is taken, so that a
	folder that doesn't exist yet is no failure, and one that can't be made ends the run at once, in one line."""
	if not args.log_dir:
		return
	try:
		os.makedirs(args.log_dir, exist_ok=True)
		if not os.access(args.log_dir, os.W_OK | os.X_OK):  # there, but not for writing: else it fails after the wait
			raise PermissionError(errno.EACCES, "not writable")
	except OSError as e:
		sys.exit("rig.py %s: can't use --log-dir %s: %s" % (who, args.log_dir, e.strerror or e))

def log_path(args, tag):
	return os.path.join(args.log_dir or os.getcwd(), re.sub(r"[^\w.+-]", "_", tag) + ".rig.log")

def catch_signals(got=None):
	"""got[0] becomes the name of the first stopping signal (Ctrl-C, Ctrl-Break, SIGTERM, SIGHUP). One
	ignored when rig.py started stays ignored, by rig.py and by its job: under nohup a hangup (the
	terminal or the ssh closing) stops neither, and a script's background job (cmd &) keeps out of the
	script's Ctrl-C, as any program would."""
	got = [None] if got is None else got
	def on(sig, frame):
		got[0] = got[0] or signal.Signals(sig).name
	for name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
		sig = getattr(signal, name, None)
		if sig is not None and signal.getsignal(sig) is not signal.SIG_IGN:
			signal.signal(sig, on)
	return got

# Windows: rig.py's console window closing (its X, or Task Manager's End task on it), a logoff or a shutdown.
# Windows ends every process in that console about 5 s after the event, and Python has no signal for it
# (only Ctrl-C and Ctrl-Break), so rig.py used to end there and then: no last log line, and gpu.lock left
# behind. That file counts as free once both its pids have ended, but it stays until the next rig.py clears
# it, and anything that only looks for the file takes the rig for busy (2026-11-09, a panel's window closed).
CLOSE_EVENTS = {2: "the console window closing", 5: "a logoff", 6: "a shutdown"}  # CTRL_CLOSE, _LOGOFF, _SHUTDOWN_EVENT
CLOSE_WAIT = 4.0  # s rig.py holds Windows off for, inside its 5 s, to end the job and release the rig
CONSOLE_HANDLERS = []  # the ctypes callbacks, kept alive while rig.py runs

def console_event(event, got, closing, done, abandon, wait=CLOSE_WAIT):
	"""A console control event. Ctrl-C and Ctrl-Break: False (Python's own handlers take them, as
	catch_signals). A close, logoff or shutdown: got[0] says which, closing is set (the run ends its job
	at once, not after 30 s, and releases the rig), and this waits up to wait s for done; if the run hasn't
	finished by then (it was still waiting for the rig to be quiet, say), abandon() ends the job and
	releases the rig from here. True: handled, and Windows ends rig.py when this returns."""
	why = CLOSE_EVENTS.get(event)
	if why is None:
		return False
	got[0] = got[0] or why
	closing.set()
	if not done.wait(wait):
		with contextlib.suppress(Exception):
			abandon()
	return True

def catch_console_close(got, abandon):
	"""(closing, done), two threading.Events: on Windows, a close, logoff or shutdown of rig.py's console
	goes to console_event. The caller sets done once the rig is released."""
	import threading
	closing, done = threading.Event(), threading.Event()
	if WINDOWS:
		import ctypes
		from ctypes import wintypes
		routine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)
		k32 = ctypes.WinDLL("kernel32", use_last_error=True)
		k32.SetConsoleCtrlHandler.argtypes = (routine, wintypes.BOOL)
		k32.SetConsoleCtrlHandler.restype = wintypes.BOOL
		handler = routine(lambda event: bool(console_event(event, got, closing, done, abandon)))
		if k32.SetConsoleCtrlHandler(handler, True):
			CONSOLE_HANDLERS.append(handler)
	return closing, done

def abandon_run(lock):
	"""The console is closing and the run didn't finish in time: end the job (its job object) and release
	the rig, from the console handler's thread."""
	for job in list(JOBS.values()):
		with contextlib.suppress(Exception):
			job.terminate()
	lock.release()

def outlive(error, running, log, got, what, stop=None):
	"""rig.py failed while the job runs (an error in its watch, a log it can't write). Releasing the rig
	now would let the next run start beside the job, so the job goes on, unwatched, and the rig stays
	held until it ends. A stopping signal still stops it (stop) or ends a hold, as usual."""
	def note(text):
		try:
			log(text)
		except Exception:
			say(text)
	error = "%s: %s" % (type(error).__name__, error)
	note("rig.py failed (%s): %s runs on unwatched, and the rig stays held until it ends" % (error, what))
	sig = None
	while running():
		if got[0]:
			sig = got[0]
			if stop:
				stop(sig)
			break
		time.sleep(PERIOD)
	return note, "RIG_ABORTED by an error in rig.py (%s)%s" % (error, ", then by %s" % sig if sig else
		": %s ran on, unwatched, to its end" % what)

def start_job(cmd, env, log):
	"""Start cmd: on Linux in a session of its own, on Windows in a job object of its own (suspended
	until it is in it, so nothing it starts escapes)."""
	if not WINDOWS:
		return subprocess.Popen(cmd, env=env, start_new_session=True)
	proc = subprocess.Popen(cmd, env=env, creationflags=0x4)  # CREATE_SUSPENDED
	try:
		job = rig_windows.Job()
		if job.add(proc.pid):
			JOBS[env["RIG_JOB"]] = job
		else:
			job.close()
			raise OSError("AssignProcessToJobObject failed")
	except OSError as e:
		log("the job's processes are found by their parent pids (no Windows job object: %s)" % e)
	finally:
		rig_windows.resume(proc.pid)
	return proc

def shared_server(p):
	"""Whether other sessions may be using p, though a job started it: tmux's or screen's server, or an ssh connection others
	share (ControlPersist; 'ssh: <its socket> [mux]'). Or Podman's conmon, which keeps a container, the engine's to stop."""
	words = cmdline(p).split() or [""]
	return (os.path.basename(words[0]).rstrip(":").lower() in ("tmux", "screen") or words[0] == "ssh:" and "[mux]" in words
		or LINUX and (read_small("/proc/%d/comm" % p.pid) or b"").decode(errors="replace").strip() in CONTAINER_HELPERS)

def rest_of_job(job, root=None, known=()):
	"""(the job's processes still there, wherever they are; its shared servers): those with its RIG_JOB, which each inherits
	(Windows: its job object, which ends as a whole), those that descend from the pid root, and those in known, the (pid,
	start)s of earlier calls. macOS shows nobody the environment of Apple's own programs (sh, sleep), so those are found by
	descent only, while what started them is there. What descends from a shared server isn't the job's to end: tmux gives
	its own RIG_JOB to every window opened in it later, by anyone."""
	procs = scan()
	mine = [p for p in procs.values() if p.pid != os.getpid() and (job and p.job == job or (p.pid, p.start) in known
		or root and Watch.below(p, procs, {root}))]
	shared = [] if WINDOWS else [p for p in mine if shared_server(p)]
	roots = {p.pid for p in shared}
	return [p for p in mine if not Watch.below(p, procs, roots)], shared

def stop_job(proc, sig, job, grace=30.0):
	"""The run was stopped: stop the job too, or it would go on without the rig. All of it: a program it started in a
	session of its own (setsid, a daemon) gets no signal sent to the job's process group, and no Ctrl-C. What hasn't
	ended grace s later is killed. Returns (those outside the group, for the log; the shared servers left running). A job
	that ends by itself keeps them all."""
	end, told, known, shared = time.monotonic() + grace, {}, set(), {}
	def look():
		rest, servers = rest_of_job(job, proc.pid, known)
		known.update((p.pid, p.start) for p in rest)
		shared.update(((p.pid, p.start), p) for p in servers)
		return [p for p in rest if p.pid != proc.pid]
	rest = look()  # before the first signal: whoever's parent ends first is nobody's child by the next look
	if not WINDOWS:  # on Windows the console's Ctrl-C has reached the job already
		with contextlib.suppress(OSError):
			os.killpg(proc.pid, getattr(signal, sig))
	while True:
		for p in rest:
			if (p.pid, p.start) in told or WINDOWS:
				continue
			with contextlib.suppress(OSError):  # it has ended since
				if os.getpgid(p.pid) != proc.pid:
					os.kill(p.pid, getattr(signal, sig))
					told[p.pid, p.start] = p
		rest = look()
		if proc.poll() is not None and not rest:
			return list(told.values()), list(shared.values())
		if time.monotonic() >= end:
			break
		time.sleep(0.2)
	if WINDOWS:
		told = {(p.pid, p.start): p for p in rest}
		for j in JOBS.values():
			j.terminate()
		with contextlib.suppress(OSError):
			proc.kill()
	else:
		with contextlib.suppress(OSError):
			os.killpg(proc.pid, signal.SIGKILL)
		for p in rest:
			with contextlib.suppress(OSError):
				os.kill(p.pid, signal.SIGKILL)
	proc.wait()
	return list(told.values()), list(shared.values())

def end_job(proc, job):
	"""Stopped at an experiment machine, or by the console closing: end every process of the job now, not after a grace
	period (on Linux and macOS, 3 s)."""
	if not WINDOWS:
		return stop_job(proc, "SIGTERM", job, 3.0)
	for j in JOBS.values():
		j.terminate()
	with contextlib.suppress(OSError):
		proc.kill()
	return [], []

# Versions and installing (rig.py version, install; the first line of status and of every rig.log)

def file_bytes(path):
	"""A file's bytes with line endings made \n (a Windows checkout's are \r\n), or None if it is missing."""
	try:
		with open(path, "rb") as f:
			return f.read().replace(b"\r\n", b"\n")
	except FileNotFoundError:
		return None

def version(folder):
	"""The lock's version in folder: the first 10 hex digits of a sha256 of FILES there, line endings ignored."""
	h = hashlib.sha256()
	for name in FILES:
		data = file_bytes(os.path.join(folder, name))
		h.update(name.encode() + (b"\0-\0" if data is None else b"\0+%d\0" % len(data) + data))
	return h.hexdigest()[:10]

def same_folder(a, b):
	return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))

def read_stamp(root=None):
	"""What RIG_INSTALLED says ({key: value}), {} if there is none."""
	try:
		with open(os.path.join(root or ROOT, STAMP), encoding="utf-8", errors="replace") as f:
			return dict(line.rstrip("\n").split(": ", 1) for line in f if ": " in line)
	except OSError:
		return {}

def installed_text():
	"""'<version> in <ROOT>, installed <when> from <repo> <commit> by <who>', or what is known instead."""
	v, stamp = version(ROOT), read_stamp()
	text = "%s in %s" % (v, ROOT)
	if not stamp:
		return text + " (not installed with rig.py install)"
	how = "%s from %s %s by %s" % (stamp.get("installed", "?"), stamp.get("repo", "campy"), stamp.get("commit", "?"),
		stamp.get("by", "?"))
	if stamp.get("version") != v:
		return text + " (changed since rig.py install put %s there on %s)" % (stamp.get("version", "?"), how)
	return text + ", installed " + how

def version_text():
	"""This copy's version; and, run from somewhere else than ROOT, the installed one's too."""
	if same_folder(HERE, ROOT):
		return installed_text()
	mine, theirs = version(HERE), version(ROOT)
	return "%s in %s, %s the installed one: %s" % (mine, HERE, "the same as" if mine == theirs else "NOT", installed_text())

def git(folder, *args):
	"""git's output in folder (stripped), or None if git isn't there or fails."""
	try:
		r = subprocess.run(["git", "-C", folder] + list(args), capture_output=True, text=True, timeout=30,
			creationflags=NO_WINDOW)
	except (OSError, subprocess.SubprocessError):
		return None
	return r.stdout.strip() if r.returncode == 0 else None

def source_repo(folder):
	"""The repository folder is a checkout of: the last part of its origin's URL (rig-lock), or REPO without one."""
	url = git(folder, "remote", "get-url", "origin")
	name = re.sub(r"\.git$", "", re.split(r"[/:\\]", url.rstrip("/\\"))[-1]) if url else ""
	return name or REPO

def source_folder(path):
	"""The folder holding rig.py: path itself (a checkout of this repository), or path/bench (a campy checkout
	from before the lock moved out of it)."""
	for folder in (os.path.join(path, "bench"), path):
		if os.path.isfile(os.path.join(folder, "rig.py")):
			return os.path.abspath(folder)
	sys.exit("rig.py install: no rig.py in %s or its bench folder" % path)

RIG_PROC = re.compile(r"""rig\.py["']?\s+(run|hold|install)\b|rig_hold\.ps1""", re.I)

def mark_texts():
	"""{(pid, start): its first line} of every marker (rig_marks): what each marked rig.py was started to do,
	e.g. 'rig.py run (pid 4242) since 2026-11-20 19:31:59'."""
	out = {}
	for pid, start in rig_marks():
		try:
			with open(os.path.join(marks_folder(), "%d-%d" % (pid, start)), encoding="utf-8-sig", errors="replace") as f:
				out[(pid, start)] = f.readline().strip()
		except OSError:
			pass
	return out

def rig_processes(procs=None):
	"""[(pid, command line)] of every other rig.py run, hold or install, and rig_hold.ps1, running or
	waiting; this rig.py and the processes it runs under (an update script's rig.py run) left out. On Windows
	a rig.py whose command line can't be read (started over ssh, elevated, or by another user) is known by its
	marker instead (mark_self)."""
	procs = scan() if procs is None else procs
	marks = mark_texts() if WINDOWS else {}
	mine, pid = set(), os.getpid()
	while pid in procs and pid not in mine:
		mine.add(pid)
		pid = procs[pid].ppid
	found = []
	for p in procs.values():
		if p.pid in mine or p.pid == os.getpid():
			continue
		if WINDOWS and not re.match(r"(python|pythonw|py|powershell|pwsh)\d*(\.\d+)*(\.exe)?$", p.cmd, re.I):
			continue
		# macOS: a Python (rig.py runs under one), not a shell or an ssh whose command text names rig.py
		if MACOS and not re.match(r"python\d*(\.\d+)*$", rig_macos.program_name(getattr(p, "exe", None) or ""), re.I):
			continue
		text = cmdline(p)
		if text and RIG_PROC.search(text):
			found.append((p.pid, text))
			continue
		mark = marks.get((p.pid, p.start))  # the same pid and start time: not a marker of an earlier process
		if mark and RIG_PROC.search(mark):
			found.append((p.pid, "%s (command line unreadable; its marker: %s)" % (p.cmd, mark)))
	return found

def compare(src):
	"""[(file, 'same' | 'differs' | 'new' | 'not in the source')] between src and ROOT."""
	rows = []
	for name in FILES:
		a, b = file_bytes(os.path.join(src, name)), file_bytes(os.path.join(ROOT, name))
		rows.append((name, "not in the source" if a is None else "new" if b is None else "same" if a == b else "differs"))
	return rows

def cmd_version(args):
	print("rig.py " + version_text())

def cmd_install(args):
	src = source_folder(args.source) if args.source else HERE
	if same_folder(src, ROOT):
		sys.exit("rig.py install: %s is the installed copy itself; run a checkout's rig.py install, "
			"or give --from <checkout>" % src)
	new, old = version(src), version(ROOT)
	commit, repo = git(src, "rev-parse", "--short=9", "HEAD"), source_repo(src)
	if not commit and args.commit:
		commit = "%s (said)" % args.commit
	print("installed: rig.py " + installed_text())
	print("source:    rig.py %s in %s (%s %s)" % (new, src, repo, commit or "?, not a git checkout"))
	rows = compare(src)
	for name, how in rows:
		print("    %-16s %s" % (name, how))
	missing = [name for name, how in rows if how == "not in the source"]
	if missing:
		sys.exit("rig.py install: %s has no %s; give a %s checkout" % (src, ", ".join(missing), REPO))
	if new == old:
		print("the installed copy is this one: nothing to install")
		return
	if args.check:
		print("the installed copy differs: run rig.py install from this checkout (when the rig is free)")
		sys.exit(3)
	if commit and not args.commit:
		dirty = git(src, "status", "--porcelain", "--", *FILES)
		if dirty and not args.allow_dirty:
			sys.exit("rig.py install: the checkout has uncommitted changes to the lock's files (--allow-dirty to "
				"install them anyway):\n" + dirty)
		was = read_stamp().get("commit", "?").split("+")[0]
		if re.match(r"^[0-9a-f]{7,40}$", was) and not commit.startswith(was) and not was.startswith(commit) \
				and git(src, "merge-base", "--is-ancestor", commit, was) is not None and not args.allow_older:
			sys.exit("rig.py install: %s %s is older than the installed %s (--allow-older to install it anyway)" % (repo, commit, was))
		if dirty:
			commit += "+changes"
	owner = args.owner or os.environ.get("RIG_OWNER") or "unnamed"
	lock = make_lock()
	inside = in_current_job(lock)
	if not inside:
		lock.acquire(owner, "rig-install", True)  # busy: exit 75
	try:
		if not inside:
			lock.record(note=" (installing rig.py %s)" % new)
		others = rig_processes()
		if others:
			say("rig.py install: not now, other rig.py processes run or wait (a run that has started keeps its "
				"own copy, but one waiting would start on a mix):")
			for pid, text in others:
				say("    %d %s" % (pid, text[:150]))
			sys.exit(75)
		backup = None
		if any(os.path.exists(os.path.join(ROOT, name)) for name in FILES):
			backup = os.path.join(ROOT, "rig-backup", "%s-%s" % (old, time.strftime("%Y%m%d-%H%M%S")))
			os.makedirs(backup)
			for name in FILES:
				if os.path.exists(os.path.join(ROOT, name)):
					shutil.copy2(os.path.join(ROOT, name), os.path.join(backup, name))
			stamp = os.path.join(ROOT, STAMP)
			if os.path.exists(stamp):
				shutil.copy2(stamp, os.path.join(backup, STAMP))
		for name in FILES:
			with open(os.path.join(src, name), "rb") as f:
				data = f.read()
			dest = os.path.join(ROOT, name)
			tmp = dest + ".new"
			with open(tmp, "wb") as f:
				f.write(data)
			with open(tmp, "rb") as f:
				if hashlib.sha256(f.read()).digest() != hashlib.sha256(data).digest():
					sys.exit("rig.py install: %s didn't read back as written; nothing more replaced" % tmp)
			retry(os.replace, tmp, dest)
		if version(ROOT) != new:
			sys.exit("rig.py install: the installed copy is %s, not %s; the old files are in %s" % (version(ROOT), new, backup))
		when = time.strftime("%Y-%m-%d %H:%M:%S")
		with open(os.path.join(ROOT, STAMP), "w", encoding="utf-8") as f:
			f.write("version: %s\nrepo: %s\ncommit: %s\nfrom: %s\ninstalled: %s\nby: %s\nprevious: %s\nbackup: %s\n" % (
				new, repo, commit or "?", src, when, owner, old, backup or "none"))
		with open(os.path.join(ROOT, "rig-install.log"), "a", encoding="utf-8") as f:
			f.write("%s %s installed rig.py %s (%s %s, from %s) over %s; backup %s\n" % (
				when, owner, new, repo, commit or "?", src, old, backup or "none"))
		say("installed rig.py %s over %s%s" % (new, old, "; the old files are in " + backup if backup else ""))
	finally:
		if not inside:
			lock.release()

# Experiment machines (docs/design/rig-fleet.md, section 5). A machine people record experiments on has
# ROOT/experiment.json. There run starts a test only when nobody uses the machine (every Windows session
# idle 15+ minutes), nothing uses a camera, the GPU, the encoder or the trigger, the hour is allowed and
# tests aren't paused (ROOT/PAUSE); it never waits in line. On Windows the banner (rig_banner.ps1) must
# be running in the session and show the test before it starts. The test stops within 2 s when ROOT/STOP
# appears (the banner's Stop button, its desktop shortcut, input at the machine, unlocking, a Remote
# Desktop connect, a logon), when anything outside the job starts using a device (campy, SpinView, a
# camera opened), or when quser shows a session in use; PAUSE then keeps new tests away.

EXPERIMENT_DEFAULTS = {
	"hours": "22:00-06:00",       # when tests may start: "HH:MM-HH:MM[,...]", "any" for always
	"idle_minutes": 15,           # every session idle at least this long
	"pause_until": "09:00",       # a stop pauses tests until this time (the next morning)
	"banner": WINDOWS,            # need the banner showing the test (Windows)
	"banner_task": "campy test banner",  # the Task Scheduler task that starts it in the session
	"session_every": 10,          # s between looks at the sessions (quser) during a test
}

def experiment_config():
	"""The experiment machine's settings, or None on any other machine. A file that can't be read
	still makes this an experiment machine (with the defaults): a typo mustn't turn the safeguards off."""
	path = os.path.join(ROOT, "experiment.json")
	try:
		with open(path, encoding="utf-8") as f:
			cfg = json.load(f)
		if not isinstance(cfg, dict):
			raise ValueError("not a JSON object")
	except FileNotFoundError:
		return None
	except (OSError, ValueError) as e:
		say("%s can't be read (%s): using the experiment-machine defaults" % (path, e))
		cfg = {}
	return dict(EXPERIMENT_DEFAULTS, **cfg)

def minutes(hhmm):
	h, m = hhmm.strip().split(":")
	return int(h) * 60 + int(m)

def in_hours(spec, now):
	"""Whether now (a datetime) is inside spec: 'HH:MM-HH:MM', several comma-separated; a range may
	wrap past midnight ('22:00-06:00'). 'any' (or empty) is always."""
	if not spec or str(spec).strip().lower() in ("any", "always"):
		return True
	t = now.hour * 60 + now.minute
	for part in str(spec).split(","):
		a, b = (minutes(x) for x in part.split("-"))
		if (a <= t < b) if a <= b else (t >= a or t < b):
			return True
	return False

def fields(text):
	"""'key=value; key=value' as a dict (what STOP, PAUSE and BANNER hold)."""
	return {k.strip(): v.strip() for k, v in (p.split("=", 1) for p in (text or "").split(";") if "=" in p)}

def marker(name):
	"""ROOT/<name>'s text; None if there is none. Read so that the writer can still replace it."""
	try:
		with open(os.path.join(ROOT, name), encoding="utf-8", errors="replace") as f:
			return f.read().strip()
	except FileNotFoundError:
		return None
	except OSError:
		return ""  # being replaced this moment

def write_marker(name, **kv):
	"""Write ROOT/<name> as one 'key=value; ...' line, whole or not at all."""
	path = os.path.join(ROOT, name)
	tmp = "%s.%d.tmp" % (path, os.getpid())
	with open(tmp, "w", encoding="utf-8") as f:
		f.write("; ".join("%s=%s" % (k, str(v).replace(";", ",")) for k, v in kv.items()) + "\n")
	retry(os.replace, tmp, path)

def remove_marker(name):
	with contextlib.suppress(FileNotFoundError):
		retry(os.remove, os.path.join(ROOT, name))

def pause_until(cfg, now):
	"""The next pause_until time after now, as 'YYYY-MM-DD HH:MM' (a stop at 11 PM pauses until 9 AM)."""
	t = now.replace(hour=0, minute=0, second=0, microsecond=0) + datetime.timedelta(minutes=minutes(cfg["pause_until"]))
	if t <= now:
		t += datetime.timedelta(days=1)
	return t.strftime("%Y-%m-%d %H:%M")

def read_pause(now):
	"""PAUSE's text while tests are paused, else None. A pause whose 'until' has passed is removed;
	'until=resume', or an 'until' that can't be read, pauses until someone removes the file."""
	text = marker("PAUSE")
	if text is None:
		return None
	until = fields(text).get("until", "resume")
	try:
		ends = datetime.datetime.strptime(until, "%Y-%m-%d %H:%M")
	except ValueError:
		return text or "PAUSE"
	if now < ends:
		return text
	say("the pause has ended (%s): removed" % text)
	remove_marker("PAUSE")
	return None

def write_pause(cfg, how, now=None):
	"""Pause tests until the next morning, unless a pause is in place already (it may be longer)."""
	now = now or datetime.datetime.now()
	if read_pause(now) is None:
		write_marker("PAUSE", until=pause_until(cfg, now), how=how, at=now.strftime("%Y-%m-%d %H:%M:%S"))

# A daytime override (rig.py allow): ROOT/ALLOW lets tests start outside experiment.json's hours until a set
# time, at most ALLOW_MAX ahead, and ends by itself then: nobody has to put anything back, so a run killed
# mid-run (or a script whose finally never ran) can't leave the hours open. It waives the hours only: PAUSE,
# the idle rule, a device or ephys program in use and the banner still apply, and a stop ends it. ALLOW holds
# one override per owner ("for", a run's owner, or any), a line each: two sessions with the owner's OK for runs
# of their own each have one, and allow and allow --end touch only their own (on 2026-12-10, with one
# override for the whole machine, one session's allow --end ended another's 40 minutes early).
ALLOW_MAX = datetime.timedelta(hours=12)
ALLOW_TIME = "%Y-%m-%d %H:%M:%S"

def parse_until(text, now):
	"""allow --until as a datetime: 'HH:MM' (today), 'YYYY-MM-DD HH:MM', or from now: '90m', '2h', '45s'.
	ValueError unless it is after now and at most ALLOW_MAX ahead."""
	text = (text or "").strip()
	m = re.match(r"^(\d+)\s*([smh])$", text)
	if m:
		unit = {"s": "seconds", "m": "minutes", "h": "hours"}[m.group(2)]
		t = now + datetime.timedelta(**{unit: int(m.group(1))})
	elif re.match(r"^\d{1,2}:\d\d$", text):
		h, mi = (int(x) for x in text.split(":"))
		t = now.replace(hour=h, minute=mi, second=0, microsecond=0)  # ValueError past 23:59
	else:
		try:
			t = datetime.datetime.strptime(text, "%Y-%m-%d %H:%M")
		except ValueError:
			raise ValueError("not a time: %r (HH:MM today, YYYY-MM-DD HH:MM, or 90m, 2h from now)" % text) from None
	if t <= now:
		raise ValueError("%s has passed already" % t.strftime("%Y-%m-%d %H:%M"))
	if t - now > ALLOW_MAX:
		raise ValueError("%s is more than %d h from now: an override is for one stretch of tests, at most %d h" % (
			t.strftime("%Y-%m-%d %H:%M"), ALLOW_MAX.total_seconds() // 3600, ALLOW_MAX.total_seconds() // 3600))
	return t

def allow_ends(f):
	"""An override's end, or None if its 'until' can't be read (such a line opens nothing)."""
	try:
		return datetime.datetime.strptime(f.get("until", ""), ALLOW_TIME)
	except ValueError:
		return None

def allow_for(f):
	return f.get("for") or "any"

def allow_lines():
	"""ALLOW's lines, as they are."""
	return [line.strip() for line in (marker("ALLOW") or "").splitlines() if line.strip()]

def write_allow_lines(lines):
	"""ALLOW as these lines, whole or not at all; no lines, no file. Called inside guarded(ALLOW)."""
	if not lines:
		remove_marker("ALLOW")
		return
	path = os.path.join(ROOT, "ALLOW")
	tmp = "%s.%d.tmp" % (path, os.getpid())
	with open(tmp, "w", encoding="utf-8") as f:
		f.write("".join(line + "\n" for line in lines))
	retry(os.replace, tmp, path)

def allow_line(**kv):
	return "; ".join("%s=%s" % (k, str(v).replace(";", ",").replace("\n", " ")) for k, v in kv.items())

def read_allow(now):
	"""The daytime overrides in force now, as field dicts in ALLOW's order. Lines whose time has passed are removed
	(the file with the last of them); a line that can't be read opens nothing, and stays for whoever wrote it to see."""
	lines = allow_lines()
	if not lines:
		return []
	if any(allow_ends(fields(line)) is not None and allow_ends(fields(line)) <= now for line in lines):
		with guarded(os.path.join(ROOT, "ALLOW")):
			lines, keep = allow_lines(), []
			for line in lines:
				ends = allow_ends(fields(line))
				if ends is not None and ends <= now:
					say("the daytime override has ended (%s): removed" % line)
				else:
					keep.append(line)
			if keep != lines:
				write_allow_lines(keep)
			lines = keep
	return [f for f in map(fields, lines) if allow_ends(f) is not None]

def write_allow(until, reason, who_for, by, now=None):
	"""Add the override for who_for's runs, or renew it: an override for another owner stays as it is.
	The override it replaces (its line), or None."""
	now = now or datetime.datetime.now()
	new = allow_line(**{"until": until.strftime(ALLOW_TIME), "reason": reason, "for": who_for, "by": by,
		"at": now.strftime(ALLOW_TIME)})
	with guarded(os.path.join(ROOT, "ALLOW")):
		lines = allow_lines()
		mine = [line for line in lines if allow_for(fields(line)) == who_for]
		write_allow_lines([line for line in lines if line not in mine] + [new])
	return mine[0] if mine else None

def end_allow(who_for=None):
	"""End the override for who_for's runs (every override: None); the lines ended."""
	with guarded(os.path.join(ROOT, "ALLOW")):
		lines = allow_lines()
		ended = [line for line in lines if who_for is None or allow_for(fields(line)) == who_for]
		write_allow_lines([line for line in lines if line not in ended])
	return ended

def allow_text(f):
	return "daytime override until %s (%s; for %s; by %s at %s)" % (f.get("until"), f.get("reason") or "no reason given",
		allow_for(f), f.get("by") or "?", f.get("at") or "?")

def allow_covers(f, owner):
	return allow_for(f) in ("any", owner)

def allow_for_run(overrides, owner):
	"""The override a run of owner's starts under: the one for that owner, else one for any; None if none."""
	return next((f for f in overrides if allow_for(f) == owner), None) or next(
		(f for f in overrides if allow_for(f) == "any"), None)

QUSER = re.compile(r"^[ >](\S+)\s+(?:(\S+)\s+)?(\d+)\s+(\S+)\s+(\S+)\s+(\S.*?)\s*$")

def idle_minutes(text):
	"""quser's IDLE TIME in minutes: '.' or 'none' (under a minute) 0, '7', '1:05', '2+03:04'; None unknown."""
	text = text.strip()
	if text in (".", "none"):
		return 0
	m = re.match(r"^(?:(\d+)\+)?(?:(\d+):)?(\d+)$", text)
	if not m:
		return None
	d, h, mi = m.groups()
	return int(d or 0) * 1440 + int(h or 0) * 60 + int(mi)

def parse_quser(text):
	"""[{user, session, id, state, idle}] from quser's table (a disconnected session has no SESSIONNAME)."""
	out = []
	for line in (text or "").splitlines()[1:]:
		m = QUSER.match(line)
		if m:
			out.append({"user": m.group(1), "session": m.group(2) or "", "id": int(m.group(3)),
				"state": m.group(4), "idle": idle_minutes(m.group(5))})
	return out

def sessions():
	"""Every Windows session (quser), [] if none is logged on, None if that can't be told. RIG_QUSER names a
	file holding quser's output instead (tests). Elsewhere there are none to see."""
	fake = os.environ.get("RIG_QUSER")
	if fake:
		try:
			with open(fake, encoding="utf-8") as f:
				return parse_quser(f.read())
		except OSError:
			return None
	if not WINDOWS:
		return []
	try:
		r = subprocess.run(["quser"], capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW)
	except (OSError, subprocess.TimeoutExpired):
		return None
	if r.returncode != 0 and "No User exists" in (r.stdout + r.stderr):
		return []
	return parse_quser(r.stdout) if r.returncode == 0 else None

def session_text(s):
	return "session %d (%s%s, %s, idle %s min)" % (s["id"], s["user"], " " + s["session"] if s["session"] else "",
		s["state"], "?" if s["idle"] is None else s["idle"])

def banner_pid():
	"""The banner's process id if it runs (ROOT/BANNER names it), else None."""
	pid = fields(marker("BANNER")).get("pid", "")
	return int(pid) if pid.isdigit() and proc_start(int(pid)) is not None else None

def start_banner(cfg, wait=20.0):
	"""Start the banner in the logged-on session by its Task Scheduler task; whether it runs."""
	if banner_pid():
		return True
	with contextlib.suppress(OSError, subprocess.TimeoutExpired):
		subprocess.run(["schtasks", "/run", "/tn", cfg["banner_task"]], capture_output=True, timeout=20,
			creationflags=NO_WINDOW)
	t0 = time.monotonic()
	while time.monotonic() - t0 < wait:
		if banner_pid():
			return True
		time.sleep(0.5)
	return False

def banner_shows(job, wait=15.0):
	"""Wait until the banner says it shows job; whether it did."""
	t0 = time.monotonic()
	while time.monotonic() - t0 < wait:
		if fields(marker("BANNER")).get("shown") == job and banner_pid():
			return True
		time.sleep(0.25)
	return False

def experiment_blockers(cfg, banner=True, now=None, allow=(), owner=None):
	"""(why a test may not start now, [] if it may; the sessions seen). allow: kinds --allow leaves out.
	owner: the run's, for a daytime override (ALLOW) given for one owner only."""
	now = now or datetime.datetime.now()
	why = []
	if "ephys" not in allow:
		programs = ephys_programs()
		if programs:
			why.append("an ephys acquisition program is running (it may be recording): %s" % ", ".join(
				"%s (pid %d)" % (name, pid) for pid, name in programs))
	if not in_hours(cfg["hours"], now):
		overrides = read_allow(now)
		if not overrides:
			why.append("outside the hours tests may start (%s)" % cfg["hours"])
		elif allow_for_run(overrides, owner) is None:
			why.append("outside the hours tests may start (%s), and the %s for %s, not %s" % (cfg["hours"],
				"override is" if len(overrides) == 1 else "overrides are", " and ".join(map(allow_for, overrides)), owner))
	paused = read_pause(now)
	if paused is not None:
		why.append("tests are paused (%s)" % paused)
	found = sessions()
	if found is None:
		why.append("can't tell whether anyone is using the machine (quser failed)")
	else:
		for s in found:
			if s["idle"] is None or s["idle"] < cfg["idle_minutes"]:
				why.append("someone may be using it: %s, under %d min" % (session_text(s), cfg["idle_minutes"]))
	if banner and cfg["banner"] and found and not why and not start_banner(cfg):
		why.append("the banner isn't running in the session (Task Scheduler task %r)" % cfg["banner_task"])
	return why, found or []

class Stopper:
	"""During a test on an experiment machine: why to stop it now (self.why), or None."""

	def __init__(self, cfg, found, allow=()):
		self.cfg, self.why, self.allow = cfg, None, set(allow)
		self.base = {s["id"]: s for s in found}
		self.next = time.monotonic() + cfg["session_every"]

	def stop_file(self):
		text = marker("STOP")
		if text is None:
			return False
		self.why = fields(text).get("how") or "the STOP file"
		return True

	def check(self, users):
		"""Called every PERIOD with the foreign device users."""
		if self.why or self.stop_file():
			return True
		if users:
			p = users[0]
			name = re.split(r"[\\/]", (p.cmd or "?").split()[0].strip('"'))[-1]
			kinds = p.kinds - {"desktop"} - self.allow
			uses = sorted(kinds - {"ephys"})
			what = (["using the %s" % ",".join(uses)] if uses else []) + (
				["an ephys acquisition program"] if "ephys" in kinds else [])
			self.why = "%s started outside the test, %s (pid %d)" % (name, ", ".join(what), p.pid)
			return True
		if time.monotonic() >= self.next:
			self.next = time.monotonic() + self.cfg["session_every"]
			self.why = session_change(self.base, sessions())
		return self.why is not None

def session_change(base, now):
	"""Why the sessions show someone at the machine since the test started, or None."""
	for s in now or ():
		b = base.get(s["id"])
		if b is None:
			return "a new session: %s" % session_text(s)
		if s["state"] != b["state"]:
			return "%s was %s" % (session_text(s), b["state"])
		if s["idle"] is not None and b["idle"] is not None and s["idle"] < b["idle"] - 1:
			return "keyboard or mouse input: %s (it was idle %s min)" % (session_text(s), b["idle"])
	return None

def in_current_job(lock):
	"""Whether this rig.py runs inside the job that holds the rig (its RIG_JOB is the lock's job)."""
	job = os.environ.get("RIG_JOB")
	if not job:
		return False
	state, text = lock.state()
	return state in ("held", "shared") and ("job=%s " % job) in (text + " ")

def parse_gpu(text):
	"""--gpu: nvidia-smi's index of a GPU; '' (RIG_GPU unset or empty) is none."""
	text = (text or "").strip()
	if not text:
		return None
	if not text.isdigit():
		raise argparse.ArgumentTypeError("not a GPU's index (nvidia-smi's: 0, 1, ...): %s" % text)
	return int(text)

def gpu_plan(args, experiment, job=True):
	"""For --gpu: (the GPU this run holds alone, or None for the whole machine; what the job's environment gets;
	lines for the log). Without --gpu: (None, {}, []). job: a run's job, which is shown only that GPU (not hold's)."""
	want = getattr(args, "gpu", None)
	if want is None:
		return None, {}, []
	gpus = gpu_list()
	g = next((x for x in gpus if x.index == want), None)
	if gpus and g is None:
		sys.exit("rig.py: there is no GPU %d here; nvidia-smi lists %s" % (want, "; ".join("GPU %d %s" % (x.index, x.name) for x in gpus)))
	env = {"RIG_GPU": str(want)}
	if g and g.uuid.startswith("GPU-"):
		env["CUDA_VISIBLE_DEVICES"] = g.uuid
	else:  # no UUID to go by: the index, in nvidia-smi's order
		env.update(CUDA_VISIBLE_DEVICES=str(want), CUDA_DEVICE_ORDER="PCI_BUS_ID")
	name = "GPU %d%s" % (want, " (%s)" % g.name if g else "")
	pin = "; the job sees only %s (CUDA_VISIBLE_DEVICES=%s)" % (name, env["CUDA_VISIBLE_DEVICES"]) if job else ""
	why = ("--whole" if getattr(args, "whole", False) else "--strict" if getattr(args, "strict", False) else
		"the lock here is a flock; one GPU at a time needs the file lock" if not file_lock() else
		"an experiment machine" if experiment else
		"nvidia-smi lists %s" % ("no GPU" if not gpus else "only one GPU") if len(gpus) < 2 else None)
	if why:
		return None, env if job else {}, ["--gpu %d%s; this run holds the whole machine all the same (%s)" % (want, pin, why)]
	return want, env if job else {}, ["one GPU at a time: this run holds %s alone%s. A run holding another GPU may run "
		"beside it: that run's job, and its CPU and disk load, don't count against this one, which then ends "
		"RIG_SHARED (its results stand, but not its timings: the two share the CPU, memory, disks and PCIe); "
		"anything on %s outside this job does count" % (name, pin, name)]

def cmd_run(args):
	if not args.cmd:
		sys.exit("rig.py run: no command (rig.py run <owner> <tag> -- cmd ...)")
	make_log_dir(args, "run")
	lock = make_lock()
	if in_current_job(lock):
		# The job holding the rig asked for it again: waiting would wait on itself forever
		say("rig.py run: already inside the rig's job %s; running %s in it" % (os.environ["RIG_JOB"], args.tag))
		code = subprocess.call(args.cmd)
		sys.exit(code if code >= 0 else 128 - code)
	cfg = experiment_config()
	gpu, gpu_env, gpu_notes = gpu_plan(args, cfg is not None)
	lock = make_lock(gpu)
	if cfg:  # an experiment machine: a test starts only now or not at all, never waits in line
		args.no_wait = True
		why, _ = experiment_blockers(cfg, allow=allowed_kinds(args), owner=args.owner)
		if why:
			say("rig.py run: not now on this experiment machine: %s" % "; ".join(why))
			sys.exit(75)
	lock.acquire(args.owner, args.tag, args.no_wait)
	got = [None]
	closing, done = catch_console_close(got, lambda: abandon_run(lock))
	proc, found, ctrs, ctrs_error = None, [], None, None
	job = "%s-%d" % (re.sub(r"\W", "_", args.tag), os.getpid())
	try:
		lock.record(note=WAITING)
		if LINUX:  # the engines' events, followed from before the job starts, so that none of its containers goes unseen
			try:
				ctrs = Containers(job).start()
			except Exception as e:
				ctrs_error = "%s: %s" % (type(e).__name__, e)
		bg = background_for(args)
		wait_quiet(Watch(background=bg, allow=allowed_kinds(args), gpu=gpu,
			partners=holders_but(gpu) if gpu is not None else None), args)
		if cfg:  # again, now that the rig is ours; a STOP left from before is not for this run
			why, found = experiment_blockers(cfg, allow=allowed_kinds(args), owner=args.owner)
			if why:
				say("rig.py run: not now on this experiment machine: %s" % "; ".join(why))
				sys.exit(75)
			remove_marker("STOP")
			now = datetime.datetime.now()
			override = None if in_hours(cfg["hours"], now) else allow_for_run(read_allow(now), args.owner)
		log = logger(log_path(args, args.tag))
		# The log's first line before the job starts: a run whose job ran has a log, even when rig.py
		# is killed (SIGKILL) the moment RIG_BUSY names the job, and the log says nothing more then
		log("rig.py " + version_text())
		log_rules(log, args, bg)
		log_containers(log, ctrs, ctrs_error)
		for line in gpu_notes:
			log(line)
		catch_signals(got)
		env = dict(os.environ, RIG_JOB=job, RIG_OWNER=args.owner, RIG_TAG=args.tag, **gpu_env)
		# The lock names the job before the job starts: a guarded script (rig_guard.sh, .ps1) checks
		# at once whether it runs in the rig's job, and if it looked before the lock named its job, it
		# would re-run itself under rig.py and wait forever on the rig its own rig.py holds
		lock.record(job, None)
		if cfg and cfg["banner"] and found:
			if not banner_shows(job):
				log("the banner didn't show the test within 15 s, so it was not started")
				log("RIG_STOPPED at the machine by no banner showing (the job never started)")
				sys.exit(75)
			log("the banner shows the test (pid %s)" % banner_pid())
		if cfg:
			log("experiment machine: %s" % ("; ".join(session_text(s) for s in found) or "nobody logged on"))
			if override:
				log("outside the hours tests may start (%s), under the %s" % (cfg["hours"], allow_text(override)))
		# What the job leaves behind when its parent ends (Podman's conmon, a daemon that forks twice) stays in its tree
		adopts = LINUX and become_subreaper()
		proc = start_job(args.cmd, env, log)
		if ctrs:  # the job's clients: also by its session, and by descent from it
			ctrs.sid, ctrs.roots = proc.pid, {os.getpid(), proc.pid}
		lock.record(job, proc.pid)
		log("rig held by %s for %s (job %s, pid %d): %s" % (args.owner, args.tag, job, proc.pid, " ".join(shlex.join(args.cmd).split())))
		w = Watch(job=job, sid=None if WINDOWS else proc.pid, root_pid=proc.pid, background=bg, allow=allowed_kinds(args),
			gpu=gpu, partners=holders_but(gpu) if gpu is not None else None, containers=ctrs)
		if adopts:
			w.reap = {proc.pid} | (ctrs.helpers if ctrs else set())
		stopper = Stopper(cfg, found, allowed_kinds(args)) if cfg else None
		counts = watch(w, lambda: proc.poll() is None, log, args, got, lock, stopper, lambda: proc.poll() is not None)
		stopped, (apart, shared) = stopper and stopper.why, ([], [])
		if stopped:
			log("STOP: %s; ending the job" % stopped)
			apart, shared = end_job(proc, job)
			write_pause(cfg, stopped)
			remove_marker("STOP")
			log("tests paused: %s" % read_pause(datetime.datetime.now()))
			for ended in end_allow():  # someone is at the machine: every OK was for a time nobody needed it
				log("daytime override ended by the stop: %s" % ended)
		elif got[0]:
			if closing.is_set():  # the console is closing: Windows ends rig.py in seconds, so no 30 s for the job
				apart, shared = end_job(proc, job)
			else:
				apart, shared = stop_job(proc, got[0], job)
		code = proc.wait()
		for p in apart:
			log("stopped with the job, in a session of its own: %s" % describe(p))
		for p in shared:
			log("not stopped with the job, as others may use it: %s" % describe(p))
		# Whatever the job left running on a device keeps the rig until it ends (at most 60 s; not
		# while the console closes, when the job object has ended all of it): its processes, and its containers'
		# The rest it left running is named: the rig doesn't wait for it, and it may slow the next run
		def leftovers():
			procs = scan()
			inside = ctrs.jobs_container_pids(procs) if ctrs else set()
			return [p for p in procs.values() if p.job == job or p.kinds and p.pid in inside]
		t0 = time.monotonic()
		while not closing.is_set() and any(p.kinds for p in leftovers()) and time.monotonic() - t0 < 60:
			time.sleep(PERIOD)
		left = sorted(leftovers(), key=lambda p: (not p.kinds, -p.cpu))
		for n, p in enumerate(left):
			if p.kinds or n < 10:
				log("LEFTOVER still running after the job: %s" % describe(p))
		counts["left"] = [p for p in left if p.job == job]  # its containers have lines of their own (CONTAINER)
		if ctrs:  # what was found since the last look (CONTAINER lines), and the job's containers still running
			still = ctrs.left_running(scan())
			for line in ctrs.take_notes(final=True) + still:
				log(line)
		log("job exit %s" % code)
		finish(counts, log, got[0], stopped)
		if stopped:
			code = 75
	except BaseException as e:
		if proc is None or proc.poll() is not None:
			raise
		note, verdict = outlive(e, lambda: proc.poll() is None, log, got, "the job", lambda sig: stop_job(proc, sig, job))
		note("job exit %s" % proc.wait())
		note(verdict)
		raise
	finally:
		if ctrs:
			with contextlib.suppress(Exception):
				ctrs.stop()
		lock.release()
		for j in JOBS.values():
			j.close()
		JOBS.clear()
		done.set()
	sys.exit(code if code >= 0 else 128 - code)

def cmd_hold(args):
	start = proc_start(args.pid)
	if start is None:
		sys.exit("rig.py hold: pid %d is not running" % args.pid)
	make_log_dir(args, "hold")
	gpu, _, gpu_notes = gpu_plan(args, experiment_config() is not None, job=False)
	lock = make_lock(gpu)
	lock.acquire(args.owner, args.tag, args.no_wait)
	got = [None]
	closing, done = catch_console_close(got, lock.release)  # the held pid is left running, as on a signal
	held, ctrs, ctrs_error = False, None, None
	def running():
		return alive(args.pid, start)
	try:
		lock.record(note=WAITING)
		if LINUX:  # as in run; the job is named once the held pid's RIG_JOB is read
			try:
				ctrs = Containers().start()
				ctrs.roots = {os.getpid(), args.pid}
			except Exception as e:
				ctrs_error = "%s: %s" % (type(e).__name__, e)
		bg = background_for(args)
		partners = holders_but(gpu) if gpu is not None else None
		wait_quiet(Watch(root_pid=args.pid, background=bg, allow=allowed_kinds(args), gpu=gpu, partners=partners), args)
		if not running():
			sys.exit("rig.py hold: pid %d ended while waiting for the rig" % args.pid)
		p = scan().get(args.pid)
		job = (p and p.job) or "hold-%d" % args.pid
		if ctrs:
			ctrs.job, ctrs.sid = job, p and p.sid
		log = logger(log_path(args, args.tag))
		log("rig.py " + version_text())  # before RIG_BUSY names the pid, as in run
		log_rules(log, args, bg)
		log_containers(log, ctrs, ctrs_error)
		for line in gpu_notes:
			log(line)
		catch_signals(got)
		lock.record(job, args.pid, " (held for a running pid)")
		held = True
		log("rig held by %s for %s (running pid %d): %s" % (args.owner, args.tag, args.pid, cmdline(p) if p else "?"))
		w = Watch(job=p and p.job, sid=p and p.sid, root_pid=args.pid, background=bg, allow=allowed_kinds(args),
			gpu=gpu, partners=partners, containers=ctrs)
		counts = watch(w, running, log, args, got, lock)
		if ctrs:  # what was found since the last look (CONTAINER lines)
			ctrs.drain()
			for line in ctrs.take_notes(final=True):
				log(line)
		finish(counts, log, got[0] and "%s; the held pid was left running" % got[0])
	except BaseException as e:
		if not held or not running():
			raise
		note, verdict = outlive(e, running, log, got, "the held pid")
		note(verdict + ("; the held pid was left running" if got[0] else ""))
		raise
	finally:
		if ctrs:
			with contextlib.suppress(Exception):
				ctrs.stop()
		lock.release()
		done.set()

def gpu_status(state):
	"""status' lines on the GPUs one by one (a machine with two or more, or GPU locks), and on who waits in line."""
	gpus, holders = gpu_list(), {h["gpu"]: h for h in gpu_holders()}
	if len(gpus) >= 2 or holders:
		names = {g.index: g.name for g in gpus}
		print("one GPU at a time (rig.py run --gpu <N>, or RIG_GPU=<N>):")
		for i in sorted(set(names) | set(holders)):
			h = holders.get(i)
			print("    GPU %d%s: %s" % (i, " (%s)" % names[i] if i in names else "", "held alone: " + h["line"] if h else
				"held with the whole machine" if state in ("held", "hand") else "free"))
	queue = tickets()
	if queue:
		print("in line, oldest first:")
		for n, (name, f) in enumerate(queue, 1):
			print("    %d. %s (%s pid %s)" % (n, ticket_text(f), f.get("by", "rig.py"), f.get("rigpid", "?")))

def cmd_status(args):
	lock = make_lock()
	notes = []
	if isinstance(lock, FileLock) and os.path.isdir(ROOT):
		with guarded(lock.path):
			notes = lock.sync()  # what has ended, on the GPUs one by one and in line
	state, info = lock.state()
	if state in ("held", "hand"):
		print("rig held: %s" % lock.describe(state, info))
	elif state == "shared":
		print("rig held: %s" % info)
	else:
		print("rig free" + (" (stale %s cleared: %s)" % ("gpu.lock" if isinstance(lock, FileLock) else "RIG_BUSY", info) if info else ""))
		if info:
			if isinstance(lock, FileLock):
				with guarded(lock.path):
					if lock.state()[0] == "stale":
						retry(os.remove, lock.path)
			else:
				lock.clear_stale()
	print("rig.py " + version_text())  # second: scripts look for "rig held" or "rig free" first
	for note in notes:
		print(note)
	if isinstance(lock, FileLock):
		gpu_status(state)
	cfg = experiment_config()
	if cfg:
		now = datetime.datetime.now()
		found = sessions()
		paused, banner = read_pause(now), banner_pid()
		print("experiment machine: tests may start %s (now %s); %s; banner %s" % (cfg["hours"],
			"inside" if in_hours(cfg["hours"], now) else "outside", "paused: %s" % paused if paused else "not paused",
			"running (pid %d)" % banner if banner else "not running"))
		for override in read_allow(now):
			print("    %s" % allow_text(override))
		print("    sessions: %s" % ("can't tell (quser failed)" if found is None else
			"; ".join(session_text(s) for s in found) or "nobody logged on"))
	m = re.search(r"\bjob=(\S+)", info) if state == "held" else None
	job = m and m.group(1)
	named = named_job(info) if state == "held" else None
	root = named[0] if named and alive(*named) else None  # the job's first process: still that one, not its pid reused
	bg = background_for(args)
	# The job's processes (on Windows, those it started); with GPUs held one at a time, those of every such run
	holders = [h for h in gpu_holders() if h["state"] == "held"] if isinstance(lock, FileLock) else []
	# The job's containers, as its rig.py found them (Containers.publish)
	ctrs = Containers.published_by(job) if LINUX and job else None
	w = Watch(job=job, root_pid=root, background=bg, partners=(lambda: holders) if holders else None, containers=ctrs)
	w.sample()
	time.sleep(1.0)
	_, load = w.sample()
	procs = scan(gpus=bool(holders)) if holders else scan()
	sides = Sides(procs, holders) if holders else None
	if WINDOWS:
		ports = sorted(rig_windows.serial_devices().values())
		names = {"gpu": "GPU (nvidia-smi%s, python*.exe)" % ("" if NVSMI else ": none"), "encoder": "video encoder (ffmpeg*.exe)",
			"camera": "FLIR cameras (Spinnaker loaded)", "trigger": "trigger (%s)" % (" ".join(ports) or "no COM port"),
			"ephys": "ephys acquisition (%s)" % ", ".join(rig_windows.EPHYS_NAMES)}
	elif MACOS:
		ports = rig_macos.serial_ports()
		names = {"gpu": "GPU", "encoder": "video encoder", "camera": "FLIR cameras",
			"trigger": "trigger (%s)" % (" ".join(ports) or "no USB serial port plugged in"),
			"ephys": "ephys acquisition (%s)" % ", ".join(EPHYS_NAMES)}
	else:
		cams = flir_cameras()
		jetson = os.path.isdir("/dev/nvgpu")  # a Jetson's integrated GPU (see device_kind)
		names = {"gpu": "GPU compute (%s)" % ("/dev/nvgpu/*, /dev/nvhost-*gpu" if jetson else
				"/dev/nvidia<N>, nvidia-smi" if NVSMI else "/dev/kfd"),
			"encoder": "video encoder (%s)" % ("/dev/v4l2-nvenc, /dev/dri/renderD*" if jetson else "/dev/dri/renderD*"),
			"camera": "FLIR cameras (%d on USB: %s)" % (len(cams), " ".join(sorted(cams.values())) or "none"),
			"trigger": "trigger (%s)" % (" ".join(sorted(
				"/dev/" + d for d in os.listdir("/dev") if re.match(r"tty(ACM|USB)\d+$", d))) or "none plugged in"),
			"ephys": "ephys acquisition (%s)" % ", ".join(EPHYS_NAMES)}
	for k in KINDS:
		users = [p for p in procs.values() if k in p.kinds and p.pid != os.getpid()]
		if k in UNWATCHED and not (k == "gpu" and holders):  # with GPUs held one at a time, nvidia-smi's
			print("%-48s %s" % (names[k] + ":", "not watched on macOS"))
			continue
		unseen = " (nvidia-smi fails, so not known: %s)" % SMI_FAILED[0] if k == "gpu" and SMI_FAILED[0] else ""
		print("%-48s %s" % (names[k] + ":", ("" if users else "none seen" if unseen else "free") + unseen))
		for p in users:
			# the job's: in it (RIG_JOB, its Windows job object), or below the line's pid=. vm-oline's GPU queue writes its
			# own line, with pid= but no job=, and runs each job in a job object of its own
			mine = (job and p.job == job) or (root and Watch.below(p, procs, {root})) or (ctrs and ctrs.owns(p))
			side = sides.side(p) if sides else None
			print("    %s%s" % ("[job] " if mine else "[GPU %d's job] " % side if side is not None else "", describe(p, 120)))
	print("%-48s %s" % ("desktop on the GPU (not waited for):", desktop_text(
		{(p.pid, p.start): p for p in procs.values() if "desktop" in p.kinds})))
	for row in gpu_clocks():
		print(clock_text(row))
	cpu = cpu_clock()
	if cpu:
		print(cpu_text(cpu) + ("   (a CPU held below its top clock slows every CPU-bound step; noted on a run's last line)"
			if cpu_capped(cpu) else ""))
	if load:
		cpu, io, top, disks = load[:4]
		print("load outside the job%s (1 s): cpu %.1f cores, disk %.0f MB/s%s   (run waits above %.1f cores or %.0f MB/s)" % (
			"s on single GPUs" if holders else "", cpu, io, "" if disks is None else " (all disks %.0f)" % disks, args.cpu, args.io))
		if holders and load.partner:
			print("    the jobs on single GPUs themselves: cpu %.1f cores, disk %.0f MB/s" % load.partner)
		for c, b, p in top[:5]:
			i = bg.match(p) if bg.entries else None
			print("    %d %.1f cores %.0f MB/s %s%s" % (p.pid, c, b, cmdline(p)[:110],
				"" if i is None else "   [background: %s]" % bg.entries[i]["label"]))
		if load.background:
			print("    background (background.json): %s; the rest: cpu %.1f cores, disk %.0f MB/s" % (
				background_text(load.background), load.rest_cpu, load.rest_io))
	if bg.entries or bg.problems:
		print("background (%s): %s" % (bg.path, bg.text()))
		for problem in bg.problems:
			print("    " + problem)

def cmd_break(args):
	lock = make_lock()
	if not isinstance(lock, FileLock):
		state, info = lock.state()
		if state == "held":
			sys.exit("rig.py break: %s holds the rig (%s); stop it instead" % (
				"the job of a rig.py that has ended" if lock.orphan else "a running rig.py", info or "no RIG_BUSY"))
		if info and not lock.clear_stale():
			sys.exit("rig.py break: the rig was taken this moment (%s)" % lock.text())
		print("rig free" + (" (RIG_BUSY cleared: %s)" % info if info else ""))
		return
	with guarded(lock.path):
		for note in lock.sync():  # the GPUs' locks, and tickets, whose rig.py has ended
			print(note)
		state, info = lock.state()
		if state == "held":
			sys.exit("rig.py break: a running rig.py or its job holds the rig (%s); stop it instead" % info)
		if state == "shared":
			sys.exit("rig.py break: runs hold single GPUs (%s); stop them instead" % info)
		if state == "free":
			print("rig free: there is no gpu.lock")
			return
		retry(os.remove, lock.path)
	print("removed %s gpu.lock: %s" % ("a hand-written" if state == "hand" else "a stale", info))

def cmd_allow(args):
	cfg = experiment_config()
	if cfg is None:
		say("rig.py allow: not an experiment machine (no %s): its hours are not limited, so nothing to override" % (
			os.path.join(ROOT, "experiment.json")))
		sys.exit(2)
	if args.end:
		who = None if args.all else (args.only or "any")
		ended = end_allow(who)
		for line in ended:
			say("daytime override ended: %s" % line)
		if not ended:
			say("there was no daytime override%s" % ("" if who is None else " for " + who))
		for f in read_allow(datetime.datetime.now()):
			say("still in force: %s" % allow_text(f))
		return
	if args.all:
		say("rig.py allow: --all is for --end")
		sys.exit(2)
	if not args.until or not (args.reason or "").strip():
		say("rig.py allow: --until and --reason are both needed (or --end)")
		sys.exit(2)
	now = datetime.datetime.now()
	try:
		until = parse_until(args.until, now)
	except ValueError as e:
		say("rig.py allow: --until %s" % e)
		sys.exit(2)
	by = args.owner or os.environ.get("RIG_OWNER") or "unnamed"
	who = args.only or "any"
	replaced = write_allow(until, args.reason.strip(), who, by, now)
	say("%s's runs may start outside the hours (%s) until %s; PAUSE, the idle rule and the banner still apply" % (
		"any owner" if who == "any" else who, cfg["hours"], until.strftime("%Y-%m-%d %H:%M:%S")))
	if replaced:
		say("it replaces the override for %s that was there: %s" % (who, replaced))
	for f in read_allow(now):
		say(("this: " if allow_for(f) == who else "also in force: ") + allow_text(f))

def main(argv=None):
	# First, so that a rig.py watching a run can tell this one is a rig.py however it was started (over ssh)
	mark_self(((sys.argv[1:] if argv is None else argv) or ["?"])[0])
	for stream in (sys.stdout, sys.stderr):
		try:
			stream.reconfigure(errors="replace")
		except AttributeError:
			pass
	ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip(),
		formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__.split("\n\n", 1)[1])
	sub = ap.add_subparsers(dest="action", required=True)
	def limits(p):
		p.add_argument("--cpu", type=float, default=float(os.environ.get("RIG_CPU", 2.0)),
			help="CPU outside the job above which run waits and the run is contaminated, in cores (default 2, or RIG_CPU)")
		p.add_argument("--io", type=float, default=float(os.environ.get("RIG_IO", 50)),
			help="the same for disk reads and writes, MB/s (default 50, or RIG_IO)")
		p.add_argument("--load-looks", type=int, default=int(os.environ.get("RIG_LOAD_LOOKS", 2)),
			help="load outside the job contaminates a run when it lasts this many looks in a row (default 2, or RIG_LOAD_LOOKS) ...")
		p.add_argument("--load-share", type=float, default=float(os.environ.get("RIG_LOAD_SHARE", 0.2)),
			help="... or comes in more than this share of the run's looks (default 0.2, or RIG_LOAD_SHARE)")
		p.add_argument("--strict", action="store_true", default=os.environ.get("RIG_STRICT") == "1",
			help="every look with load outside the job above --cpu or --io contaminates the run, and background.json "
			"is not used (or RIG_STRICT=1)")
	limits(sub.add_parser("status", help="who holds the rig, and who uses each device"))
	sub.add_parser("break", help="remove a lock that nothing holds any more, or one written by hand")
	sub.add_parser("version", help="this copy's version, and the installed one's")
	p = sub.add_parser("install", help="install this rig.py (a checkout's) as the rig's, when the rig is free")
	p.add_argument("--from", dest="source", help="the checkout (or the folder holding rig.py) to install from; "
		"default: this rig.py's own folder")
	p.add_argument("--check", action="store_true", help="only say whether the installed copy differs (exit 3 if it does)")
	p.add_argument("--owner", help="who installs it (default RIG_OWNER)")
	p.add_argument("--allow-dirty", action="store_true", help="install uncommitted changes to the lock's files")
	p.add_argument("--allow-older", action="store_true", help="install a commit older than the installed one")
	p.add_argument("--commit", help="the commit the files are from, when --from is a copy, not a git checkout")
	p = sub.add_parser("allow", help="on an experiment machine: let tests start outside its hours until a set time "
		"(a daytime override that ends by itself)")
	p.add_argument("--until", help="when it ends: HH:MM (today), 'YYYY-MM-DD HH:MM', or from now: 90m, 2h; at most 12 h ahead")
	p.add_argument("--reason", help="why (whose OK, for what test); it goes in each run's log")
	p.add_argument("--for", dest="only", help="only runs with this owner (default: any owner). Each owner's override is "
		"its own: another --for's stays as it is")
	p.add_argument("--owner", help="who gives it (default RIG_OWNER)")
	p.add_argument("--end", action="store_true", help="end the override now: the one for --for's owner (or for any owner)")
	p.add_argument("--all", action="store_true", help="with --end: end every override, whoever's")
	for name in ("run", "hold"):
		p = sub.add_parser(name)
		limits(p)
		p.add_argument("--no-wait", action="store_true", default=os.environ.get("RIG_NOWAIT") == "1",
			help="exit 75 instead of waiting when the rig is busy (or RIG_NOWAIT=1)")
		p.add_argument("--allow", type=parse_allow, default=os.environ.get("RIG_ALLOW", ""),
			help="kinds outside the job not waited for and not counted, only logged, comma-separated: ephys for a "
			"recording run beside SpikeGLX (or RIG_ALLOW)")
		p.add_argument("--gpu", type=parse_gpu, default=os.environ.get("RIG_GPU"),
			help="hold only this GPU (nvidia-smi's index; rig.py status lists them), so that a run holding another GPU "
			"can run beside it; run's job sees only it (CUDA_VISIBLE_DEVICES). Needs two or more GPUs and the file lock "
			"(Windows); elsewhere it holds the whole machine (or RIG_GPU)")
		p.add_argument("--whole", action="store_true", default=os.environ.get("RIG_WHOLE") == "1",
			help="with --gpu: hold the whole machine all the same, for timings (--strict does too) (or RIG_WHOLE=1)")
		p.add_argument("--log-dir", default=os.environ.get("RIG_LOGDIR"),
			help="where <tag>.rig.log goes (default: the current folder, or RIG_LOGDIR)")
		p.add_argument("owner", help="who runs it: the session's name")
		p.add_argument("tag", help="the run's name; its log is <tag>.rig.log")
		if name == "run":
			p.add_argument("cmd", nargs=argparse.REMAINDER, help="-- then the command")
		else:
			p.add_argument("pid", type=int)
	args = ap.parse_args(argv)
	if args.action == "run" and args.cmd[:1] == ["--"]:
		args.cmd = args.cmd[1:]
	{"status": cmd_status, "run": cmd_run, "hold": cmd_hold, "break": cmd_break, "version": cmd_version,
		"install": cmd_install, "allow": cmd_allow}[args.action](args)

if __name__ == "__main__":
	main()
