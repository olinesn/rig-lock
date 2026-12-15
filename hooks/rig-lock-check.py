#!/usr/bin/python3 -I
"""
PreToolUse hook (Bash) for this MacBook: a heavy run must go through a rig lock, this Mac's or the lab machine's
it runs on.

Several Claude sessions share this Mac and the lab machines; SpikeGLX, DAS, Bonsai/Wine tests, test suites,
benchmarks, builds and inference run at the same time spoil each other's timings and results (rule: ~/.claude/CLAUDE.md,
"This MacBook: one test run at a time"). When a Bash command starts such a run outside the lock, this hook stops it
(MODE "deny") and tells the session how to run it under the lock, or how to say it may run outside it:
`# rig: skip <why>` anywhere in the command. MODE "warn" lets the command run and only tells the session.

The marker does not excuse a LUC3D test: every LUC3D test on this Mac goes through the lock, however small (a test
script handed to node, bun or deno under a LUC3D checkout's tests/ or scripts/bench/, a headed run through its
scripts/browser-lock.mjs unless that takes the rig itself, or its validate_slp_sleap_compat.py). A LUC3D
checkout is a folder whose git remote is talmolab/luc3d or olinesn/luc3d, or that has its layout (index.html, pose/,
ui/, tests/e2e/), worktrees included; the hook finds it from the script's path, after the command's cd. LUC3D's
server.py on its own is not a test.

On this Mac it looks at what each command of the line runs: the program (after wrappers such as env, time, nohup,
timeout, uv run), a script handed to an interpreter (bash x.sh, python x.py, node x.mjs), and python -m modules; the
lock is `~/sleap-bench/rig.sh run ... -- <command>`.

On a lab machine with its own rig lock (RIG_HOSTS: the EVO-X2, Jetson, vm-oline, ChronicRecord, DoublePoke, and the
hosts in ~/.claude/hooks/rig-hosts.txt; not a Slurm cluster, whose jobs Slurm queues) it looks at:
  - ssh <host> <command>: the command, a script it starts that this session has a copy of (its scratchpad, a heredoc
    in the same command, a file the same command copies), and a script fed to ssh's input;
  - scp/rsync of a runner script (.ps1 .sh .bash .bat .cmd) to the host: what the script runs, and the scripts it
    starts, as above.
Such a run is under the lock when the text names it: rig_guard (the first line of a script that takes the lock by
itself), rig.py, rig.sh, rig_desktop (which runs a script at a Windows PC's desktop under rig.py run), vm-oline's
gpu_submit/gpu_hold. A comment line does not count.

On the Windows lab PCs (WIN_HOSTS: ChronicRecord, DoublePoke, vm-oline, and the hosts rig-hosts.txt marks `win`) rig.py counts any python.exe outside a job as
GPU use, so an ssh command there that runs python at all (python, python.exe, py, a venv's python or $Py /
$env:RIG_PYTHON: with -c, -m, a script or its input) is refused unless it runs inside a rig job: a script whose code
dot-sources rig_guard.ps1 (or a script that starts one), `rig.py run`/`hold`, rig_desktop.ps1, vm-oline's gpu_submit/gpu_hold. Naming only `rig.py status` does not
excuse it; `rig.py status` itself, `python --version`, `py -0` and PowerShell probes stay allowed.

The lab machines' other names stay out of the repository this hook lives in: ~/.claude/hooks/rig-hosts.txt (HOSTS_FILE)
lists them, one ~/.ssh/config host name per line, with `win` after a Windows lab PC's; # starts a comment. Without
that file only the hosts named here are judged.

Without ~/sleap-bench/rig.py, or off macOS, it does nothing. It fails open: any error lets the command run.
Test: /usr/bin/python3 ~/.claude/hooks/rig-lock-check.py --self-test
"""

import fnmatch, json, os, re, shlex, sys

MODE = "deny"  # or "warn"
RIG = os.path.expanduser(os.environ.get("RIG_ROOT", "~/sleap-bench"))
SKIP = re.compile(r"#\s*rig:\s*skip\b", re.I)

# Programs that are heavy by themselves (file name, lower case)
PROGRAMS = ["wine", "wine64", "wine64-preloader", "winebuild", "winegcc", "wineg++", "winetricks", "*spikeglx*",
	"open-ephys*", "bonsai*", "kilosort*", "make", "gmake", "cmake", "ninja", "xcodebuild", "qmake", "cargo",
	"pytest", "py.test", "playwright"]
# Scripts handed to an interpreter that are heavy by their name
SCRIPTS = ["run-e2e-tests.mjs", "run-unit-tests.mjs", "run-mjs-tests.mjs", "_bench-*", "_diag-*", "_real-*",
	"*bench*", "*spikeglx*", "*bonsai*", "*wine*", "das*check*", "*kilosort*", "*moseq*", "*kpms*", "train*.py",
	"*build*.sh", "*simbench*", "validate_slp_sleap_compat.py", "predict*.py", "*infer*.py", "track*.py", "eval*.py",
	"track*.mjs", "triangulat*.mjs", "sleap_explain*.py", "sleap_backward*.py", "sleap_negatives*.py"]
# python -m modules
MODULES = ["pytest", "kilosort*", "das", "das.*", "keypoint_moseq*", "sleap_nn*", "sleap.*", "unittest"]
# A command whose program is one of these runs elsewhere, or is light: never heavy here
ELSEWHERE = {"ssh", "scp", "rsync", "mosh", "sftp", "git", "gh", "cat", "less", "head", "tail", "ls", "grep", "rg",
	"find", "echo", "printf", "open", "osascript", "kill", "pkill", "pgrep", "ps", "top", "du", "df", "file", "which",
	"tee", "sed", "awk", "jq", "wc", "sort", "diff", "cp", "mv", "rm", "mkdir", "touch", "chmod", "ln", "tar", "zip",
	"unzip", "curl", "wget", "otool", "codesign", "lipo", "nm", "strings", "xattr", "wineserver"}
WRAPPERS = {"time", "nohup", "nice", "caffeinate", "exec", "command", "stdbuf", "arch", "env", "sudo", "xcrun"}
SHELLS = {"bash", "sh", "zsh", "dash"}
OPERATORS = {";", "&&", "||", "|", "&", "|&", ";;", "(", ")", "{", "}", "\n"}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# The lab machines with a rig lock of their own (~/.ssh/config names; their other names and HostNames are added from
# it), as far as the repository names them; HOSTS_FILE adds the rest. A Slurm cluster is not one: Slurm queues its jobs.
RIG_HOSTS = {"evo-x2", "jetson", "jetson-orin", "vm-oline", "chronicrecord", "doublepoke"}
# The Windows lab PCs, whose rig.py counts any python.exe outside a job as GPU use: no python there outside a job
WIN_HOSTS = {"chronicrecord", "doublepoke", "vm-oline"}
# This Mac's other lab machines: one host name per line, `win` after a Windows lab PC's, # comments
HOSTS_FILE = os.path.expanduser("~/.claude/hooks/rig-hosts.txt")
# Text that puts a run on a lab machine under its lock
GUARD = re.compile(r"rig_guard|rig\.py|rig\.sh|rig_hold|rig_desktop|gpu_submit|gpu_hold", re.I)
# ... as a job (for python on a Windows lab PC, `rig.py status` is not enough)
JOB = re.compile(r"rig_guard|rig\.(?:py|sh)\b[^\n;&|]*?\s(?:run|hold)\b|rig_hold|rig_desktop|gpu_submit|gpu_hold", re.I)
PYTHON = re.compile(r"^(?:python[\d.]*w?|pyw?)$")
RUNNERS = (".ps1", ".sh", ".bash", ".bat", ".cmd")
SCRIPT_REF = re.compile(r"[\w.-]+\.(?:ps1|sh|bash|bat|cmd)\b", re.I)
# Programs that are heavy on a lab machine (on this Mac they are not judged)
REMOTE_PROGRAMS = ["ffmpeg", "campy-acquire", "campy-live", "campy-infer", "campy-bench", "torchrun", "msbuild",
	"deeplabcut"]
# A piece of a line whose program is one of these only reads, copies, waits or stops: never heavy
READONLY = {"type", "dir", "findstr", "find", "grep", "egrep", "rg", "cat", "more", "less", "tail", "head", "ls", "echo",
	"write-host", "write-output", "where", "which", "tasklist", "get-content", "gc", "select-string", "sls", "test-path",
	"get-childitem", "gci", "get-item", "gi", "get-itemproperty", "get-process", "gps", "ps", "wc", "stat", "del",
	"erase", "rm", "rmdir", "rd", "remove-item", "ri", "move", "move-item", "mv", "copy", "copy-item", "cp", "robocopy",
	"xcopy", "mkdir", "md", "new-item", "ni", "attrib", "icacls", "tar", "7z", "nvidia-smi", "sha256sum", "shasum",
	"certutil", "get-filehash", "out-file", "add-content", "set-content", "rename-item", "ren", "cd", "set-location",
	"sl", "pushd", "popd", "net", "whoami", "hostname", "quser", "query", "sleep", "start-sleep", "kill", "taskkill",
	"stop-process", "pkill", "pgrep", "du", "df", "file", "sed", "awk", "jq", "sort", "uniq", "cut", "diff", "curl",
	"wget", "ssh", "scp", "rsync", "wineserver", "git", "gh", "printf", "get-date", "date", "exit", "return",
	"get-scheduledtask", "get-ciminstance", "get-wmiobject", "systeminfo", "ver", "uptime", "free", "lsof", "htop", "top"}

def name_of(token):
	return re.split(r"[\\/]", token)[-1].lower()

def base_of(token):
	return re.split(r"[\\/]", token)[-1]

def matches(token, patterns):
	n = re.sub(r"\.exe$", "", name_of(token))
	return next((p for p in patterns if fnmatch.fnmatchcase(n, p)), None)

def tokens_of(command):
	"""shlex tokens with the shell's operators, a line end among them, as tokens of their own; None if it can't be
	split (odd quoting): then only its first line is looked at."""
	# a backslash-newline joins lines; each line end is doubled, because a comment swallows the first
	command = command.replace("\\\n", " ").replace("\n", "\n\n")
	try:
		lex = shlex.shlex(command, posix=True, punctuation_chars=";&|()\n")
		lex.whitespace = " \t\r"
		lex.whitespace_split = True
		lex.commenters = "#"
		return list(lex)
	except ValueError:
		return None

def simple_commands(tokens):
	cmd = []
	for t in tokens:
		if t in OPERATORS or set(t) <= set(";&|()\n"):
			if cmd:
				yield cmd
			cmd = []
		else:
			cmd.append(t)
	if cmd:
		yield cmd

HEREDOC = re.compile(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_][\w.-]*)\1")

def split_heredocs(command):
	"""The command without its heredoc bodies, and the bodies: [{target: file it is written to or None, body,
	ssh: fed to an ssh}]."""
	lines, out, docs, i = command.split("\n"), [], [], 0
	while i < len(lines):
		line = lines[i]
		out.append(line)
		i += 1
		m = HEREDOC.search(line)
		if not m or line[max(0, m.start() - 1):m.start()] == "<" or len(split_pieces(line[:m.start()] + "|x")[-1]) != 1:
			continue  # none, a here-string, or inside quotes
		word, body = m.group(2), []
		while i < len(lines) and lines[i].strip() != word:
			body.append(lines[i])
			i += 1
		i += 1
		before = line[:m.start()]
		t = (re.search(r">\s*(['\"]?)([^\s'\";&|<>]+)\1\s*$", before)
			or re.search(r"\btee\s+(?:-a\s+)?(['\"]?)([^\s'\";&|<>]+)\1\s*$", before))
		docs.append({"target": t.group(2) if t else None, "body": "\n".join(body),
			"ssh": bool(re.search(r"(?:^|[\s;&|()'\"])ssh(?:\s|$)", before))})
	return "\n".join(out), docs

class Ctx:
	"""What a command line knows while it is read: its folder, shell variables, heredocs, where copies of scripts
	may be found."""
	def __init__(self, cwd=None, search=(), docs=()):
		self.cwd = cwd or os.getcwd()
		self.search = [d for d in search if d and os.path.isdir(d)]
		self.docs = list(docs)
		self.vars = {}
		self._index = None

	def expand(self, token):
		"""A path token with $VAR and ~ expanded, or None if a variable is unknown."""
		def var(m):
			v = m.group(1) or m.group(2)
			if v in self.vars:
				return self.vars[v]
			if v in os.environ:
				return os.environ[v]
			raise KeyError(v)
		try:
			s = re.sub(r"\$\{(\w+)\}|\$(\w+)", var, token)
		except KeyError:
			return None
		return os.path.expanduser(s)

	def index(self):
		if self._index is None:
			self._index, n = {}, 0
			for root in self.search:
				for d, subs, files in os.walk(root):
					subs[:] = [s for s in subs if s not in (".git", "node_modules", "__pycache__")]
					for f in files:
						n += 1
						if f.lower().endswith(RUNNERS):
							self._index.setdefault(f.lower(), []).append(os.path.join(d, f))
					if n > 20000:
						break
		return self._index

	def content_of(self, ref):
		"""The text of a script named by a path or a file name, from a heredoc of this command, the path itself, or a
		copy in a search folder; None if there is none."""
		base = base_of(ref).lower()
		for d in self.docs:
			if d["target"] and base_of(d["target"]).lower() == base:
				return d["body"]
		p = self.expand(ref)
		if p and not re.match(r"^[A-Za-z]:", p):
			full = p if os.path.isabs(p) else os.path.join(self.cwd, p)
			if os.path.isfile(full):
				return read(full)
		for f in self.index().get(base, []):
			return read(f)
		return None

def read(path):
	try:
		if os.path.getsize(path) > 2 << 20:
			return None
		with open(path, encoding="utf-8", errors="replace") as f:
			return f.read()
	except OSError:
		return None

def is_python(prog):
	"""python, python3.11, pythonw, py (all .exe too, any folder), or a PowerShell variable for one ($Py,
	$env:RIG_PYTHON)."""
	v = re.match(r"^\$\{?(?:env:)?(\w+)\}?$", prog)  # a bare variable, not "$HOME\x\campy.exe"
	if v:
		return bool(re.search(r"(?i)python|^py(?:\d|exe|_|$)|(?:^|_)py$", v.group(1)))
	return not prog.startswith("$") and bool(PYTHON.match(re.sub(r"\.exe$", "", name_of(prog))))

def python_runs(prog, args):
	"""Whether a python on a Windows lab PC runs code: anything but rig.py (the lock's own command) and py's listing."""
	if name_of(prog).startswith("py") and not name_of(prog).startswith("python") and args[:1] in (["-0"], ["-0p"],
			["--list"], ["--list-paths"]):
		return False
	for a in args:
		if a in ("-c", "-m", "-"):
			return True
		if not a.startswith("-"):
			return name_of(a) != "rig.py"
	return not prog.startswith("$")  # no script: it reads one from its input (a bare $Py only prints its value)

def program_at(cmd):
	"""The index of a simple command's program, after leading VAR=value and wrappers with their options; None if
	there is none, or it is a lookup (command -v x)."""
	i = 0
	while i < len(cmd):
		t = cmd[i]
		if ASSIGN.match(t):
			i += 1
		elif name_of(t) == "command" and i + 1 < len(cmd) and cmd[i + 1] in ("-v", "-V"):
			return None  # command -v x: a lookup
		elif name_of(t) in WRAPPERS:
			i += 1
			while i < len(cmd) and (cmd[i].startswith("-") or ASSIGN.match(cmd[i])):
				i += 1
		elif name_of(t) == "timeout":
			i += 1
			while i < len(cmd) and (cmd[i].startswith("-") or re.match(r"^\d", cmd[i])):
				i += 1
		elif name_of(t) == "uv" and i + 1 < len(cmd) and cmd[i + 1] == "run":
			i += 2
			while i < len(cmd) and cmd[i].startswith("-"):
				i += 2 if cmd[i] in ("--with", "--python", "-p", "--project", "--directory", "--env-file", "--group",
					"--extra", "--index", "--from") else 1
		else:
			break
	return i if i < len(cmd) else None

def heavy(cmd, depth=0, remote=False, win=None):
	"""What makes one simple command (a token list) a heavy run on this Mac (remote: on a lab machine), or None.
	win: on a Windows lab PC ("win"), where any python counts; "py": judge only that (the text names the lock)."""
	i = program_at(cmd)
	if i is None:
		return None
	prog, args = cmd[i], cmd[i + 1:]
	n = re.sub(r"\.exe$", "", name_of(prog))
	if n in ELSEWHERE or any(a in ("--version", "-version", "--help", "-V", "/?") for a in args[:2]):
		return None
	if n == "start-process" and depth < 3:  # PowerShell: Start-Process -FilePath node -ArgumentList "x.mjs"
		fp, al, k, pos = None, "", 0, []
		while k < len(args):
			a = args[k].lower()
			if a in ("-filepath", "-file") and k + 1 < len(args):
				fp, k = args[k + 1], k + 2
			elif a in ("-argumentlist", "-args") and k + 1 < len(args):
				al, k = args[k + 1], k + 2
			elif a.startswith("-"):
				k += 2 if a in ("-workingdirectory", "-redirectstandardoutput", "-redirectstandarderror",
					"-windowstyle", "-verb", "-redirectstandardinput") else 1
			else:
				pos.append(args[k])
				k += 1
		fp = fp or (pos[0] if pos else None)
		al = al or (" ".join(pos[1:]) if len(pos) > 1 else "")
		return heavy([fp] + al.replace(",", " ").split(), depth + 1, remote, win) if fp else None
	if win and is_python(prog) and python_runs(prog, args):
		return "%s on a Windows lab PC outside a rig job" % base_of(prog)
	if win == "py":
		return None
	if remote:
		p = matches(prog, REMOTE_PROGRAMS)
		if p == "ffmpeg" and (any(a in ("-h", "-encoders", "-decoders", "-codecs", "-hwaccels", "-formats", "-filters",
				"-buildconf", "-protocols", "-pix_fmts") for a in args) or re.search(r"-(?:frames:v|vframes)\s+1\b|"
				r"-i\s+\S+\.(?:png|jpe?g|xpm|bmp|gif|tiff?)\b", " ".join(args), re.I)
				or (args and "%" not in args[-1] and re.search(r"\.(?:png|jpe?g|bmp|gif|tiff?)$", args[-1], re.I))):
			p = None  # a listing, or one picture
		if p:
			return "the program %s" % n
		if n == "accelerate" and args[:1] == ["launch"]:
			return "accelerate launch"
	if (n.endswith("rig.sh") or n == "rig.py") or (n.startswith("python") and args[:1] and name_of(args[0]) == "rig.py"):
		return None  # the rig lock itself: run/hold hold the rig for what follows; status/break are light
	p = matches(prog, PROGRAMS)
	if p in ("make", "gmake", "cmake", "ninja", "qmake") and any(a in ("-v", "-query", "-E", "--system-information")
			for a in args[:2]):
		p = None  # a version, a query, cmake's file commands
	if p:
		return "the program %s" % name_of(prog)
	if n in ("npm", "yarn", "pnpm", "bun") and any(a in ("test", "build", "e2e") or a.startswith(("test:", "build:")) for a in args[:3]):
		return "%s %s" % (n, " ".join(args[:2]))
	if n == "das" and args[:1] and args[0] in ("train", "predict", "tune", "check"):
		return "das %s" % args[0]
	if n in ("sleap-nn", "sleap-train", "sleap-track", "sleap-nn-train", "sleap-nn-track") and (n != "sleap-nn" or (
			args[:1] and args[0] in ("train", "track", "predict", "eval", "evaluate", "export", "benchmark"))):
		return "%s %s" % (n, args[0] if args else "")
	# a container or VM on this Mac (Docker Desktop, OrbStack, Lima, UTM, Multipass, QEMU)
	if fnmatch.fnmatchcase(n, "qemu-system-*"):
		return "the program %s" % n
	vm = {"docker": ("run", "build", "compose", "buildx", "exec"), "podman": ("run", "build", "compose", "exec"),
		"orb": ("run", "create", "start"), "orbctl": ("run", "create", "start"), "limactl": ("start", "shell", "create"),
		"utmctl": ("start",), "multipass": ("launch", "exec", "start", "shell"), "colima": ("start",)}
	if n in vm and args[:1] and args[0] in vm[n]:
		return "%s %s" % (n, args[0])
	if n == "dotnet" and args[:1] and args[0] in ("build", "test", "run", "publish"):
		return "dotnet %s" % args[0]
	if (n in SHELLS or n.startswith("python") or n in ("node", "deno", "bun", "npx", "ruby", "perl", "osascript", "dotnet")
			or (remote and prog.startswith("$"))):  # PowerShell: & $Py script.py
		j = 0
		while j < len(args):
			a = args[j]
			if n in SHELLS and re.match(r"^-[a-z]*c[a-z]*$", a) and j + 1 < len(args) and depth < 3:  # -c, -lc
				for sub in simple_commands(tokens_of(args[j + 1]) or [args[j + 1].split("\n")[0]]):
					why = heavy(sub if isinstance(sub, list) else sub.split(), depth + 1, remote)
					if why:
						return why
				return None
			if a in ("-c", "-e", "--eval", "-p") and not n in SHELLS:
				return None  # inline code: not judged
			if a == "-m" and n.startswith("python") and j + 1 < len(args):
				m = next((pat for pat in MODULES if fnmatch.fnmatchcase(args[j + 1].lower(), pat)), None)
				return "python -m %s" % args[j + 1] if m else None
			if n == "npx" and not a.startswith("-"):
				return "npx %s" % a if matches(a, PROGRAMS) else None
			if a.startswith("-"):
				j += 1
				continue
			s = matches(a, SCRIPTS)
			# any test script run with node (LUCID's tests/*.mjs, tests/e2e/*.mjs, its runners): every LUCID test on
			# this Mac takes the lock, at the user's request
			if s or (re.search(r"(^|[\\/])tests[\\/]", a) and a.endswith((".mjs", ".js", ".cjs"))):
				return "the script %s" % name_of(a)
			return None
	if prog.startswith(("./", "/", "~")) or prog.endswith((".sh", ".command")):
		s = matches(prog, SCRIPTS)
		if s:
			return "the script %s" % name_of(prog)
	return None

# --- LUC3D tests: the marker does not excuse them ---------------------------------------------------------------
# Every LUC3D (LUCID) test on this Mac goes through the rig lock, however small (~/.claude/CLAUDE.md: "All LUCID (LUC3D)
# testing"), so `# rig: skip` does not let one run outside it. A LUC3D checkout is a folder whose git remote is
# talmolab/luc3d or olinesn/luc3d, or that has its layout (index.html, pose/, ui/, tests/e2e/); its worktrees count.
LUC3D_REMOTE = re.compile(r"(?im)^\s*url\s*=\s*\S*[:/](?:talmolab|olinesn)/luc3d(?:\.git)?/?\s*$")
LUC3D_SCRIPTS = ["validate_slp_sleap_compat.py"]  # the SLEAP compatibility check (scripts/)

def git_config_of(top):
	"""The text of the git config for the checkout at top (a worktree's .git file leads to its main repository's)."""
	g = os.path.join(top, ".git")
	if os.path.isfile(g):
		m = re.match(r"gitdir:\s*(.+)", read(g) or "")
		if not m:
			return ""
		g = m.group(1).strip()
		g = g if os.path.isabs(g) else os.path.join(top, g)
		common = (read(os.path.join(g, "commondir")) or "").strip()
		if common:
			g = common if os.path.isabs(common) else os.path.join(g, common)
	return read(os.path.join(g, "config")) or ""

def luc3d_root(path):
	"""The LUC3D checkout path is in (its top folder), or None."""
	d = os.path.abspath(path)
	while True:
		if (os.path.isfile(os.path.join(d, "index.html")) and os.path.isdir(os.path.join(d, "pose"))
				and os.path.isdir(os.path.join(d, "ui")) and os.path.isdir(os.path.join(d, "tests", "e2e"))):
			return d
		if os.path.exists(os.path.join(d, ".git")):
			return d if LUC3D_REMOTE.search(git_config_of(d)) else None  # the top of some other repository
		up = os.path.dirname(d)
		if up == d:
			return None
		d = up

def luc3d_test(cmd, ctx, depth=0):
	"""What makes a simple command a LUC3D test run outside the rig lock, or None: a script handed to node, bun or
	deno under a LUC3D checkout's tests/ or scripts/bench/ (browser benches), a headed run through its
	scripts/browser-lock.mjs (unless that takes the rig itself), or its SLEAP compatibility check."""
	i = program_at(cmd)
	if i is None:
		return None
	prog, args = cmd[i], cmd[i + 1:]
	n = name_of(prog)
	if n.endswith("rig.sh") or n == "rig.py" or (n.startswith("python") and args[:1] and name_of(args[0]) == "rig.py"):
		return None  # inside the lock
	if n in SHELLS and depth < 3:
		for j, a in enumerate(args[:-1]):
			if re.match(r"^-[a-z]*c[a-z]*$", a):
				return luc3d_line(tokens_of(args[j + 1]) or [], Ctx(cwd=ctx.cwd), depth + 1)
		return None
	if not (n in ("node", "bun", "deno") or n.startswith("python")):
		return None
	if any(a in ("-c", "--check", "-e", "--eval", "-p", "--print", "-m") for a in args):
		return None  # a syntax check, inline code or a module: not a test script run
	script = next((a for a in args if not a.startswith("-") and a != "run"), None)  # deno run x.mjs
	if not script or (n.startswith("python") and not matches(script, LUC3D_SCRIPTS)):
		return None
	p = ctx.expand(script)
	if not p:
		return None
	p = os.path.normpath(p if os.path.isabs(p) else os.path.join(ctx.cwd, p))
	root = luc3d_root(os.path.dirname(p))
	if not root:
		return None
	rel = os.path.relpath(p, root).replace(os.sep, "/")
	if n.startswith("python") or (rel.startswith(("tests/", "scripts/bench/")) and rel.endswith((".mjs", ".js", ".cjs"))):
		return "a LUC3D test (%s in %s)" % (rel, root)
	if rel == "scripts/browser-lock.mjs" and "--" in args and not GUARD.search(code_of(read(p) or "")):
		# a headed run: the browser lock goes inside the rig lock, unless this browser-lock.mjs takes the rig itself
		after = args[args.index("--") + 1:]
		return "a LUC3D test (a headed run, %s, through scripts/browser-lock.mjs in %s)" % (" ".join(after[:2]), root)
	return None

def luc3d_line(tokens, ctx, depth=0):
	"""luc3d_test for each simple command of a line, following cd and variables as check does."""
	for cmd in simple_commands(tokens):
		if note_vars_or_cd(cmd, ctx):
			continue
		why = luc3d_test(cmd, ctx, depth)
		if why:
			return why
	return None

def note_vars_or_cd(cmd, ctx):
	"""Record what a simple command that only sets variables or changes folder does to ctx; True if it is one."""
	if all(ASSIGN.match(t) for t in cmd) or (cmd[0] == "export" and all(ASSIGN.match(t) for t in cmd[1:])):
		for t in cmd:
			if ASSIGN.match(t):
				k, v = t.split("=", 1)
				e = ctx.expand(v)
				if e is not None:
					ctx.vars[k] = e
		return True
	if cmd[0] in ("cd", "pushd") and len(cmd) > 1:
		d = ctx.expand(cmd[1])
		if d:
			ctx.cwd = d if os.path.isabs(d) else os.path.join(ctx.cwd, d)
		return True
	return False

# --- runs on the lab machines ------------------------------------------------------------------------------------

def local_hosts(path=None):
	"""(lab machines, the Windows ones among them) that path (HOSTS_FILE) lists; none if it is missing."""
	rig, win = set(), set()
	try:
		with open(path or HOSTS_FILE, encoding="utf-8", errors="replace") as f:
			for line in f:
				w = line.split("#", 1)[0].lower().split()
				if w:
					rig.add(w[0])
					if "win" in w[1:]:
						win.add(w[0])
	except OSError:
		pass
	return rig, win

def rig_hosts(base=RIG_HOSTS):
	"""base with the other names and HostNames ~/.ssh/config gives its hosts."""
	hosts = set(base)
	try:
		with open(os.path.expanduser("~/.ssh/config"), encoding="utf-8", errors="replace") as f:
			mine = False
			for line in f:
				w = line.split()
				if len(w) >= 2 and w[0].lower() == "host":
					names = {x.lower() for x in w[1:]}
					mine = bool(names & base)
					if mine:
						hosts |= names
				elif mine and len(w) >= 2 and w[0].lower() == "hostname":
					hosts.add(w[1].lower())
	except OSError:
		pass
	return hosts

def first_word(piece):
	t = piece.split(None, 1)[0].strip("\"'&.()")
	n = re.split(r"[\\/]", t)[-1].lower()
	return n[:-4] if n.endswith(".exe") else n

def code_of(text):
	"""A script's text without its comment lines."""
	text = re.sub(r"<#.*?#>", "", text, flags=re.S)
	return "\n".join(l for l in text.split("\n") if not re.match(r"\s*(#|::|rem\b)", l, re.I))

def split_pieces(line):
	"""A line cut at ; & | outside quotes (sh, cmd and PowerShell alike)."""
	pieces, cur, q, i = [], [], None, 0
	while i < len(line):
		ch = line[i]
		if q:
			cur.append(ch)
			if ch == "\\" and q == '"' and i + 1 < len(line):
				cur.append(line[i + 1])
				i += 2
				continue
			if ch == q:
				q = None
		elif ch in "'\"":
			q = ch
			cur.append(ch)
		elif ch in ";&|":
			pieces.append("".join(cur))
			cur = []
		else:
			cur.append(ch)
		i += 1
	pieces.append("".join(cur))
	return pieces

def words_of(piece):
	try:
		w = shlex.split(piece, posix=False)
	except ValueError:
		w = piece.split()
	return [x[1:-1] if len(x) > 1 and x[0] == x[-1] and x[0] in "'\"" else x for x in w]

def scan(text, depth=0, win=None):
	"""(what makes this text heavy on a lab machine or None, the runner scripts it starts) for a command line or a
	script's code: each piece's program, judged as on this Mac (win: see heavy)."""
	refs = []
	for line in text.split("\n"):
		for piece in split_pieces(line):
			p = re.sub(r"^[\s(@{]+", "", piece)
			value = re.sub(r"^\$[\w:.]+\s*[+\-*]?=\s*", "", p)  # $x = ..., $x += ...
			assigned, p = value != p, value
			if not p or p[0] == "#":
				continue
			# & "C:\a b\python.exe" runs it; $Py = "C:\a\python.exe" only names it
			if p[0] in "\"'" and not (win and not assigned and is_python((words_of(p) or [""])[0])):
				refs += SCRIPT_REF.findall(p)  # a string: a command line for a task, maybe
				continue
			first = first_word(p)
			if first in READONLY or re.match(r"^(?:function\s+)?[\w.:-]+\s*\(\)", p):
				continue  # reads only, or defines a shell function
			words = words_of(p)
			if first in ("powershell", "pwsh", "cmd") and depth < 3:
				m = re.search(r"(?i)\s(?:-c(?:ommand)?|/c|/k)\s+(.*)$", p)
				if m:
					inner = m.group(1).strip().strip("\"'")
					why, sub = scan(inner, depth + 1, win)
					if not why and win and '\\"' in inner:  # Windows hands \" to powershell as ": read so for python
						why = scan(inner.replace('\\"', '"'), depth + 1, "py")[0]
					if why:
						return why, refs
					refs += sub
					continue
			why = heavy(words, remote=True, win=win) if words else None
			if why:
				return why, refs
			refs += SCRIPT_REF.findall(p)
	return None, refs

def lock_mode(text, win):
	"""How to judge text that runs on a lab machine: "all" if it names the lock (nothing to judge), "py" if on a
	Windows lab PC it names the lock but no job (only python is judged), else win (everything)."""
	if not GUARD.search(text):
		return win
	return "py" if win and not JOB.search(text) else "all"

def judge_script(name, text, ctx, depth=0, seen=None, win=None):
	"""What makes a runner script heavy and outside the lock, following the scripts it starts; None if it is light
	or takes the lock."""
	seen = seen if seen is not None else set()
	code = code_of(text)
	win = lock_mode(code, win) if win != "py" else "py"
	if win == "all":
		return None
	why, refs = scan(code, win=win)
	if why:
		return "%s runs %s" % (name, why)
	if depth < 3:
		for ref in refs:
			if ref.lower() in seen or ref.lower() == name.lower():
				continue
			seen.add(ref.lower())
			c = ctx.content_of(ref)
			if c is not None:
				w = judge_script(base_of(ref), c, ctx, depth + 1, seen, win)
				if w:
					return "%s starts %s" % (name, w)
	return None

def judge_remote(text, ctx, win=None):
	"""What makes a command run on a lab machine heavy and outside its lock, or None (win: on a Windows lab PC)."""
	win = lock_mode(text, win)
	if win == "all":
		return None
	why, refs = scan(text, win=win)
	if why:
		return "it runs %s" % why
	for ref in refs:
		c = ctx.content_of(ref)
		if c is not None:
			w = judge_script(base_of(ref), c, ctx, win=win)
			if w:
				return "it starts %s" % w
	return None

SSH_VALUES = set("BbcDEeFIiJLlmOopQRSWw")
SCP_VALUES = set("cDFiJloPSX")

def parse_opts(args, values):
	"""(index of the first non-option, ) for ssh/scp style short options; the rest are positional."""
	pos, i = [], 0
	while i < len(args):
		a = args[i]
		if a.startswith("-") and len(a) > 1 and not pos:
			for k, ch in enumerate(a[1:]):
				if ch in values:
					if k == len(a) - 2:
						i += 1  # its value is the next token
					break
			i += 1
			continue
		pos.append(a)
		i += 1
	return pos

def host_of(dest, scp=False):
	d = dest[len("ssh://"):] if dest.startswith("ssh://") else dest
	if scp:
		if ":" not in d or re.match(r"^[A-Za-z]:[\\/]", d):
			return None
		d = d.split(":", 1)[0]
	d = d.split("@")[-1]
	if not scp:
		d = d.split(":")[0]
	return d.lower()

def remote_calls(cmd, depth=0):
	"""Each ssh, scp or rsync call in a simple command, after wrappers: (kind, host, payload, stdin file)."""
	i = 0
	while i < len(cmd):
		t, n = cmd[i], name_of(cmd[i])
		if ASSIGN.match(t):
			i += 1
		elif n in WRAPPERS:
			i += 1
			while i < len(cmd) and (cmd[i].startswith("-") or ASSIGN.match(cmd[i])):
				i += 1
		elif n == "timeout":
			i += 1
			while i < len(cmd) and (cmd[i].startswith("-") or re.match(r"^\d", cmd[i])):
				i += 1
		elif n == "perl" and i + 2 < len(cmd) and cmd[i + 1] == "-e" and "exec" in cmd[i + 2]:
			i += 3  # perl -e 'alarm N; exec @ARGV' <command>
		else:
			break
	if i >= len(cmd):
		return
	prog, args = name_of(cmd[i]), cmd[i + 1:]
	if prog in SHELLS and depth < 3:
		for j, a in enumerate(args[:-1]):
			if a == "-c" or (a.startswith("-") and not a.startswith("--") and a.endswith("c")):
				for sub in simple_commands(tokens_of(args[j + 1]) or []):
					yield from remote_calls(sub, depth + 1)
				return
		return
	if prog == "ssh":
		pos = parse_opts(args, SSH_VALUES)
		if not pos:
			return
		rest, stdin = [], None
		k = 1
		while k < len(pos):
			a = pos[k]
			if a == "<" and k + 1 < len(pos):
				stdin = pos[k + 1]
				break
			if a.startswith("<") and not a.startswith("<<") and len(a) > 1:
				stdin = a[1:]
				break
			if a in (">", ">>", "2>", "&>", "2>>") or re.match(r"^\d?>", a) or a.startswith("<<"):
				break
			rest.append(a)
			k += 1
		yield ("ssh", host_of(pos[0]), " ".join(rest), stdin)
	elif prog in ("scp", "rsync"):
		pos = parse_opts(args, SCP_VALUES if prog == "scp" else set("eTf"))
		if len(pos) >= 2:
			host = host_of(pos[-1], scp=True)
			if host:
				yield (prog, host, [p for p in pos[:-1] if not host_of(p, scp=True)], None)

def check_remote(cmd, ctx, hosts, wins=frozenset()):
	"""(host, why) if a simple command starts a heavy run on a lab machine outside its lock, or None (wins: the
	Windows lab PCs)."""
	for kind, host, payload, stdin in remote_calls(cmd):
		if host not in hosts and host not in wins:
			continue
		win = "win" if host in wins else None
		if kind == "ssh":
			why = judge_remote(payload, ctx, win) if payload else None
			if not why and stdin:
				if stdin.lower().endswith(RUNNERS):
					c = ctx.content_of(stdin)
					w = judge_script(base_of(stdin), c, ctx, win=win) if c is not None else None
					why = "its input %s" % w if w else None
				elif matches(stdin, SCRIPTS):
					why = "it runs %s, fed on its input" % base_of(stdin)
			if not why and not re.match(r"\s*(python|node|uv\b)", payload or ""):
				for d in ctx.docs:
					if d["ssh"]:
						w = judge_script("the script on its input", d["body"], ctx, win=win)
						if w:
							why = w
							break
			if why:
				return host, why
		else:
			for src in payload:
				if not src.lower().endswith(RUNNERS):
					continue
				c = ctx.content_of(src)
				w = judge_script(base_of(src), c, ctx) if c is not None else None
				if w:
					return host, "it copies %s there, and %s" % (base_of(src), w)
	return None

def check(command, ctx=None, hosts=None, wins=None):
	"""(None for this Mac or the lab machine's name, what makes it heavy) if a Bash command starts a heavy run
	outside the rig lock, or None. `# rig: skip` excuses any run but a LUC3D test."""
	if not command:
		return None
	skip = SKIP.search(command)
	stripped, docs = split_heredocs(command)
	ctx = ctx or Ctx()
	ctx.docs = docs
	if hosts is None or wins is None:
		more, more_win = local_hosts()
		hosts = hosts if hosts is not None else rig_hosts(RIG_HOSTS | more)
		wins = wins if wins is not None else rig_hosts(WIN_HOSTS | more_win)
	tokens = tokens_of(stripped)
	if tokens is None:
		tokens = tokens_of(stripped.split("\n", 1)[0]) or []
	for cmd in simple_commands(tokens):
		if note_vars_or_cd(cmd, ctx):
			continue
		why = luc3d_test(cmd, ctx)  # with or without the marker
		if why:
			return None, why
		if skip:
			continue
		why = heavy(cmd)
		if why:
			return None, why
		r = check_remote(cmd, ctx, hosts, wins)
		if r:
			return r
	return None

def scratchpad_of(data):
	tp = data.get("transcript_path") or ""
	sid = data.get("session_id") or os.path.basename(tp).rsplit(".", 1)[0]
	slug = os.path.basename(os.path.dirname(tp))
	if not (sid and slug):
		return None
	return "/private/tmp/claude-%d/%s/%s/scratchpad" % (os.getuid(), slug, sid)

def main():
	if sys.platform != "darwin" or not os.path.isfile(os.path.join(RIG, "rig.py")):
		return
	data = json.load(sys.stdin)
	if data.get("tool_name") != "Bash":
		return
	command = (data.get("tool_input") or {}).get("command") or ""
	ctx = Ctx(cwd=data.get("cwd"), search=[scratchpad_of(data)])
	r = check(command, ctx)
	if not r:
		return
	host, why = r
	if host is not None and "on a Windows lab PC" in why:
		text = ("The rig lock on %s: %s. Its rig.py counts any python.exe outside a job as GPU use, so python there "
			"(-c, -m, a script, pip) runs only inside a rig job: a .ps1 whose first line is "
			"`. C:\\campy_data\\live\\rig_guard.ps1 @args; if ($null -ne $RigExit) { exit $RigExit }`, with "
			"`$env:RIG_OWNER` set to your session's name, started over ssh (`powershell -NoProfile -File <it>`). Probe "
			"with PowerShell instead where you can (Get-Process, Test-Path, Get-Content, Get-PnpDevice). `rig.py status` "
			"through `$env:RIG_PYTHON` stays allowed. If it must run outside a job, add `# rig: skip <why>` to the "
			"command. Rule: ~/.claude/CLAUDE.md, \"On the lab machines too\"." % (host, why))
	elif host is None and why.startswith("a LUC3D test"):
		text = ("This Mac's rig lock: this command runs %s outside it. Every LUC3D (LUCID) test on this Mac goes through "
			"the rig lock, however small: the unit, mjs and e2e suites, single test files (`node tests/...`), headed runs, "
			"browser benches and the SLEAP compatibility check. `# rig: skip` does not excuse one, so don't use it to get "
			"past the lock. Check `~/sleap-bench/rig.sh status` (say who holds it), then run it under the lock, in the "
			"background, with a time estimate and the expected wait: "
			"`~/sleap-bench/rig.sh run --log-dir <folder> <session name> <tag> -- <command>` (a headed run: "
			"`... -- node scripts/browser-lock.mjs --label=<tag> -- <command>`). Several runs for one change (fail before, "
			"pass after, the suite) go in one script in one rig run. Rule: ~/.claude/CLAUDE.md, \"All LUCID (LUC3D) "
			"testing\"." % why)
	elif host is None:
		text = ("This Mac's rig lock: this command starts a heavy run (%s) outside it, and runs on this Mac must not "
			"compete (SpikeGLX, DAS, Bonsai/Wine, test suites, benchmarks, builds). Check `~/sleap-bench/rig.sh status`, "
			"then run it under the lock, in the background, with a time estimate: "
			"`~/sleap-bench/rig.sh run --log-dir <folder> <session name> <tag> -- <command>`. If it is light (under ~30 s, "
			"about a core) or must run outside the lock, add `# rig: skip <why>` to the command. Rule: ~/.claude/CLAUDE.md, "
			"\"This MacBook: one test run at a time\"." % why)
	else:
		text = ("The rig lock on %s: %s, outside that machine's rig lock, and runs on a lab machine must not compete "
			"either (inference, LUC3D batch runs, training, tests, benchmarks). Make the script that does the work take "
			"the lock by itself: on a Windows machine (vm-oline, ChronicRecord, DoublePoke PCs) its first line "
			"`. C:\\campy_data\\live\\rig_guard.ps1 @args; if ($null -ne $RigExit) { exit $RigExit }` with "
			"`$env:RIG_OWNER` set to your session's name (RIG_TAG names the run; RIG_PYTHON if it finds no python); on "
			"Linux (EVO-X2, Jetson) its first line `. ~/sleap-bench/rig_guard.sh \"$@\"`, or run the command as "
			"`~/sleap-bench/rig.sh run --log-dir <folder> <session name> <tag> -- <command>`. Parallel shards go inside "
			"that one run; vm-oline GPU jobs go through ~/svd/v2/gpu_submit.sh. Check the lock there first (`rig.py "
			"status`) and give a time estimate with the expected wait. If it is light (under ~30 s, about a core) or "
			"must run outside the lock, add `# rig: skip <why>` to the command. Rule: ~/.claude/CLAUDE.md, \"On the lab "
			"machines too\"." % (host, why))
	if MODE == "deny":
		out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
			"permissionDecisionReason": text}}
	else:
		out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}
	print(json.dumps(out))

CASES = [  # (command, heavy?)
	("wine ~/bonsai-mac/Bonsai.exe --start x.bonsai", True),
	("cd ~/bonsai-mac && ./bonsai.sh --no-editor wf.bonsai", True),
	("WINEPREFIX=~/p WINEDEBUG=-all wine64 SpikeGLX.exe", True),
	("~/Desktop/SpikeGLX-macos-arm64/build/SpikeGLX.app/Contents/MacOS/SpikeGLX", True),
	("cd ~/Desktop/SpikeGLX-macos-arm64 && make -j8", True),
	("cmake --build build -j", True),
	("~/venvs/das0332/bin/python das_check.py --all", True),
	("~/venvs/das0332/bin/das train --data x", True),
	("uv run --with pytest python -m pytest -q tests/test_rig.py", True),
	("node tests/run-e2e-tests.mjs -j 2", True),
	("node tests/e2e/_bench-playback.mjs", True),
	("node tests/e2e/native-resolution-zoom.mjs", True),
	("timeout 600 python3 bench/sleap_infer_bench.py", True),
	("bash -c 'cd x; wine foo.exe'", True),
	("npm test", True),
	("python -m kilosort --file x.bin", True),
	("ls ~/SpikeGLX-macos-arm64 && cat ~/bonsai-mac/README.md", False),
	("ssh evo-x2 '~/sleap-bench/rig.sh run --log-dir x me t -- pytest -q'", False),
	("~/sleap-bench/rig.sh run --log-dir ~/sleap-bench/logs me bonsai -- wine Bonsai.exe", False),
	("~/sleap-bench/rig.sh status", False),
	("/usr/bin/python3 ~/sleap-bench/rig.py run me t -- make", False),
	("git status && git log --oneline -3", False),
	("node tests/test-browser-lock.mjs", True),
	("cd ~/Desktop/luc3d && node tests/e2e/run-unit-tests.mjs", True),
	("node ~/Desktop/luc3d/tests/run-mjs-tests.mjs lazy", True),
	("uv run --with sleap-io --with numpy --with h5py python scripts/validate_slp_sleap_compat.py x.slp", True),
	("node --check scripts/browser-lock.mjs", False),
	("node scripts/offline_deps.py", False),
	("python3 server.py 8080", False),
	("python3 -c 'import das; print(das.__version__)'", False),
	("wine Bonsai.exe --version  # rig: skip a version check", False),
	("python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['wine', 'x'])\nEOF", False),
	("pkill -f wine64-preloader; wineserver -k", False),
	("grep -rn pytest .", False),
	("echo make", False),
	("~/bonsai-mac/dotnet/dotnet ~/bonsai-mac/player/Bonsai.Player.dll wf.bonsai", True),
	("dotnet build -c Release", True),
	("uv run sleap-nn train --config cfg.yaml", True),
	("sleap-nn track -i x.mp4 -m models/", True),
	("sleap-nn --version", False),
	("docker run --rm ubuntu:22.04 bash /work/install.sh", True),
	("limactl shell ubuntu2204 -- ./test-installer.sh", True),
	("docker ps -a", False),
	("~/bonsai-mac/dotnet/dotnet --info", False),
	("python3 predict_video.py clip.mp4 out/ models/cen models/ci", True),
	("node cli/track.mjs --session x", True),
	# on a lab machine
	("ssh evo-x2 'cd x; pytest -q; make'", True),
	("perl -e 'alarm 60; exec @ARGV' ssh -o BatchMode=yes evo-x2 'nohup python3 ~/sae/train_sae.py > log 2>&1 &'", True),
	("ssh jetson 'nvidia-smi; ls ~; tail -5 ~/x/train.log'", False),
	("ssh evo-x2 '~/venvs/v/bin/python ~/xvendor/xv_worker.py --plan p.json --worker w --out o --device xpu; python3 ~/x/predict.py'", True),
	("ssh evo-x2 '~/sleap-bench/rig.sh run --log-dir x me t -- python3 ~/x/predict.py'", False),
	("ssh cluster 'cd x && python3 train.py'", False),
	("ssh evo-x2 \"bash -lc 'cd ~/das && das train --data x'\"", True),
	("ssh -o BatchMode=yes chronicrecord 'type D:\\x\\run.log & schtasks /query /fo csv /nh | findstr /i claude'", False),
	("ssh chronicrecord 'powershell -NoProfile -Command \"Get-Content D:\\claude-sae-track\\run.ps1 -TotalCount 25\"'", False),
	("ssh chronicrecord 'findstr /n /i \"predict_video.py\" D:\\x\\run.ps1 & tasklist /fi \"imagename eq node.exe\"'", False),
	("ssh chronicrecord 'C:\\py\\python.exe -I D:\\x\\predict_video.py a.mp4 out'", True),
	("ssh chronicrecord 'powershell -Command \"& C:\\uv\\python.exe D:\\x\\sleap_explain_error.py --sweep\"'", True),
	("ssh chronicrecord 'cd /d D:\\x && node snap\\tests\\e2e\\_real-tail-marks.mjs'", True),
	("ssh evo-x2 'python3 ~/x/predict.py  # rig: skip a 10 s check'", False),
	("ssh evo-x2 'cat > ~/x/run.sh' <<'EOF'\npython3 ~/x/train_model.py --epochs 50\nEOF", True),
	("ssh evo-x2 'cat > ~/x/run.sh' <<'EOF'\n. ~/sleap-bench/rig_guard.sh \"$@\"\npython3 ~/x/train_model.py\nEOF", False),
	("python3 - <<'EOF'\nprint('predict_video.py')\nEOF\nssh evo-x2 'ls ~'", False),
	("ssh evo-x2 'cd ~/u; grep -c \"PASSED\\|FAILED\" pytest-gpu.out; tail -c 600 pytest-gpu.out'", False),
	("ssh jetson-orin 'LD_LIBRARY_PATH=~/x/cmake/usr/lib ~/x/cmake/usr/bin/cmake --version 2>&1 | head -2'", False),
	("ssh evo-x2 'grep -rn -i -E \"das_session|das predict\" --include=*.py .'", False),
	("ssh evo-x2 'for v in kilosort4-rocm sleap-rocm; do ~/venvs/$v/bin/python -c \"import torch\"; done'", False),
	("ssh evo-x2 '~/venvs/kilosort4-rocm/bin/python -m kilosort --file x.bin'", True),
	("ssh -n evo-x2 'cat > /tmp/ks.sh <<\"EOF\"\nenv X= ~/venvs/ks/bin/python -W ignore -c \"import torch\"\nEOF\nbash /tmp/ks.sh'", False),
	("ssh -n evo-x2 'cat > /tmp/t.sh <<\"EOF\"\npytest -q tests\nEOF\nbash /tmp/t.sh'", True),
	("S=/x/das-check; ssh jetson 'cd ~/das-check && python3 - --all' < $S/das_check.py", True),
	("ssh jetson 'python3 - ' < ~/x/collect_stats.py", False),
	("ssh chronicrecord 'D:\\ff\\ffmpeg.exe -i a.mp4 -c:v libx264 b.mp4'", True),
	("ssh chronicrecord 'D:\\ff\\ffmpeg.exe -version'", False),
	("ssh doublepoke 'powershell -NoProfile -Command \"Get-Process ffmpeg -ErrorAction SilentlyContinue\"'", False),
	("ssh evo-x2 'make -C ~/x -j16'", True),
	("cat > env.sh <<'EOF'\nbonsai_() { wine ~/x/Bonsai.exe \"$@\"; }\nexport WINEPREFIX=~/p\nEOF\nscp env.sh evo-x2:~/b/", False),
	("ssh jetson 'qmake -v 2>&1; D=~/q/root; $D/usr/lib/qt6/bin/qmake -query | head -40'", False),
	("ssh jetson 'xwd -silent -root -out /tmp/s.xwd && ffmpeg -loglevel error -y -i /tmp/s.xwd -vf scale=iw/2:-1 /tmp/s.png'", False),
	("ssh jetson 'cd ~/sg/build && qmake ../SpikeGLX.pro && make -j6'", True),
	("ssh evo-x2 'command -v ffmpeg python3; du -sh ~/x'", False),
	("ssh jetson 'cd /tmp && ffmpeg -loglevel error -y -i ~/x/Icon.xpm -vf scale=128:128 /tmp/icon.png'", False),
	("ssh evo-x2 '/usr/bin/ffmpeg -hide_banner -h encoder=av1_vaapi | grep qp'", False),
	("ssh evo-x2 'ffmpeg -f lavfi -i testsrc2=size=1280x1024:rate=60 -t 10 -c:v h264_vaapi /tmp/x.mp4'", True),
	("cp ~/.ssh/config ~/.ssh/config.bak && python3 - <<'EOF'\nblock = 'Host doublepoke'\nEOF", False),
	# a runner script copied there (as the Ivan run was)
	("S=/nonexistent/scratch; cd $S/tm104\ncat > tm104_run.ps1 <<'EOF'\n# Track All for 104 sessions\n$d = 'D:\\x'\n"
		"$procs += Start-Process -FilePath node -ArgumentList \"snap\\tests\\e2e\\_real-tail-marks.mjs\" -PassThru\nEOF\n"
		"perl -e 'alarm 120; exec @ARGV' scp -q tm104_run.ps1 job.txt 'chronicrecord:D:/x/tm104/'", True),
	("cat > run.ps1 <<'EOF'\n. C:\\campy_data\\live\\rig_guard.ps1 @args; if ($null -ne $RigExit) { exit $RigExit }\n"
		"$procs += Start-Process -FilePath node -ArgumentList \"snap\\tests\\e2e\\_real-tail-marks.mjs\"\nEOF\n"
		"scp -q run.ps1 'chronicrecord:D:/x/'", False),
	("cat > run.ps1 <<'EOF'\n$Py = \"$env:APPDATA\\uv\\tools\\sleap\\Scripts\\python.exe\"\n"
		"foreach ($v in Get-ChildItem \"$W\\videos\\*.mp4\") {\n  & $Py -I \"$W\\predict_video.py\" $v.FullName\n}\nEOF\n"
		"scp run.ps1 chronicrecord:D:/claude-sae-track/", True),
	("cat > run.ps1 <<'EOF'\n# uses rig.py later, maybe\nGet-ChildItem D:\\x | Out-File x.txt\nEOF\nscp run.ps1 chronicrecord:D:/x/", False),
	("scp results.json chronicrecord:D:/x/ && scp chronicrecord:D:/x/run.ps1 .", False),
	("cat > run.sh <<'EOF'\ncd ~/x\npython3 eval_models.py --all\nEOF\nrsync -av run.sh evo-x2:~/x/", True),
	("cat > run.sh <<'EOF'\npython3 eval_models.py --all\nEOF\nscp run.sh cluster:~/x/", False),
	# python on a Windows lab PC: rig.py counts any python.exe outside a job as GPU use
	("ssh chronicrecord \"C:\\npu-bench\\venv\\Scripts\\python.exe -c 'import openvino as ov; print(ov.Core().available_devices)'\"", True),
	("ssh chronicrecord 'C:\\npu-bench\\venv\\Scripts\\python.exe -c \"import openvino\"'", True),
	("ssh -o BatchMode=yes chronicrecord 'C:\\npu-bench\\venv\\Scripts\\python.exe D:\\x\\probe.py'", True),
	("ssh doublepoke 'python -c \"import torch; print(torch.cuda.is_available())\"'", True),
	("ssh doublepoke 'python3.11 -m pip list'", True),
	("ssh vm-oline 'py -3.11 -c \"import sys; print(sys.version)\"'", True),
	("ssh chronicrecord '& \"C:\\npu bench\\venv\\Scripts\\python.exe\" -m pip install openvino'", True),
	("ssh chronicrecord 'powershell -NoProfile -Command \"& C:\\v\\Scripts\\python.exe -c \\\"import torch\\\"\"'", True),
	("ssh chronicrecord 'cmd /c python -c \"print(1)\"'", True),
	("ssh chronicrecord 'powershell -Command \"Start-Process -FilePath C:\\v\\Scripts\\python.exe -ArgumentList D:\\x\\probe.py\"'", True),
	("ssh chronicrecord 'powershell -Command \"$Py = \\\"C:\\v\\Scripts\\python.exe\\\"; & $Py D:\\x\\probe.py\"'", True),
	("ssh doublepoke python < probe.py", True),
	("ssh chronicrecord 'powershell -NoProfile -Command -' <<'EOF'\n& C:\\v\\Scripts\\python.exe -c \"import torch\"\nEOF", True),
	("ssh chronicrecord '& $env:RIG_PYTHON C:\\campy_data\\live\\rig.py status; C:\\npu-bench\\venv\\Scripts\\python.exe -c \"import openvino\"'", True),
	("ssh chronicrecord '& $env:RIG_PYTHON C:\\campy_data\\live\\rig.py status'", False),
	("ssh chronicrecord 'powershell -NoProfile -Command \"& $env:RIG_PYTHON C:\\campy_data\\live\\rig.py status\"'", False),
	("ssh doublepoke '& \"$env:RIG_PYTHON\" -I C:\\campy_data\\live\\rig.py status'", False),
	("ssh chronicrecord '& $env:RIG_PYTHON C:\\campy_data\\live\\rig.py run --log-dir D:\\x me t -- C:\\v\\Scripts\\python.exe D:\\x\\probe.py'", False),
	("ssh chronicrecord 'powershell -NoProfile -Command \"Get-Process python* -ErrorAction SilentlyContinue | Select-Object Id,Path; Test-Path C:\\npu-bench\\venv\\Scripts\\python.exe\"'", False),
	("ssh chronicrecord 'powershell -NoProfile -Command \"Get-PnpDevice -FriendlyName *NPU* | Format-List; Get-Command python\"'", False),
	("ssh chronicrecord 'where python & dir C:\\npu-bench\\venv\\Scripts\\python.exe'", False),
	("ssh chronicrecord '$env:RIG_PYTHON; [Environment]::GetEnvironmentVariable(\"RIG_PYTHON\",\"User\")'", False),
	("ssh chronicrecord '$py = \"$env:APPDATA\\uv\\x\\video_reading.py\"; Select-String -Path $py -Pattern def'", False),
	("ssh chronicrecord '$cfg = \"$HOME\\campy\\configs\\campy_config.yaml\"; & \"$HOME\\envs\\Scripts\\campy-config.exe\" --help'", False),	("ssh doublepoke 'C:\\v\\Scripts\\python.exe --version'", False),
	("ssh chronicrecord 'py -0p'", False),
	("ssh chronicrecord 'python -c \"print(1)\"'  # rig: skip lock free, a 1 s check the user asked for", False),
	("ssh vm-oline 'C:\\v\\Scripts\\python.exe -c \"import torch\"'", True),
	("ssh vm-oline '~/svd/v2/gpu_submit.sh python ~/svd/v2/train.py'", False),
	("ssh vm-oline 'powershell -NoProfile -Command \"$env:RIG_OWNER=\\\"me\\\"; $env:RIG_PYTHON=\\\"C:\\py\\python.exe\\\"; & C:\\x\\job.ps1\"'", False),
	("ssh chronicrecord '$py = \"C:\\v\\Scripts\\python.exe\"; Test-Path $py'", False),
	("ssh evo-x2 'python3 -c \"import torch; print(torch.__version__)\"'", False),  # Linux: unchanged
	("ssh jetson 'python3 ~/x/collect_stats.py'", False),
	("ssh cluster 'python -c \"import torch\"'", False),
]

def file_cases():
	"""Cases that need copies of scripts in a scratchpad: (files, command, heavy?)."""
	start = ("$d = 'D:\\x\\tm104'\n$tr = 'powershell.exe -NoProfile -File ' + \"$d\\tm104_run.ps1\"\n"
		"& schtasks /create /tn 'claude-tail-marks-104' /tr $tr /sc once /it /f\n& schtasks /run /tn 'claude-tail-marks-104'\n")
	run = "$procs += Start-Process -FilePath node -ArgumentList \"snap\\tests\\e2e\\_real-tail-marks.mjs\"\n"
	guard = ". C:\\campy_data\\live\\rig_guard.ps1 @args; if ($null -ne $RigExit) { exit $RigExit }\n"
	q = "ssh -o BatchMode=yes chronicrecord 'powershell -NoProfile -ExecutionPolicy Bypass -File D:\\x\\tm104\\tm104_start.ps1'"
	probe = "$Py = 'C:\\npu-bench\\venv\\Scripts\\python.exe'\n& $Py -c \"import openvino as ov; print(ov.Core().available_devices)\"\n"
	nq = "ssh chronicrecord 'powershell -NoProfile -ExecutionPolicy Bypass -File D:\\n\\%s'"
	# LUC3D checkouts: one by its layout, a worktree of it, one by its remote (with a worktree), one forked;
	# and a repository that is not LUC3D
	layout = {"index.html": "", "pose/x.js": "", "ui/x.js": "", "tests/e2e/x.mjs": ""}
	luc = {"luc/" + k: v for k, v in layout.items()}
	luc.update({"luc/.claude/worktrees/wt/" + k: v for k, v in layout.items()})
	luc.update({"lucnew/" + k: v for k, v in layout.items()})
	luc.update({"luc/scripts/browser-lock.mjs": "// one headed browser at a time\n", "luc/scripts/bench/bench_driver.mjs": "",
		"lucnew/scripts/browser-lock.mjs": "// takes ~/sleap-bench/rig.sh itself, then the browser\n"})
	luc.update({
		"lucgit/.git/config": "[remote \"origin\"]\n\turl = https://github.com/talmolab/luc3d.git\n",
		"lucgit/.git/worktrees/lucwt/commondir": "../..\n",
		"lucwt/.git": "gitdir: ../lucgit/.git/worktrees/lucwt\n",
		"lucwt/tests/run-mjs-tests.mjs": "",
		"forkclone/.git/config": "[remote \"fork\"]\n\turl = git@github.com:olinesn/luc3d.git\n",
		"other/.git/config": "[remote \"origin\"]\n\turl = https://github.com/olinesn/rig-lock.git\n",
		"other/index.html": "", "other/tests/test-x.mjs": ""})
	return [
		({"tm104/tm104_start.ps1": start, "tm104/tm104_run.ps1": run}, q, True),
		({"tm104/tm104_start.ps1": start, "tm104/tm104_run.ps1": guard + run}, q, False),
		({"tm104/tm104_start.ps1": start}, q, False),  # no copy of the run script: not judged
		({"q/envq.ps1": "[Environment]::GetEnvironmentVariable('RIG_PYTHON', 'User')\n"},
			"ssh chronicrecord 'powershell -NoProfile -ExecutionPolicy Bypass -File D:\\x\\envq.ps1 & del D:\\x\\envq.ps1'", False),
		({"w/run.sh": "#!/bin/bash\npython3 ~/x/train_sae.py\n"}, "ssh evo-x2 'nohup bash ~/w/run.sh > log 2>&1 &'", True),
		({"w/run.sh": "#!/bin/bash\npython3 ~/x/train_sae.py\n"}, "ssh evo-x2 'bash -s' < run.sh", True),
		({"w/run.sh": "#!/bin/bash\npython3 ~/x/train_sae.py\n"}, "S=%(root)s/w; scp $S/run.sh evo-x2:~/w/", True),
		# python on a Windows lab PC, in a script ssh starts
		({"n/npucheck.ps1": probe}, nq % "npucheck.ps1", True),
		({"n/npucheck.ps1": "& $env:RIG_PYTHON C:\\campy_data\\live\\rig.py status\n" + probe}, nq % "npucheck.ps1", True),
		({"n/npujob.ps1": guard + probe}, nq % "npujob.ps1", False),
		({"n/run_npu.ps1": "$tr = 'powershell.exe -NoProfile -File D:\\n\\npujob.ps1'\n& schtasks /create /tn npu /tr $tr "
			"/sc once /st 00:00 /f\n& schtasks /run /tn npu\n", "n/npujob.ps1": guard + probe}, nq % "run_npu.ps1", False),
		({"n/npuprobe.ps1": "Get-PnpDevice -FriendlyName *NPU* | Format-List\nTest-Path C:\\npu\\venv\\Scripts\\python.exe\n"},
			nq % "npuprobe.ps1", False),
		({"n/npucheck.ps1": probe}, "scp npucheck.ps1 chronicrecord:D:/n/", False),  # a copy alone: unchanged
		# a script rig_desktop.ps1 runs at the desktop: it runs under rig.py run
		({"n/npudesk.ps1": probe}, "ssh chronicrecord 'powershell -NoProfile -ExecutionPolicy Bypass -File "
			"C:\\campy_data\\live\\rig_desktop.ps1 -Script D:\\n\\npudesk.ps1 -Tag npu -Owner me -ClosePanel'", False),
		({"n/npudesk.ps1": probe}, nq % "npudesk.ps1", True),
		# a LUC3D test: the marker does not excuse it (4th item: the folder the command runs in)
		(luc, "node tests/test-x.mjs  # rig: skip a 2 s test", True, "luc"),
		(luc, "node tests/test-x.mjs", True, "luc"),
		(luc, "timeout 60 node tests/e2e/run-unit-tests.mjs  # rig: skip quick", True, "luc"),
		(luc, "~/sleap-bench/rig.sh run --log-dir rig-logs me t -- node tests/test-x.mjs  # rig: skip", False, "luc"),
		(luc, "~/sleap-bench/rig.sh run --log-dir rig-logs me t -- node tests/test-x.mjs", False, "luc"),
		(luc, "cd %(root)s/luc/.claude/worktrees/wt && node tests/test-x.mjs  # rig: skip one file", True, None),
		(luc, "cd luc/tests && node test-assertions.js  # rig: skip one file", True, None),
		(luc, "bash -c 'cd %(root)s/luc && node tests/run-mjs-tests.mjs'  # rig: skip", True, None),
		(luc, "node %(root)s/luc/tests/e2e/_bench-playback.mjs  # rig: skip", True, None),
		(luc, "uv run --with sleap-io python scripts/validate_slp_sleap_compat.py x.slp  # rig: skip", True, "luc"),
		(luc, "python3 server.py 8080", False, "luc"),
		(luc, "python3 server.py 8080  # rig: skip a server, no test", False, "luc"),
		(luc, "node --check tests/test-x.mjs  # rig: skip a syntax check", False, "luc"),
		(luc, "node scripts/offline-deps.mjs  # rig: skip", False, "luc"),
		(luc, "node tests/test-x.mjs  # rig: skip not LUC3D", False, "other"),
		(luc, "node tests/test-x.mjs", True, "other"),  # without the marker: heavy, as before
		(luc, "node tests/run-mjs-tests.mjs  # rig: skip", True, "lucwt"),  # a worktree of a talmolab/luc3d clone
		(luc, "node tests/test-x.mjs  # rig: skip", True, "forkclone"),  # a clone of olinesn/luc3d
		# headed runs and browser benches (as LUC3D sessions start them)
		(luc, "node scripts/browser-lock.mjs --label=x -- node tests/e2e/native-resolution-zoom.mjs  # rig: skip", True, "luc"),
		(luc, "node scripts/browser-lock.mjs --label=x -- node tests/e2e/native-resolution-zoom.mjs", True, "luc"),
		(luc, "node scripts/browser-lock.mjs --label=x -- node verify/pause-xb.mjs  # rig: skip", True, "luc"),
		(luc, "~/sleap-bench/rig.sh run --log-dir l me t -- node scripts/browser-lock.mjs --label=x -- node tests/e2e/x.mjs",
			False, "luc"),
		(luc, "node scripts/browser-lock.mjs --status  # rig: skip", False, "luc"),  # no run: only asks
		(luc, "node scripts/browser-lock.mjs --label=x -- node tests/e2e/x.mjs  # rig: skip", False, "lucnew"),  # it takes the rig
		(luc, "node scripts/bench/bench_driver.mjs  # rig: skip", True, "luc"),
		(luc, "cd scripts/bench && node bench_driver.mjs --runs 3  # rig: skip", True, "luc"),
		(luc, "(cd %(root)s/luc && node tests/test-x.mjs)  # rig: skip", True, None),
		(luc, "node tests/test-x.mjs 2>&1 | tail -20  # rig: skip", True, "luc"),
		(luc, "bash -lc 'node tests/e2e/run-unit-tests.mjs'  # rig: skip", True, "luc"),
	]

def self_test():
	import tempfile
	bad = []
	for c, h in CASES:
		r = check(c, Ctx(search=[]), set(RIG_HOSTS), set(WIN_HOSTS))
		if bool(r) != h:
			bad.append((c, h, r))
	n = len(CASES)
	for case in file_cases():
		files, c, h = case[:3]
		where = case[3] if len(case) > 3 else None
		n += 1
		with tempfile.TemporaryDirectory() as root:
			for rel, text in files.items():
				p = os.path.join(root, rel)
				os.makedirs(os.path.dirname(p), exist_ok=True)
				with open(p, "w") as f:
					f.write(text)
			cmd = c % {"root": root.replace("\\", "/")} if "%(root)s" in c else c  # a shell line: / even on Windows
			ctx = Ctx(cwd=os.path.join(root, where) if where else os.path.join(root, "w") if "bash -s" in c else root,
				search=[root])
			r = check(cmd, ctx, set(RIG_HOSTS), set(WIN_HOSTS))
			if bool(r) != h:
				bad.append((cmd, h, r))
	for c, h, r in bad:
		print("FAIL (expected %s): %r -> %r" % ("heavy" if h else "light", c, r))
	print("%d of %d cases right" % (n - len(bad), n))
	return 1 if bad else 0

if __name__ == "__main__":
	if sys.argv[1:] == ["--self-test"]:
		sys.exit(self_test())
	try:
		main()
	except Exception:
		pass  # fail open: never stop a command because the hook broke
