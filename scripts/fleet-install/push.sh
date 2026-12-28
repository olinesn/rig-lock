#!/bin/bash
# push.sh <commit> <host>...: from this Mac, roll one commit of the lock out to lab machines over ssh, and check it
# on each: README.md's steps 1 to 4, one machine after another.
#
# For each host it builds rig-lock-<commit> from git (the lock's files from <commit>; install, check and, on Linux
# and macOS, rig-desktop-wait.sh from origin/main, fetched first), copies it to the machine's home folder with
# tar over ssh (tried --tries times, each copy checked file by file with sha256), runs install.sh or install.ps1,
# then check.sh or check.ps1 with the machine's test hours, and deletes the folder once the check has run. At the
# end it prints one table: machine, old -> new version, the check's verdict, and whether the folder was kept.
#
# A check that says PENDING is not done. While the rig is held or busy (install or check exit 75 for that) it waits
# and tries again, every RIG_PUSH_POLL seconds, for up to --wait minutes; a machine outside its test hours, or still
# busy then, is reported PENDING and keeps its folder: run push.sh for it again inside its hours. push.sh never uses
# rig.py allow or RIG_ALLOW: running a test outside a machine's hours needs the owner's OK each time.
#
# The machines come from a file outside this repository (host names stay out of it), one line each:
#   <ssh host> <linux|windows|local> <test hours: HH:MM-HH:MM[,...]|any> <make and model, the name in the table>
# "local" is the machine push.sh runs on (the Mac): the same steps as on Linux, without ssh; its first word is only
# a name for the command line. Don't run push.sh inside a rig run of this machine: install.sh would find the rig held.
# Windows machines are reached through PowerShell (-EncodedCommand, every step inside try/catch, so an error is
# printed, not hidden in CLIXML); their OpenSSH default shell must be cmd (Windows' default), which hands the tar
# stream to tar.exe. A Windows check that finds the rig busy looks once for an open campy session panel (a python.exe
# that counts as a GPU user while it stays open, README.md step 3): if there is one, the machine is PENDING at once,
# without waiting, since running the check beside it (RIG_ALLOW=gpu) needs the owner's OK.
#
# Options:
#   --owner NAME      whom install records, and the check's run's owner (default RIG_OWNER, else "fleet push.sh")
#   --machines FILE   the machines file (default RIG_FLEET, else ~/.config/rig-lock/machines)
#   --scripts REF     where the install and check scripts and the waiter come from (default origin/main)
#   --no-fetch        don't git fetch origin first
#   --wait MINUTES    how long to keep trying machines whose rig is held or busy (default 60)
#   --tries N         copies to try per machine (default 3)
#   --keep            keep every machine's folder, even after its check has run
#   --dry-run         build the folders and say what would run where, without ssh
#
#   RIG_PUSH_SSH    the ssh to use (default ssh)
#   RIG_PUSH_REPO   the checkout to take the files from (default the one this script is in)
#   RIG_PUSH_POLL   seconds between tries while a rig is held (default 120)
#   RIG_PUSH_PAUSE  seconds between copy tries (default 10)
# Exit: 0 every machine checked, 75 some pending and none failed, 1 some failed, 2 wrong arguments or machines file.

usage() {
	echo "usage: push.sh [--owner NAME] [--machines FILE] [--scripts REF] [--no-fetch] [--wait MINUTES] [--tries N] [--keep] [--dry-run] <commit> <host>..." >&2
	exit 2
}
die() {
	echo "push.sh: $*" >&2
	exit 2
}

owner=${RIG_OWNER:-fleet push.sh}
machines=${RIG_FLEET:-$HOME/.config/rig-lock/machines}
scripts=origin/main fetch=1 wait_min=60 tries=3 keep=0 dry=0
args=()
while [ $# -gt 0 ]; do
	case $1 in
		--owner) [ $# -ge 2 ] && [ -n "$2" ] || usage; owner=$2; shift 2 ;;
		--machines) [ $# -ge 2 ] || usage; machines=$2; shift 2 ;;
		--scripts) [ $# -ge 2 ] || usage; scripts=$2; shift 2 ;;
		--no-fetch) fetch=0; shift ;;
		--wait) [ $# -ge 2 ] && [[ $2 =~ ^[0-9]+$ ]] || usage; wait_min=$2; shift 2 ;;
		--tries) [ $# -ge 2 ] && [[ $2 =~ ^[1-9][0-9]*$ ]] || usage; tries=$2; shift 2 ;;
		--keep) keep=1; shift ;;
		--dry-run) dry=1; shift ;;
		-*) usage ;;
		*) args+=("$1"); shift ;;
	esac
done
[ ${#args[@]} -ge 2 ] || usage
commit=${args[0]}
[[ $commit =~ ^[0-9a-f]{7,40}$ ]] || die "'$commit' is not a commit (7 to 40 hex digits)"

ssh_cmd=${RIG_PUSH_SSH:-ssh}
poll=${RIG_PUSH_POLL:-120}
pause=${RIG_PUSH_PAUSE:-10}
here=$(cd "$(dirname "$0")" && pwd)
repo=${RIG_PUSH_REPO:-$(git -C "$here" rev-parse --show-toplevel 2> /dev/null)}
[ -n "$repo" ] || die "no git checkout to take the files from (RIG_PUSH_REPO)"

# The machines: every host asked for must be in the file, with a kind and test hours check.sh would take
[ -f "$machines" ] || die "no machines file $machines: one line per machine, <ssh host> <linux|windows> <test hours> <make and model> (README.md)"
range='([01]?[0-9]|2[0-3]):[0-5][0-9]-([01]?[0-9]|2[0-3]):[0-5][0-9]'
H=() KIND=() OSK=() HOURS=() NAME=()
for host in "${args[@]:1}"; do
	line=$(awk -v h="$host" '$1 == h { print; exit }' "$machines")
	[ -n "$line" ] || die "$host isn't in $machines"
	read -r _ kind hours name <<< "$line"
	case $kind in linux | windows | local) ;; *) die "$host: '$kind' is not linux, windows or local ($machines)" ;; esac
	if [ "$hours" != any ] && ! [[ $hours =~ ^$range(,$range)*$ ]]; then
		die "$host: test hours '$hours' are not HH:MM-HH:MM[,...] or any ($machines)"
	fi
	[ -n "$name" ] || die "$host: no make and model ($machines)"
	# The folder's kind: the Linux one (bash scripts and the waiter) for Linux, macOS and this machine
	osk=linux
	[ "$kind" = windows ] && osk=windows
	H+=("$host") KIND+=("$kind") OSK+=("$osk") HOURS+=("$hours") NAME+=("$name")
done

# Step 1: the folders, from git
if [ $fetch = 1 ]; then
	git -C "$repo" fetch -q origin || die "git fetch origin failed in $repo (--no-fetch to use what is there)"
fi
git -C "$repo" rev-parse -q --verify "$commit^{commit}" > /dev/null || die "$commit is no commit in $repo"
git -C "$repo" rev-parse -q --verify "$scripts^{commit}" > /dev/null || die "$scripts is no commit in $repo"
# The lock's files as that commit's rig.py lists them (FILES), so a commit with a ninth file brings it too
files=$(git -C "$repo" show "$commit:rig.py" | python3 -c '
import ast, sys
for n in ast.parse(sys.stdin.read()).body:
	if isinstance(n, ast.Assign) and any(getattr(t, "id", None) == "FILES" for t in n.targets):
		print(" ".join(ast.literal_eval(n.value)))
') || true
[ -n "$files" ] || die "found no FILES in $commit's rig.py"
build=$(mktemp -d "${TMPDIR:-/tmp}/rig-push.XXXXXX") || exit 1
trap 'rm -rf "$build"' EXIT
folder=rig-lock-$commit
sums() { if command -v sha256sum > /dev/null; then sha256sum "$@"; else shasum -a 256 "$@"; fi; }
for kind in linux windows; do
	d=$build/$kind/$folder
	mkdir -p "$d"
	for f in $files; do
		git -C "$repo" show "$commit:$f" > "$d/$f" 2> /dev/null || die "$commit has no $f"
	done
	if [ $kind = linux ]; then own="install.sh check.sh"; else own="install.ps1 check.ps1"; fi
	for f in $own; do
		git -C "$repo" show "$scripts:scripts/fleet-install/$f" > "$d/$f" 2> /dev/null || die "$scripts has no scripts/fleet-install/$f"
	done
	if [ $kind = linux ]; then
		git -C "$repo" show "$scripts:scripts/rig-desktop-wait.sh" > "$d/rig-desktop-wait.sh" 2> /dev/null \
			|| die "$scripts has no scripts/rig-desktop-wait.sh"
	fi
	(cd "$d" && sums *) > "$build/$kind.sums"
done
echo "rig-lock-$commit: $files from $commit; scripts from $scripts ($(git -C "$repo" rev-parse --short=9 "$scripts"))"

# Quoting: for a POSIX shell, and for a PowerShell single-quoted string
q() { printf "'%s'" "$(printf %s "$1" | sed "s/'/'\\\\''/g")"; }
pq() { local sq="'"; printf "'%s'" "${1//$sq/$sq$sq}"; }

# remote <i> <script>: run a script on machine i (bash there; PowerShell on Windows, inside try/catch), stdin closed
remote() {
	local i=$1 script=$2
	if [ "${KIND[i]}" = local ]; then
		bash -c "$script" < /dev/null
	elif [ "${KIND[i]}" = linux ]; then
		"$ssh_cmd" -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "${H[i]}" "bash -c $(q "$script")" < /dev/null
	else
		local enc
		# No progress records: Windows PowerShell writes them to a redirected stderr as CLIXML ("Preparing modules
		# for first use"), which only buries the step's own lines
		enc=$(printf '%s' "\$ProgressPreference = 'SilentlyContinue'
try { \$ErrorActionPreference = 'Stop'
$script
} catch { 'ERROR: ' + \$_; exit 1 }" | iconv -f UTF-8 -t UTF-16LE | base64 | tr -d '\n')
		"$ssh_cmd" -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "${H[i]}" \
			powershell -NoProfile -ExecutionPolicy Bypass -EncodedCommand "$enc" < /dev/null
	fi
}
# A step's output, shown under the machine's name, and its exit as the step printed it ("push.sh exit: N")
show() { printf '%s\n' "$2" | sed "s/^/  [$1] /"; }
exit_of() { printf '%s\n' "$1" | sed -n 's/^push\.sh exit: \([0-9]*\).*/\1/p' | tail -n 1; }
field() { printf '%s\n' "$1" | sed -n "s/^push\\.sh $2: //p" | tail -n 1; }
# Why a rig was busy, in the words of whatever refused: rig.py run or install, or install.sh/.ps1 (an experiment
# machine's idle rule, a held rig, a program using the GPU); else the check's own PENDING line
busy_reason() {
	printf '%s\n' "$1" | sed -E 's/^[0-9:]+ //' | awk '
		/^rig in use outside rig\.py:/ { getline more; sub(/^ +/, "", more); print $0 " " more; found = 1; exit }
		/^(rig\.py (run|install): not now|rig busy: |rig held|a rig\.py run, hold or install|gpu\.lock exists)/ { print; found = 1; exit }
		/^PENDING: / && pending == "" { pending = $0 }
		END { if (!found) print (pending != "" ? pending : "the rig was busy") }'
}

# The steps on Linux (and macOS), in bash
lx_dir='"$HOME"/'$folder
lx_version='v() { sed -n "s/^version: //p" "${RIG_ROOT:-$HOME/sleap-bench}/RIG_INSTALLED" 2> /dev/null; }'
lx_install="$lx_version
echo \"push.sh old: \$(v)\"
bash $lx_dir/install.sh $commit $(q "$owner")
rc=\$?
echo \"push.sh new: \$(v)\"
echo \"push.sh exit: \$rc\""
lx_check() { echo "RIG_OWNER=$(q "$owner") bash $lx_dir/check.sh $commit --hours $(q "$1")
echo \"push.sh exit: \$?\""; }
lx_verify="cd $lx_dir || exit 1
for f in *; do if command -v sha256sum > /dev/null; then sha256sum \"\$f\"; else shasum -a 256 \"\$f\"; fi; done
echo \"push.sh exit: 0\""
lx_clean="rm -rf $lx_dir
echo \"push.sh exit: \$?\""

# The steps on Windows, in PowerShell. The scripts run in a powershell of their own, so this one's 'Stop' doesn't
# reach them, and with 'Continue' around them, so their stderr is shown, not thrown
ps_dir="\$d = Join-Path \$HOME '$folder'"
# V: the installed version, nothing on a machine new to the lock. Test-Path first: Select-String throws for a missing
# file even with -ErrorAction SilentlyContinue
ps_version="\$root = if (\$env:RIG_ROOT) { \$env:RIG_ROOT } else { 'C:\\campy_data\\live' }
function V { \$p = Join-Path \$root 'RIG_INSTALLED'; if (Test-Path -LiteralPath \$p) { \$m = Select-String -LiteralPath \$p -Pattern '^version: (.*)' | Select-Object -First 1; if (\$m) { \$m.Matches[0].Groups[1].Value } } }"
ps_run() {
	echo "\$ErrorActionPreference = 'Continue'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path \$d '$1') $2 2>&1 | ForEach-Object { \"\$_\" }
\$rc = \$LASTEXITCODE
\$ErrorActionPreference = 'Stop'"
}
ps_install="$ps_dir
$ps_version
\"push.sh old: \$(V)\"
$(ps_run install.ps1 "'$commit' $(pq "$owner")")
\"push.sh new: \$(V)\"
\"push.sh exit: \$rc\""
# A check the rig was busy for: is an open campy session panel why? (Read-only; any failure here just means "don't know")
ps_check() { echo "$ps_dir
\$env:RIG_OWNER = $(pq "$owner")
$(ps_run check.ps1 "'$commit' -Hours $(pq "$1")")
if (\$rc -eq 75) {
	try {
		Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { \$_.CommandLine -match 'campy\.session\s+panel' } | ForEach-Object { 'push.sh panel: ' + \$_.ProcessId }
	} catch { 'push.sh panel probe failed: ' + \$_ }
}
\"push.sh exit: \$rc\""; }
ps_verify="$ps_dir
Get-ChildItem -File \$d | ForEach-Object { (Get-FileHash -Algorithm SHA256 \$_.FullName).Hash.ToLower() + '  ' + \$_.Name }
\"push.sh exit: 0\""
ps_clean="$ps_dir
Remove-Item -Recurse -Force \$d
\"push.sh exit: 0\""

if [ $dry = 1 ]; then
	for i in "${!H[@]}"; do
		to=${H[i]}
		[ "${KIND[i]}" = local ] && to="this machine's home folder"
		echo "${NAME[i]} (${KIND[i]}, test hours ${HOURS[i]}): would copy $folder to $to, install as \"$owner\", check, and $([ $keep = 1 ] && echo keep || echo delete) the folder"
	done
	exit 0
fi

# Step 1's copy: tar over ssh into the home folder, then every file's sha256 compared with what was sent
copy() {
	local i=$1 n out want got
	want=$(sort "$build/${OSK[i]}.sums")
	for n in $(seq 1 "$tries"); do
		if [ "${KIND[i]}" = local ]; then
			(cd "$build/${OSK[i]}" && COPYFILE_DISABLE=1 tar --no-xattrs -cf - "$folder") | (cd "$HOME" && tar -xf -)
		else
			(cd "$build/${OSK[i]}" && COPYFILE_DISABLE=1 tar --no-xattrs -cf - "$folder") \
				| "$ssh_cmd" -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=15 "${H[i]}" tar -xf -
		fi
		if [ "${OSK[i]}" = linux ]; then out=$(remote "$i" "$lx_verify" 2>&1); else out=$(remote "$i" "$ps_verify" 2>&1); fi
		# Only the files sent: a kept folder also has check-logs
		got=$(printf '%s\n' "$out" | tr -d '\r' | grep -E '^[0-9a-f]{64}  ' \
			| awk 'NR == FNR { sent[$2] = 1; next } ($2 in sent)' "$build/${OSK[i]}.sums" - | sort)
		if [ "$got" = "$want" ]; then
			echo "  [${NAME[i]}] copied $folder (try $n)"
			return 0
		fi
		echo "  [${NAME[i]}] copy $n of $tries didn't arrive whole$([ "$n" -lt "$tries" ] && echo ", trying again in ${pause}s")"
		[ "$n" -lt "$tries" ] && sleep "$pause"
	done
	return 1
}

# Each machine's state: the step it is at, and what the table will say
STEP=() OLD=() NEW=() VERDICT=() FOLDER=() RESULT=() BUSY=()
for i in "${!H[@]}"; do STEP[i]=copy OLD[i]="?" NEW[i]= VERDICT[i]= FOLDER[i]="not copied" RESULT[i]= BUSY[i]=; done

# advance <i>: carry machine i on until it is done (0), or its rig is held or busy (75)
advance() {
	local i=$1 out rc line cpu
	while :; do
		case ${STEP[i]} in
			copy)
				echo "${NAME[i]}: copying $folder"
				if ! copy "$i"; then
					VERDICT[i]="not installed: the copy failed $tries times" RESULT[i]=failed FOLDER[i]="partial, kept" STEP[i]=done
					return 0
				fi
				FOLDER[i]=kept STEP[i]=install ;;
			install)
				echo "${NAME[i]}: installing"
				if [ "${OSK[i]}" = linux ]; then out=$(remote "$i" "$lx_install" 2>&1); else out=$(remote "$i" "$ps_install" 2>&1); fi
				out=$(printf '%s\n' "$out" | tr -d '\r')
				show "${NAME[i]}" "$out"
				rc=$(exit_of "$out")
				# The version before the first install that answered ("none": no RIG_INSTALLED; "?": never reached)
				if [ "${OLD[i]}" = "?" ] && printf '%s\n' "$out" | grep -q '^push\.sh old: '; then
					OLD[i]=$(field "$out" old) && OLD[i]=${OLD[i]:-none}
				fi
				if [ "$rc" = 0 ]; then
					NEW[i]=$(field "$out" new) STEP[i]=check
				elif [ "$rc" = 75 ]; then
					BUSY[i]=$(busy_reason "$out")
					return 75
				else
					VERDICT[i]="not installed: $(printf '%s\n' "$out" | grep -m1 '^ERROR: ' || echo "install exit ${rc:-?, no answer}")"
					RESULT[i]=failed STEP[i]=done
					return 0
				fi ;;
			check)
				echo "${NAME[i]}: checking (test hours ${HOURS[i]})"
				if [ "${OSK[i]}" = linux ]; then out=$(remote "$i" "$(lx_check "${HOURS[i]}")" 2>&1); else out=$(remote "$i" "$(ps_check "${HOURS[i]}")" 2>&1); fi
				out=$(printf '%s\n' "$out" | tr -d '\r')
				show "${NAME[i]}" "$out"
				rc=$(exit_of "$out")
				if [ "$rc" = 75 ] && printf '%s\n' "$out" | grep -q '^PENDING: .* is outside'; then
					VERDICT[i]="PENDING: outside its test hours (${HOURS[i]})" RESULT[i]=pending STEP[i]=done
					# A panel open now will likely still be open then (README.md step 3): say so, for the later check
					if printf '%s\n' "$out" | grep -q '^push\.sh panel: '; then
						VERDICT[i]="${VERDICT[i]}; campy panel open now (pid $(field "$out" panel))"
					fi
					return 0
				elif [ "$rc" = 75 ] && printf '%s\n' "$out" | grep -q '^PENDING: the rig was busy' \
						&& printf '%s\n' "$out" | grep -q '^push\.sh panel: '; then
					# It would stay busy: README.md step 3. Running the check beside it is the owner's call
					VERDICT[i]="PENDING: campy panel open (pid $(field "$out" panel)); RIG_ALLOW=gpu for the check needs the owner's OK"
					RESULT[i]=pending STEP[i]=done
					return 0
				elif [ "$rc" = 75 ]; then
					BUSY[i]=$(busy_reason "$out")
					return 75
				elif [ "$rc" = 0 ]; then
					# The run log's last line, as check.sh prints it (shown in full above): its verdict, and a CPU held
					# below its top clock if the line says so, since that run's timings don't compare with others
					line=$(printf '%s\n' "$out" | grep -E '^([0-9:]+ )?RIG_[A-Z_]+' | tail -n 1)
					VERDICT[i]=$(printf '%s\n' "$line" | grep -oE 'RIG_[A-Z_]+' | head -n 1)
					cpu=$(printf '%s\n' "$line" | grep -oE 'CPU (boost off|turbo off|top clock lowered)[^;(),]*' | head -n 1 | sed 's/ *$//')
					[ -n "$cpu" ] && VERDICT[i]="${VERDICT[i]} ($cpu)"
					VERDICT[i]=${VERDICT[i]:-"check exit 0, no verdict in its log"} STEP[i]=clean
				else
					VERDICT[i]=$(printf '%s\n' "$out" | grep -m1 -E '^(FAILED|ERROR): ' || echo "check exit ${rc:-?, no answer}")
					RESULT[i]=failed STEP[i]=done
					return 0
				fi ;;
			clean)
				RESULT[i]=done STEP[i]=done
				if [ $keep = 0 ]; then
					if [ "${OSK[i]}" = linux ]; then out=$(remote "$i" "$lx_clean" 2>&1); else out=$(remote "$i" "$ps_clean" 2>&1); fi
					out=$(printf '%s\n' "$out" | tr -d '\r')
					if [ "$(exit_of "$out")" = 0 ]; then FOLDER[i]=removed; else FOLDER[i]="kept (removing failed)"; show "${NAME[i]}" "$out"; fi
				fi
				return 0 ;;
			done) return 0 ;;
		esac
	done
}

start=$SECONDS
while :; do
	waiting=()
	for i in "${!H[@]}"; do
		[ "${STEP[i]}" = done ] && continue
		advance "$i"
		[ $? = 75 ] && waiting+=("$i")
	done
	[ ${#waiting[@]} -eq 0 ] && break
	if [ $((SECONDS - start + poll)) -gt $((wait_min * 60)) ]; then
		for i in "${waiting[@]}"; do
			VERDICT[i]="PENDING: rig busy for ${wait_min} min (${BUSY[i]})" RESULT[i]=pending
			[ "${STEP[i]}" = install ] && VERDICT[i]="not installed, ${VERDICT[i]}"
			STEP[i]=done
		done
		break
	fi
	for i in "${waiting[@]}"; do echo "${NAME[i]}: ${BUSY[i]}; trying again in ${poll}s"; done
	sleep "$poll"
done

# The table
version() {
	local i=$1
	if [ -z "${NEW[i]}" ]; then echo "${OLD[i]} (unchanged)"
	elif [ "${OLD[i]}" = "${NEW[i]}" ]; then echo "${NEW[i]} (already)"
	else echo "${OLD[i]} -> ${NEW[i]}"; fi
}
row() { printf '| %-*s | %-*s | %-*s | %-*s |\n' "$w1" "$1" "$w2" "$2" "$w3" "$3" "$w4" "$4"; }
w1=7 w2=7 w3=5 w4=6
for i in "${!H[@]}"; do
	v=$(version "$i")
	[ ${#NAME[i]} -gt $w1 ] && w1=${#NAME[i]}
	[ ${#v} -gt $w2 ] && w2=${#v}
	[ ${#VERDICT[i]} -gt $w3 ] && w3=${#VERDICT[i]}
	[ ${#FOLDER[i]} -gt $w4 ] && w4=${#FOLDER[i]}
done
dash() { printf '%*s' "$1" '' | tr ' ' -; }
echo
echo "rig-lock $commit"
row Machine Version Check Folder
echo "|-$(dash "$w1")-|-$(dash "$w2")-|-$(dash "$w3")-|-$(dash "$w4")-|"
status=0
for i in "${!H[@]}"; do
	row "${NAME[i]}" "$(version "$i")" "${VERDICT[i]}" "${FOLDER[i]}"
	case ${RESULT[i]} in
		failed) status=1 ;;
		pending) [ $status = 0 ] && status=75 ;;
	esac
done
for i in "${!H[@]}"; do
	[ "${RESULT[i]}" = pending ] || continue
	echo "Pending: ${NAME[i]}: not done until its check runs. Its $folder is kept: inside its test hours (${HOURS[i]}), run push.sh $commit for it again, or on it (a scheduled task will do):"
	if [ "${OSK[i]}" = windows ]; then
		echo "    powershell -NoProfile -ExecutionPolicy Bypass -File \$HOME\\$folder\\check.ps1 $commit -Hours ${HOURS[i]}"
		echo "  then, once it has run: Remove-Item -Recurse -Force \$HOME\\$folder"
	else
		echo "    bash ~/$folder/check.sh $commit --hours ${HOURS[i]}"
		echo "  then, once it has run: rm -rf ~/$folder"
	fi
done
exit $status
