"""rig.py and containers: a Docker or Podman container the job starts is the job's; one anyone else starts is not.

A container's processes descend from nothing the job started (Docker's from containerd's shim, Podman's from conmon), so
rig.py knows them by their cgroup and follows the engines' events to see whose client started each one (Containers). The
rules, on made-up processes and events, run on any OS; whole runs need Linux and a Docker daemon (or Podman) this user can
use, as on GitHub's Ubuntu runners, and skip themselves otherwise.
"""

import io, os, re, shutil, subprocess, sys, time, types

import pytest

LOCK_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # this repository: the lock files are at its top
RIG = os.path.join(LOCK_DIR, "rig.py")
sys.path.insert(0, LOCK_DIR)
import rig  # noqa: E402

# rig.py looks at the whole machine (every process on it, its CPU and disk load): these tests run with no
# other test beside them (conftest.py, 'alone')
pytestmark = pytest.mark.alone

A = "07f8c2b4ec90c1a44dc48e10a34a751e9b104730adbc0fcf718b17b01bbce338"  # a container id, as the EVO-X2's docker gave one
B = "b" * 64
C = "c" * 64
STEP = "ygfivrpv2llq7noo0wx92vc6l"  # a docker build step's id (BuildKit's), as on the EVO-X2


def last(log):
	# the log's last line, without its time
	return log.strip().splitlines()[-1].split(" ", 1)[1]


def load_naming(log, *marks):
	# the log's LOAD lines that name a process whose command line or container tag holds one of marks
	return [l for l in log.splitlines() if " LOAD " in l and any(m in l for m in marks)]


def fake(pid, cmd="sleep 9", ppid=1, start=None, job=None, kinds=(), ctr=None, client=False):
	p = rig.Proc()
	p.pid, p.ppid, p.sid, p.start, p.cpu, p.io = pid, ppid, None, start if start is not None else pid, 0.0, 0
	p.kinds, p.cmd, p.job, p.user = set(kinds), cmd, job, None
	p.ctr, p.client = ctr, (cmd.split() if client else None)
	return p


def test_a_containers_processes_are_known_by_their_cgroup_or_their_helpers_command_line():
	cg = rig.cgroup_container
	assert cg("0::/system.slice/docker-%s.scope\n" % A) == ("docker", A)  # systemd's cgroup driver (the EVO-X2's)
	assert cg("12:pids:/docker/%s\n11:memory:/docker/%s\n" % (A, A)) == ("docker", A)  # cgroupfs, cgroup v1
	assert cg("0::/user.slice/user-1000.slice/user@1000.service/user.slice/libpod-%s.scope/container\n" % A) == ("podman", A)
	assert cg("0::/user.slice/user-1000.slice/user@1000.service/user.slice/libpod-conmon-%s.scope\n" % A) == ("podman", A)
	assert cg("0::/system.slice/system.slice:docker:%s\n" % STEP) == ("build", STEP)  # a docker build's RUN
	assert cg("0::/docker/buildkit/%s\n" % STEP) == ("build", STEP)
	assert cg("0::/user.slice/user-1000.slice/session-2438.scope\n") is None
	assert cg("0::/system.slice/docker.service\n") is None  # dockerd itself: an engine, by its name
	h = rig.helper_container
	assert h("containerd-shim", ("/usr/bin/containerd-shim-runc-v2 -namespace moby -id %s -address "
		"/run/containerd/containerd.sock" % A).split()) == ("docker", A)
	assert h("containerd-shim", ("/usr/bin/containerd-shim-runc-v2 -namespace k8s.io -id %s" % A).split()) is None
	assert h("runc", ("runc --root /var/run/docker/runtime-runc/moby --log-format json create --bundle "
		"/run/containerd/io.containerd.runtime.v2.task/moby/%s %s" % (A, A)).split()) == ("docker", A)
	assert h("runc", ("runc --log /var/lib/docker/buildkit/executor/runc-log.json --log-format json run --bundle "
		"/var/lib/docker/buildkit/executor/%s --keep %s" % (STEP, STEP)).split()) == ("build", STEP)
	assert h("conmon", ("/usr/bin/conmon --api-version 1 -c %s -u %s -r /usr/bin/crun -b "
		"/home/u/.local/share/containers/storage/overlay-containers/%s/userdata" % (A, A, A)).split()) == ("podman", A)
	assert h("crun", ("crun create --bundle /home/u/.local/share/containers/storage/overlay-containers/%s/userdata %s"
		% (A, A)).split()) == ("podman", A)
	# Engines by their name; a process with no cgroup of its container's (Podman's without cgroups) by its conmon
	procs = {p.pid: p for p in (fake(1, "systemd"), fake(10, "conmon -c %s" % A, ctr=("podman", A)), fake(11, "sh", ppid=10),
		fake(12, "busy", ppid=11), fake(20, "dockerd", ctr=("engine", "dockerd")), fake(21, "unpigz -d", ppid=20),
		fake(30, "bash"), fake(31, "sleep 5", ppid=30))}
	keys = rig.Containers.keys_of(procs)
	assert keys[(12, 12)] == ("podman", A) and keys[(21, 21)] == ("engine", "dockerd")
	assert keys[(31, 31)] is None and keys[(1, 1)] is None


def test_what_a_client_was_asked_to_do():
	def command(line):
		return rig.client_command(line.split())[0]
	assert command("docker run -d --name x busybox") == "run"
	assert command("/usr/bin/docker -H unix:///var/run/docker.sock --log-level debug run busybox") == "run"
	assert command("docker --context=default container run busybox") == "run"
	assert command("docker image build -t x .") == "build" and command("docker buildx build .") == "build"
	assert command("/usr/libexec/docker/cli-plugins/docker-buildx buildx bake") == "build"
	assert command("docker compose -f a.yml -p proj up -d") == "compose:up"
	assert command("/usr/libexec/docker/cli-plugins/docker-compose compose -f a.yml up -d") == "compose:up"
	assert command("docker-compose up -d") == "compose:up"
	assert command("/usr/bin/python3 /usr/bin/podman-compose up -d") == "compose:up"
	assert command("podman --root /x --runroot /y run alpine") == "run"
	assert command("docker") is None and command("docker --debug") is None
	assert rig.looking("ps") and rig.looking("compose:logs") and not rig.looking("run") and not rig.looking(None)
	assert rig.building("build", []) and rig.building("compose:up", ["--build"]) and not rig.building("compose:up", ["-d"])


def test_which_clients_could_have_made_a_containers_event():
	event = dict(kind="create", id=A, name="web", image="nginx", compose=False)
	def could(line, **kw):
		return rig.could_start(*rig.client_command(line.split()), dict(event, **kw))
	assert could("docker run -d --name web nginx") is True
	assert could("docker run -d --name=other nginx") is False
	assert could("docker run -d nginx:latest") is True  # by its image, :latest or not
	assert could("podman run docker.io/library/nginx") is True
	assert could("docker run -d redis") is False
	assert could("docker create --name web nginx") is True
	assert could("docker create --name web nginx", kind="start") is False  # a create starts nothing
	assert could("docker start web", kind="start") is True and could("docker start %s" % A[:12], kind="start") is True
	assert could("docker start db", kind="start") is False and could("docker start web") is False
	assert could("docker exec web ls", kind="exec") is True and could("docker exec db ls", kind="exec") is False
	assert could("docker run --name web nginx", kind="exec") is False
	assert could("docker logs -f web") is False and could("docker ps") is False and could("docker build .") is False
	assert could("docker compose up -d") is False and could("docker compose up -d", compose=True) is True
	assert could("docker compose exec web ls", kind="exec", compose=True) is True
	assert could("docker --debug") is None  # nothing to go by: against the job, when it is someone else's


def test_a_containers_verdict_follows_whose_client_could_have_started_it():
	c = rig.Containers("job-1")
	S, run = rig.Sighting, "docker run --name x busybox"
	mine = rig.Client(10, 10, True, "run", ["--name", "x", "busybox"], run)
	theirs = rig.Client(20, 20, False, "run", ["busybox"], "docker run busybox")
	their_exec = rig.Client(21, 21, False, "exec", ["x", "ls"], "docker exec x ls")
	a, b, d, e, f = ("docker", A), ("docker", B), ("podman", C), ("docker", "e" * 64), ("podman", "f" * 64)
	c.judge(S("create", a, "x", "busybox", None, [mine], []))
	assert c.verdicts[a][0] is True and "created by the job's 10 (%s)" % run in c.verdicts[a][1]
	c.judge(S("start", a, "x", "busybox", None, [], []))  # its client had ended by the start: what was seen stands
	assert c.verdicts[a][0] is True
	c.judge(S("exec", a, "x", "busybox", None, [], [their_exec]))  # someone else's command in it: outside from now on
	assert c.verdicts[a] == (False, "a client outside the job ran a command in it: 21 (docker exec x ls)")
	c.judge(S("create", b, "y", "busybox", None, [mine], [theirs]))  # either could have: not the job's
	assert c.verdicts[b][0] is False and ") (or by the job's 10 (" in c.verdicts[b][1]
	c.judge(S("start", d, "z", "alpine", None, [], []))  # no client seen (its client ended first, or the engine's API)
	assert d not in c.verdicts  # a look decides: by whether its processes descend from the job's
	c.judge(S("exec", f, "v", "alpine", None, [], [their_exec]))  # someone else's command in an undecided one: outside
	assert c.verdicts[f] == (False, "a client outside the job ran a command in it: 21 (docker exec x ls)")
	c.judge(S("create", e, "w", "busybox", "job-1", [], [theirs]))  # labelled rig.job=<the job>: the job's
	assert c.verdicts[e] == (True, "labelled rig.job=job-1")
	notes = c.take_notes()
	assert notes[0] == "CONTAINER docker 07f8c2b4ec90 x (busybox): the job's, created by the job's 10 (%s)" % run
	assert notes[1].startswith("CONTAINER docker 07f8c2b4ec90 x (busybox): outside the job, a client outside the job ran")
	assert len(notes) == 5 and not c.take_notes()  # one line per verdict that changed: the start changed none


@pytest.fixture
def machine(monkeypatch):
	"""rig.scan gives this process and whatever is in procs (pid: Proc), a look each second, on any OS."""
	procs = {}
	clock = iter(range(1000))
	monkeypatch.setattr(rig, "scan", lambda own=(), gpus=False: {**procs, os.getpid(): fake(os.getpid(), ppid=0, start=0)})
	monkeypatch.setattr(rig, "disk_bytes", lambda: None)
	monkeypatch.setattr(rig, "cmdline", lambda p: p.cmd)
	monkeypatch.setattr(rig, "NVSMI", None)
	monkeypatch.setattr(rig.time, "perf_counter", lambda: float(next(clock)))
	return procs


def test_the_jobs_container_is_the_jobs_and_anothers_is_outside(machine):
	# The job's docker client (its RIG_JOB) ran container A; someone else's ran B. Each has a busy process and a desktop
	# (as a desktop image's sway and Xwayland); dockerd works while the job's client runs
	c = rig.Containers("job-1")
	c.judge(rig.Sighting("create", ("docker", A), "desk", "desktop-image:1", None,
		[rig.Client(100, 100, True, "run", ["-d", "desktop-image:1"], "docker run -d desktop-image:1")], []))
	c.judge(rig.Sighting("create", ("docker", B), "other", "busybox", None, [],
		[rig.Client(500, 500, False, "run", ["busybox"], "docker run busybox")]))
	machine.update({p.pid: p for p in (fake(100, "docker run -d desktop-image:1", job="job-1", client=True),
		fake(200, "containerd-shim-runc-v2 -namespace moby -id " + A, ctr=("docker", A)),
		fake(201, "firefox", ppid=200, ctr=("docker", A)), fake(202, "sway -c /etc/sway.config", ppid=200, ctr=("docker", A),
			kinds={"desktop"}),
		fake(300, "containerd-shim-runc-v2 -namespace moby -id " + B, ctr=("docker", B)),
		fake(301, "busy", ppid=300, ctr=("docker", B)), fake(302, "Xwayland :1", ppid=300, ctr=("docker", B), kinds={"desktop"}),
		fake(400, "/usr/bin/dockerd -H fd://", ctr=("engine", "dockerd")),
		fake(150, "Xwayland :2", job="job-1", kinds={"desktop"}))})  # a desktop the job started itself, in no container
	w = rig.Watch(job="job-1", containers=c)
	w.sample()
	for pid in (201, 301, 400):
		machine[pid].cpu += 1.0
	users, load = w.sample()
	assert [p.pid for _, _, p in load.top] == [301] and round(load.cpu, 1) == 1.0, load
	assert set(w.desktops) == {(302, 302)}  # the job's own desktops (its container's, its own) are no desktop sighting
	assert "301 1.0 cores 0 MB/s busy [docker container bbbbbbbbbbbb]" in rig.load_text(load)
	assert [n.split(":")[0] for n in c.take_notes()] == ["CONTAINER docker 07f8c2b4ec90 desk (desktop-image", "CONTAINER docker bbbbbbbbbbbb other (busybox)"]
	# Someone else's docker ps changes nothing; their docker pull keeps dockerd busy for them too: then it is outside
	machine[501] = fake(501, "docker ps", client=True)
	machine[400].cpu += 1.0
	assert [p.pid for _, _, p in w.sample()[1].top] == []
	machine[502] = fake(502, "docker pull ubuntu", client=True)
	machine[400].cpu += 1.0
	assert [p.pid for _, _, p in w.sample()[1].top] == [400]
	# The job's client ended, its container runs on: dockerd still works for the job alone
	for pid in (100, 501, 502):
		del machine[pid]
	machine[400].cpu += 1.0
	assert [p.pid for _, _, p in w.sample()[1].top] == []


def test_an_engine_tidying_up_after_the_jobs_client_works_for_the_job(machine):
	# containerd's work between two looks, when the job's client ended between them: still for that client, if it was the only
	# one at work. Not what containerd does after that
	def looks(client="docker build -t x .", beside=None, then=None):
		machine.clear()
		machine.update({100: fake(100, client, job="job-1", client=True),
			400: fake(400, "/usr/bin/containerd", ctr=("engine", "containerd"))})
		if beside:
			machine[500] = fake(500, beside, client=True)
		w, out = rig.Watch(job="job-1", containers=rig.Containers("job-1")), []
		w.sample()
		del machine[100]
		machine.pop(500, None)
		if then:
			machine[501] = fake(501, then, client=True)
		for _ in range(2):
			machine[400].cpu += 1.0
			out.append([p.pid for _, _, p in w.sample()[1].top])
		return out
	assert looks() == [[], [400]]
	assert looks(beside="docker ps") == [[], [400]]  # someone else's that only looks changes nothing
	assert looks(beside="docker pull ubuntu") == [[400], [400]]  # someone else's was at work too: whose work was it?
	assert looks(then="docker pull ubuntu") == [[400], [400]]
	assert looks(client="docker ps") == [[400], [400]]  # the job's own only looked: nothing to tidy up


def test_a_build_step_is_the_jobs_while_only_the_jobs_client_builds(machine):
	c = rig.Containers("job-1")
	machine.update({p.pid: p for p in (fake(100, "docker build -t x .", job="job-1", client=True),
		fake(600, "sh -c make", ctr=("build", STEP)))})
	w = rig.Watch(job="job-1", containers=c)
	w.sample()
	machine[600].cpu += 2.0
	assert w.sample()[1].top == []
	machine[700] = fake(700, "docker buildx build -t y .", client=True)  # someone else builds too: whose step is it?
	machine[600].cpu += 2.0
	assert [p.pid for _, _, p in w.sample()[1].top] == [600]


# What Docker 29.1.3's API said (docker events, 29 December 2026, Ubuntu 24.04) as its old builder ran one RUN step: the
# step's container is made from the image so far, by its ID, and no docker run or create shows
OLD_STEP = "622c4050fec526d99079368df1a44600b5734d1e0fe7824e2a93de80574380cf"
OLD_BUILD_EVENTS = b"""\
{"Type":"container","Action":"create","Actor":{"ID":"622c4050fec526d99079368df1a44600b5734d1e0fe7824e2a93de80574380cf","Attributes":{"image":"sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09","name":"crazy_stonebraker","org.opencontainers.image.version":"24.04"}},"scope":"local","time":1798573189,"timeNano":1798573189592647752}
{"Type":"container","Action":"attach","Actor":{"ID":"622c4050fec526d99079368df1a44600b5734d1e0fe7824e2a93de80574380cf","Attributes":{"image":"sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09","name":"crazy_stonebraker","org.opencontainers.image.version":"24.04"}},"scope":"local","time":1798573189,"timeNano":1798573189592696907}
{"Type":"network","Action":"connect","Actor":{"ID":"f0296dc0a713f5a5f0104301d28ff0be3f18d31403b70dd01eb917dc210b1a56","Attributes":{"container":"622c4050fec526d99079368df1a44600b5734d1e0fe7824e2a93de80574380cf","name":"bridge","type":"bridge"}},"scope":"local","time":1798573189,"timeNano":1798573189679614994}
{"Type":"container","Action":"start","Actor":{"ID":"622c4050fec526d99079368df1a44600b5734d1e0fe7824e2a93de80574380cf","Attributes":{"image":"sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09","name":"crazy_stonebraker","org.opencontainers.image.version":"24.04"}},"scope":"local","time":1798573189,"timeNano":1798573189688430078}
"""


def client_of(pid, line, mine, ppid=1):
	return rig.Client(pid, pid, mine, *rig.client_command(line.split()), line, ppid)


def after_events(clients, events=OLD_BUILD_EVENTS, verdict=None):
	"""A Containers of job-1's that has read events from Docker while clients ran; verdict: the container's before them."""
	c = rig.Containers("job-1")
	if verdict:
		c.verdicts[("docker", OLD_STEP)] = verdict
	c.clients_now = lambda now: clients
	c.live["docker"], c.stopping = 1, True  # stopping: the events end here, which is nothing to note
	c.read_docker(None, io.BytesIO(events), "docker.sock")
	c.drain()
	return c


def test_a_step_of_dockers_old_builder_is_the_builds_who_runs_it():
	# Without BuildKit (no buildx plugin, or DOCKER_BUILDKIT=0) a docker build runs each step in a container of its own
	key = ("docker", OLD_STEP)
	job = client_of(10, "docker build -t x .", True)
	theirs = client_of(20, "docker build -t y .", False)
	c = after_events([job])
	assert c.verdicts[key] == (True, "created by the job's 10 (docker build -t x .)")
	assert c.take_notes()[0] == ("CONTAINER docker 622c4050fec5 crazy_stonebraker (sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09): "
		"the job's, created by the job's 10 (docker build -t x .)")
	assert after_events([client_of(10, "docker-compose build web", True)]).verdicts[key][0] is True
	assert after_events([client_of(10, "docker compose up --build", True)]).verdicts[key][0] is True
	# Someone else's build, or one of each: outside the job
	assert after_events([theirs]).verdicts[key] == (False, "created by 20 (docker build -t y .)")
	assert after_events([job, theirs]).verdicts[key][0] is False


def test_a_build_that_makes_no_containers_makes_none_the_jobs():
	# BuildKit's builds make no container: docker build hands over to its buildx plugin, and docker compose build may to
	# compose's, and that to buildx. A container by an image's ID that comes meanwhile is somebody else's
	key = ("docker", OLD_STEP)
	plugin = "/usr/libexec/docker/cli-plugins/docker-buildx buildx build -t x ."
	kit = lambda pid, mine: [client_of(pid + 1, plugin, mine, ppid=pid), client_of(pid, "docker build -t x .", mine)]
	assert key not in after_events(kit(10, True)).verdicts  # no client seen: the next looks decide, as before
	compose = [client_of(12, "docker-buildx buildx bake", True, ppid=11),
		client_of(11, "/usr/libexec/docker/cli-plugins/docker-compose compose build", True, ppid=10),
		client_of(10, "docker compose build", True)]
	assert key not in after_events(compose).verdicts
	assert key not in after_events([client_of(10, "podman build .", True)]).verdicts  # its containers are no docker's
	assert key not in after_events([client_of(10, "docker pull ubuntu", True)]).verdicts
	# Their BuildKit build takes nothing from the job's old one, nor the job's from theirs
	old = client_of(30, "docker build -t z .", True)
	assert after_events(kit(20, False) + [old]).verdicts[key][0] is True
	assert after_events(kit(10, True) + [old._replace(mine=False)]).verdicts[key][0] is False
	# A container made from an image by its name isn't a build's step, but a program's on docker's API
	named = OLD_BUILD_EVENTS.replace(b"sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09", b"nginx:1")
	assert key not in after_events([client_of(10, "docker build -t x .", True)], named).verdicts


def test_a_container_that_starts_again_during_a_build_is_no_step_of_it():
	# One made earlier from an image's ID, by a restart policy or through docker's API: a build makes its steps' containers
	key, start = ("docker", OLD_STEP), OLD_BUILD_EVENTS.splitlines(True)[-1]
	job, theirs = client_of(10, "docker build -t x .", True), client_of(20, "docker build -t y .", False)
	before = (False, "running since before the run")
	assert after_events([job], start, before).verdicts[key] == before
	assert key not in after_events([job], start).verdicts  # no client seen: the next looks decide
	own = (True, "created by the job's 5 (docker run -d x)")
	assert after_events([theirs], start, own).verdicts[key] == own  # nor does someone else's build take the job's


def test_a_client_that_names_a_container_comes_before_a_build():
	# docker run of an image by its ID, as a script does with what docker build -q printed, while someone builds
	key, image = ("docker", OLD_STEP), "sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09"
	c = after_events([client_of(10, "docker run %s" % image, True), client_of(20, "docker build .", False)])
	assert c.verdicts[key] == (True, "started by the job's 10 (docker run %s)" % image)
	c = after_events([client_of(10, "docker build .", True), client_of(20, "docker run %s" % image, False)])
	assert c.verdicts[key][0] is False


def test_a_container_whose_start_is_still_on_its_way_is_waited_for(machine):
	# Docker's events are followed; a container appears with no event yet: not counted, either way, for a look and 2 s.
	# Its event comes: the job's. Another never gets one: outside once that wait is over
	c = rig.Containers("job-1")
	c.live["docker"] = 1
	w = rig.Watch(job="job-1", containers=c)
	w.sample()
	machine[201] = fake(201, "busy", ctr=("docker", A), kinds={"desktop"})
	machine[301] = fake(301, "busy", ctr=("docker", B), kinds={"desktop"})
	users, load = w.sample()
	assert load.top == [] and w.desktops == {} and c.unsure(machine[201])
	c.inbox.append(rig.Sighting("start", ("docker", A), "a", "img", None,
		[rig.Client(100, 100, True, "run", ["img"], "docker run img")], []))
	machine[201].cpu += 1.0
	machine[301].cpu += 1.0
	users, load = w.sample()  # a look (1 s) later: A is the job's; B's event may still come (it waits GRACE, 2 s)
	assert c.verdicts[("docker", A)][0] is True and load.top == [] and w.desktops == {} and c.unsure(machine[301])
	machine[301].cpu += 1.0
	users, load = w.sample()
	assert [p.pid for _, _, p in load.top] == [301] and set(w.desktops) == {(301, 301)}
	assert c.verdicts[("docker", B)] == (False, "no docker or podman client was seen starting it")
	# A container there before the events were followed is outside at once
	c.before[("docker", C)] = ("db", "postgres")
	machine[401] = fake(401, "postgres", ctr=("docker", C))
	w.sample()
	assert c.verdicts[("docker", C)] == (False, "running since before the run")


def test_a_container_no_client_was_seen_making_is_the_jobs_when_its_processes_descend_from_the_job(machine):
	# Two detached podman runs ended before their events came: no client to go by. A's conmon is rig.py's child (rig.py
	# adopted it as the job's subreaper), and the container's processes are conmon's: the job's. B's conmon is init's
	# child: outside, once it has waited a look and 2 s for an event that might still name a client
	c = rig.Containers("job-1")
	c.live["podman"] = 1
	w = rig.Watch(job="job-1", containers=c)
	w.sample()
	me = os.getpid()
	for key in (("podman", A), ("podman", B)):
		c.inbox.append(rig.Sighting("start", key, "x", "img", None, [], []))
	machine.update({p.pid: p for p in (fake(200, "/usr/bin/conmon --api-version 1 -c " + A, ppid=me, ctr=("podman", A)),
		fake(201, "busy", ppid=200, ctr=("podman", A), kinds={"desktop"}),
		fake(300, "/usr/bin/conmon --api-version 1 -c " + B, ppid=1, ctr=("podman", B)),
		fake(301, "busy", ppid=300, ctr=("podman", B), kinds={"desktop"}))})
	users, load = w.sample()
	assert c.verdicts[("podman", A)] == (True, "its processes descend from the job's")
	assert ("podman", B) not in c.verdicts and c.unsure(machine[301]) and load.top == [] and w.desktops == {}
	for _ in range(2):
		machine[201].cpu += 1.0
		machine[301].cpu += 1.0
		users, load = w.sample()
	assert [p.pid for _, _, p in load.top] == [301] and set(w.desktops) == {(301, 301)}
	assert c.verdicts[("podman", B)] == (False, "no docker or podman client was seen starting it")
	assert [n.split(":")[1].strip() for n in c.take_notes()] == ["the job's, its processes descend from the job's",
		"outside the job, no docker or podman client was seen starting it"]


def test_a_container_decided_before_its_event_is_logged_by_its_name(machine):
	# A look decides two containers by their processes before any of their events came (Podman's came after the look on
	# GitHub's runners): each line waits for an event to name the container. A's comes; B's doesn't, and its line is
	# written anyway a look and 2 s later
	c = rig.Containers("job-1")
	c.live["podman"] = 1
	w = rig.Watch(job="job-1", containers=c)
	w.sample()
	me = os.getpid()
	machine.update({p.pid: p for p in (fake(200, "conmon -c " + A, ppid=me, ctr=("podman", A)),
		fake(300, "conmon -c " + B, ppid=me, ctr=("podman", B)))})
	w.sample()
	assert c.verdicts[("podman", A)][0] is True and c.verdicts[("podman", B)][0] is True and c.take_notes() == []
	c.inbox.append(rig.Sighting("create", ("podman", A), "web", "nginx", None,
		[rig.Client(100, 100, True, "run", ["--name", "web", "nginx"], "podman run --name web nginx")], []))
	w.sample()
	assert c.take_notes() == ["CONTAINER podman 07f8c2b4ec90 web (nginx): the job's, created by the job's 100 "
		"(podman run --name web nginx)"]
	w.sample()
	assert c.take_notes() == ["CONTAINER podman bbbbbbbbbbbb ? (?): the job's, its processes descend from the job's"]
	c.settle(("podman", C), False, "running as the run began")  # the run ends before an event or a look names it
	assert c.take_notes() == [] and c.take_notes(final=True) == ["CONTAINER podman cccccccccccc ? (?): outside the job, "
		"running as the run began"]


@pytest.mark.skipif(not sys.platform.startswith("linux") or not shutil.which("setsid"), reason="needs Linux")
def test_what_the_job_leaves_behind_descends_from_the_run_and_is_waited_for(tmp_path, rig_run):
	# The job starts a process in a session of its own, without the job's environment, and its parent ends at once
	# (setsid -f), as a podman run leaves its conmon behind. As the job's subreaper rig.py adopts it: it is rig.py's
	# child, not init's, so its busy core is the job's; once it ends, rig.py waits for it (no zombie is left)
	d = tmp_path
	(d / "orphan.sh").write_text("\n".join([
		"sleep 0.3",
		"cut -d' ' -f4 /proc/$$/stat > %s/ppid" % d,
		"timeout 1.5 sh -c 'while :; do :; done'"]))
	(d / "job.sh").write_text("\n".join([
		"echo $PPID > %s/rigpid" % d,
		"setsid -f env -i PATH=/usr/bin:/bin /bin/sh %s/orphan.sh" % d,
		"sleep 3",
		"ps -o stat= --ppid $PPID | grep -c Z > %s/zombies || true" % d]))
	r = rig_run("run", "tester", "left", "--", "bash", str(d / "job.sh"))
	log = rig_run.log("left")
	assert r.returncode == 0, r.stdout + r.stderr + log
	assert (d / "ppid").read_text().split() == (d / "rigpid").read_text().split(), log  # rig.py's child
	assert (d / "zombies").read_text().strip() == "0", log
	# A look above RIG_CPU from the runner itself (Runner.Worker or pytest at a core) logs a LOAD line that doesn't
	# count; the orphan's busy core, the job's, is never in one
	assert not load_naming(log, "while :") and last(log).startswith("RIG_CLEAN"), log


def test_status_knows_the_running_jobs_containers(tmp_path, monkeypatch):
	monkeypatch.setattr(rig, "ROOT", str(tmp_path))
	none = rig.Containers("job-0")  # a run with no container of its own writes nothing
	none.publishing = True
	none.publish()
	assert not os.path.exists(rig.published_path("job-0"))
	c = rig.Containers("job-1")
	c.publishing = True
	c.settle(("docker", A), True, "created by the job's 10 (docker run busybox)")
	c.settle(("docker", B), False, "running since before the run")
	c.publish()
	assert rig.Containers.published_by("job-1").verdicts == {("docker", A): (True, "the job's, as its rig.py found")}
	assert rig.Containers.published_by("job-2").verdicts == {}
	c.stop()
	assert not os.listdir(str(tmp_path / rig.CONTAINERS_DIR))


# Whole runs, with a real Docker daemon (or Podman): Linux only
IMAGE = "docker.io/library/ubuntu:24.04"
BUSY = "timeout 4 sh -c 'while :; do :; done'"  # a core for 4 s
DESK = "cp /bin/sleep /tmp/Xwayland && /tmp/Xwayland 3"  # a desktop's name, as a desktop image's Xwayland


def engine_works(engine):
	if not sys.platform.startswith("linux") or not shutil.which(engine):
		return False
	try:
		return subprocess.run([engine, "info"], capture_output=True, timeout=60).returncode == 0
	except (OSError, subprocess.SubprocessError):
		return False


ENGINES = [pytest.param(e, marks=pytest.mark.skipif(not engine_works(e), reason="needs Linux and %s that this user can run" % e))
	for e in ("docker", "podman")]


@pytest.fixture
def rig_run(tmp_path):
	# Load outside the job above 0.6 cores for 3 looks in a row, or half the run's, counts: a container's busy core
	# would, if it were outside; a runner's own moments of load would not
	env = dict(os.environ, RIG_ROOT=str(tmp_path / "root"), RIG_PERIOD="0.3", RIG_CPU="0.6", RIG_IO="100000",
		RIG_LOAD_LOOKS="3", RIG_LOAD_SHARE="0.5")
	for name in ("RIG_JOB", "RIG_TAG", "RIG_LOGDIR", "RIG_GPU", "RIG_WHOLE", "RIG_EXTRA"):
		env.pop(name, None)
	os.makedirs(env["RIG_ROOT"])

	class Run:
		def __init__(self):
			self.env = env

		def __call__(self, *args):
			return subprocess.run([sys.executable, RIG] + list(args), env=env, cwd=str(tmp_path), capture_output=True,
				text=True, timeout=180)

		def popen(self, *args):
			return subprocess.Popen([sys.executable, RIG] + list(args), env=env, cwd=str(tmp_path))

		def log(self, tag):
			return (tmp_path / (tag + ".rig.log")).read_text()
	return Run()


def pull(engine):
	r = subprocess.run([engine, "pull", "-q", IMAGE], capture_output=True, text=True, timeout=600)
	if r.returncode:
		pytest.skip("%s can't pull %s: %s" % (engine, IMAGE, r.stderr.strip()[-200:]))


@pytest.mark.parametrize("engine", ENGINES)
def test_a_container_the_job_starts_is_the_jobs(rig_run, tmp_path, engine):
	# The job runs a container in the foreground and one detached, each with a busy core, and a desktop's name in the
	# first: none of it is outside the job
	pull(engine)
	name = "rig-test-own-%d" % os.getpid()
	(tmp_path / "job.sh").write_text("\n".join([
		"set -e",
		"{e} run --rm --name {n}-a {i} sh -c \"({d}) & {b}; wait\"",
		"{e} run -d --name {n}-b {i} sh -c \"{b}\" >/dev/null",
		"sleep 4.5",
		"{e} rm -f {n}-b >/dev/null"]).format(e=engine, n=name, i=IMAGE, d=DESK, b=BUSY))
	try:
		r = rig_run("run", "tester", "own", "--", "bash", str(tmp_path / "job.sh"))
		log = rig_run.log("own")
		assert r.returncode == 0, r.stdout + r.stderr
		lines = log.splitlines()
		assert any(l.split(" ", 1)[1].startswith("containers: ") and "%s's" % engine in l for l in lines), log
		ours = [l for l in lines if " CONTAINER %s " % engine in l and name in l]
		assert len(ours) >= 2 and all(": the job's, " in l for l in ours), log
		assert "DESKTOP" not in log and "[%s container" % engine not in log, log  # no desktop sighting, no load of theirs
		assert last(log).startswith("RIG_CLEAN"), log
	finally:
		subprocess.run([engine, "rm", "-f", name + "-a", name + "-b"], capture_output=True)


@pytest.mark.parametrize("engine", ENGINES)
def test_a_container_someone_else_starts_during_the_run_is_outside(rig_run, tmp_path, engine):
	pull(engine)
	name = "rig-test-theirs-%d" % os.getpid()
	started = tmp_path / "started"
	run = rig_run.popen("run", "tester", "theirs", "--", "bash", "-c", "touch %s; sleep 9" % started)
	try:
		# once the job runs (not while rig.py still waits for a quiet machine), a container is started outside it,
		# with a busy core and a desktop's name
		for _ in range(600):
			if started.exists() or run.poll() is not None:
				break
			time.sleep(0.1)
		assert started.exists(), "the job didn't start"
		time.sleep(1.0)
		# 6 s, not BUSY's and DESK's 4 and 3: a podman run's client can end before its event comes, and then rig.py
		# waits a look and 2 s for its processes to show whose it is
		long = "(%s) & %s; wait" % (DESK.replace("Xwayland 3", "Xwayland 6"), BUSY.replace("timeout 4", "timeout 6"))
		subprocess.run([engine, "run", "-d", "--rm", "--name", name, IMAGE, "sh", "-c", long],
			check=True, capture_output=True, timeout=120)
		assert run.wait(60) == 0
		log = rig_run.log("theirs")
		assert "CONTAINER %s " % engine in log and "outside the job, " in log, log
		assert "DESKTOP started" in log and "[%s container" % engine in log, log
		assert last(log).startswith("RIG_CONTAMINATED"), log
	finally:
		subprocess.run([engine, "rm", "-f", name], capture_output=True)


@pytest.mark.skipif(not engine_works("docker"), reason="needs Linux and docker that this user can run")
@pytest.mark.parametrize("builder", ["default", "old"])
def test_a_docker_build_the_job_runs_is_the_jobs(rig_run, tmp_path, builder):
	# BuildKit runs each RUN step in a cgroup of its own, under no container: the job's while the job's client builds.
	# The old builder (all there is without docker's buildx plugin) runs it in a container that no client names
	pull("docker")
	if builder == "old":
		rig_run.env["DOCKER_BUILDKIT"] = "0"
	ctx = tmp_path / "ctx"
	ctx.mkdir()
	(ctx / "Dockerfile").write_text("FROM %s\nRUN %s || true\n" % (IMAGE, BUSY))
	tag = "rig-test-build:%d" % os.getpid()
	try:
		r = rig_run("run", "tester", "build", "--", "docker", "build", "--no-cache", "-q", "-t", tag, str(ctx))
		log = rig_run.log("build")
		assert r.returncode == 0, r.stdout + r.stderr + log
		# Not the build step's busy core, nor the engine working for it, in any LOAD line (one from the runner itself
		# can come, and doesn't count)
		assert not load_naming(log, "while :", "[docker build step]", "[container engine]"), log
		assert last(log).startswith("RIG_CLEAN"), log
		if builder == "old":
			assert re.search(r" CONTAINER docker \w+ \w+ \(sha256:\w+\): the job's, created by the job's \d+ \(docker build ", log), log
	finally:
		subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)


@pytest.mark.skipif(not engine_works("docker"), reason="needs Linux and docker that this user can run")
def test_someone_elses_old_build_during_the_run_is_outside(rig_run, tmp_path):
	pull("docker")
	ctx = tmp_path / "ctx"
	ctx.mkdir()
	(ctx / "Dockerfile").write_text("FROM %s\nRUN %s || true\n" % (IMAGE, BUSY))
	tag, started = "rig-test-their-build:%d" % os.getpid(), tmp_path / "started"
	run = rig_run.popen("run", "tester", "theirs", "--", "bash", "-c", "touch %s; sleep 7" % started)
	try:
		for _ in range(600):
			if started.exists() or run.poll() is not None:
				break
			time.sleep(0.1)
		assert started.exists(), "the job didn't start"
		subprocess.run(["docker", "build", "--no-cache", "-q", "-t", tag, str(ctx)], check=True, capture_output=True,
			timeout=120, env=dict(os.environ, DOCKER_BUILDKIT="0"))
		assert run.wait(60) == 0
		log = rig_run.log("theirs")
		assert re.search(r" CONTAINER docker .*: outside the job, created by \d+ \(docker build ", log), log
		assert load_naming(log, "[docker container"), log
		assert last(log).startswith("RIG_CONTAMINATED"), log
	finally:
		run.wait(60)
		subprocess.run(["docker", "rmi", "-f", tag], capture_output=True)


def ended(pid):
	# whether a process has ended (gone, or a zombie no one has waited for yet)
	try:
		with open("/proc/%d/stat" % pid) as f:
			return f.read().rsplit(")", 1)[1].split()[0] == "Z"
	except OSError:
		return True


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="needs Linux")
def test_rig_pys_podman_events_ends_with_it_however_it_ends(tmp_path, rig_run):
	# rig.py follows podman's events with a podman events of its own for the whole run. Killed (SIGKILL, the OOM
	# killer), rig.py can't end it; it must end with rig.py all the same, or it runs on for good and the next runs count
	# its CPU as load outside their job (on GitHub's runners, 0.6 cores at a time, after test_rig.py's killed rig.py).
	# A podman stands in for Podman's: its events take a busy core (at most 20 s, should it outlive the test)
	d = tmp_path
	(d / "bin").mkdir()
	(d / "bin" / "podman").write_text("\n".join([
		"#!/bin/sh",
		'case "$1" in',
		"events) echo $$ >> %s/events; exec timeout 20 sh -c 'while :; do :; done' ;;" % d,
		"ps) echo '[]' ;;",
		"*) exit 1 ;;",
		"esac", ""]))
	os.chmod(str(d / "bin" / "podman"), 0o755)
	rig_run.env["PATH"] = "%s:%s" % (d / "bin", rig_run.env.get("PATH", "/usr/bin:/bin"))
	started = d / "started"
	r = rig_run.popen("run", "tester", "killed", "--", "sh", "-c", "touch %s; sleep 2" % started)
	t = time.monotonic() + 60
	while not started.exists() and r.poll() is None and time.monotonic() < t:
		time.sleep(0.05)
	assert started.exists(), "the job didn't start"
	helper = int((d / "events").read_text().split()[0])
	assert not ended(helper)
	r.kill()
	r.wait()
	t = time.monotonic() + 5
	while not ended(helper) and time.monotonic() < t:
		time.sleep(0.05)
	assert ended(helper), "the killed rig.py's podman events runs on"
	# The next run (once the killed one's job has ended) has its own podman events, whose busy core is rig.py's: no
	# LOAD line names a podman's, its own or the killed run's
	r2 = rig_run("run", "tester", "next", "--", "sleep", "2")
	log = rig_run.log("next")
	assert r2.returncode == 0, r2.stdout + r2.stderr + log
	assert "podman's (podman events)" in log, log
	assert not load_naming(log, "while :") and last(log).startswith("RIG_CLEAN"), log
