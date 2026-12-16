#!/bin/bash
# check.sh <commit> [--hours HH:MM-HH:MM[,...]|any]: after install.sh, check the installed lock on a Linux or
# macOS machine: that it is this folder's copy (rig.py install --check), and so is the lock's folder's
# rig-desktop-wait.sh; then that it runs a 4 s job (rig.py run --no-wait), whose log's verdict it prints.
#
# --hours: when this machine may run tests (a range may wrap past midnight, as experiment.json's "hours").
# Outside them it runs nothing and says PENDING (exit 75); so it does while the rig is busy. A pending check is
# run again later: keep this folder until it has run.
#
#   RIG_ROOT    the lock's folder (default ~/sleap-bench)
#   RIG_PYTHON  the Python to run rig.py with (default /usr/bin/python3)
#   RIG_CHECK_NOW  HH:MM to take as the time now (for the tests)
# Exit: rig.py run's (the job's: 0), 75 pending, 3 the installed copy (or waiter) isn't this folder's, 2 wrong
# arguments or no waiter in this folder.
usage() {
	echo "usage: check.sh <commit> [--hours HH:MM-HH:MM[,...]|any]   run from ~/rig-lock-<commit>" >&2
	exit 2
}
[ $# -ge 1 ] || usage
commit=$1
shift
hours=any
while [ $# -gt 0 ]; do
	case $1 in
		--hours) [ $# -ge 2 ] || usage; hours=$2; shift 2 ;;
		*) usage ;;
	esac
done
if ! [[ $commit =~ ^[0-9a-f]{7,40}$ ]]; then
	echo "check.sh: '$commit' is not a commit (7 to 40 hex digits)" >&2
	exit 2
fi
range='([01]?[0-9]|2[0-3]):[0-5][0-9]-([01]?[0-9]|2[0-3]):[0-5][0-9]'
if [ "$hours" != any ] && ! [[ $hours =~ ^$range(,$range)*$ ]]; then
	echo "check.sh: --hours '$hours' is not HH:MM-HH:MM[,...] or any" >&2
	exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
if [ "$(basename "$here")" != "rig-lock-$commit" ]; then
	echo "check.sh: this folder is $(basename "$here"), not rig-lock-$commit" >&2
	exit 2
fi
waiter=rig-desktop-wait.sh
if [ ! -f "$here/$waiter" ]; then
	echo "check.sh: no $waiter in $here: copy scripts/$waiter from main into it too (README.md, step 1)" >&2
	exit 2
fi
minutes() { echo $((10#${1%%:*} * 60 + 10#${1##*:})); }
in_hours() {
	[ "$hours" = any ] && return 0
	local t part a b
	t=$(minutes "$1")
	for part in ${hours//,/ }; do
		a=$(minutes "${part%-*}") b=$(minutes "${part#*-}")
		if [ "$a" -le "$b" ]; then
			[ "$t" -ge "$a" ] && [ "$t" -lt "$b" ] && return 0
		else
			{ [ "$t" -ge "$a" ] || [ "$t" -lt "$b" ]; } && return 0
		fi
	done
	return 1
}
now=${RIG_CHECK_NOW:-$(date +%H:%M)}
if ! in_hours "$now"; then
	echo "PENDING: $now is outside this machine's test hours ($hours); run check.sh again inside them"
	exit 75
fi
root=${RIG_ROOT:-$HOME/sleap-bench}
py=${RIG_PYTHON:-/usr/bin/python3}
if command -v flock > /dev/null && [ -e "$root/.rig.lock" ] && ! flock -n -s "$root/.rig.lock" true; then
	echo "PENDING: the rig is held; run check.sh again when it is free"
	exit 75
fi
if ! "$py" "$here/rig.py" install --check > /dev/null; then
	echo "FAILED: the installed lock in $root isn't this folder's (rig.py install --check)"
	exit 3
fi
# The waiter for rig_desktop.ps1's runs is outside the lock's version, so install --check can't see it: compare it
# here. rig.py install leaves it as it was, so a machine updated that way since install.sh has an older one, or none
if ! cmp -s "$here/$waiter" "$root/$waiter" || [ ! -x "$root/$waiter" ]; then
	echo "FAILED: $root/$waiter isn't this folder's (missing, different or not executable): run install.sh again"
	exit 3
fi
logs="$here/check-logs"
"$py" "$root/rig.py" run --no-wait --log-dir "$logs" "${RIG_OWNER:-rig-lock install check}" check -- sleep 4
rc=$?
if [ $rc -eq 75 ]; then
	echo "PENDING: the rig was busy; run check.sh again when it is free"
	exit 75
fi
echo "check exit $rc"
tail -n 2 "$logs/check.rig.log" 2> /dev/null
exit $rc
