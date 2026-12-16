#!/bin/bash
# install.sh <commit> <owner>: install the rig lock from this folder on a Linux or macOS machine.
#
# This folder is ~/rig-lock-<commit>: the lock's eight files copied from that commit of olinesn/rig-lock, this
# script and rig-desktop-wait.sh (README.md here). It refuses, changing nothing (exit 75), while the rig is held or
# a rig.py run, hold or install runs or waits, checked without starting Python; then runs rig.py install --commit
# <commit>, which takes the rig without waiting and refuses the same way. Once that has installed the lock (or found
# it installed already), it puts rig-desktop-wait.sh, the waiter for rig_desktop.ps1's runs, in the lock's folder
# beside it. The waiter isn't one of the lock's eight files, so it isn't in the lock's version.
#
#   RIG_ROOT    the lock's folder (default ~/sleap-bench)
#   RIG_PYTHON  the Python to run rig.py with (default /usr/bin/python3)
# Exit: rig.py install's (0 installed or already this one), 75 the rig busy, 2 wrong arguments or no
# rig-desktop-wait.sh here, 1 the waiter couldn't be put in the lock's folder (the lock itself is installed).
usage() {
	echo "usage: install.sh <commit> <owner>   run from ~/rig-lock-<commit>, a copy of that commit's lock files" >&2
	exit 2
}
[ $# -eq 2 ] && [ -n "$2" ] || usage
commit=$1 owner=$2
if ! [[ $commit =~ ^[0-9a-f]{7,40}$ ]]; then
	echo "install.sh: '$commit' is not a commit (7 to 40 hex digits)" >&2
	exit 2
fi
here=$(cd "$(dirname "$0")" && pwd)
if [ "$(basename "$here")" != "rig-lock-$commit" ]; then
	echo "install.sh: this folder is $(basename "$here"), not rig-lock-$commit: are these that commit's files?" >&2
	exit 2
fi
waiter=rig-desktop-wait.sh
if [ ! -f "$here/$waiter" ]; then
	echo "install.sh: no $waiter in $here: copy scripts/$waiter from main into it too (README.md, step 1)" >&2
	exit 2
fi
root=${RIG_ROOT:-$HOME/sleap-bench}
py=${RIG_PYTHON:-/usr/bin/python3}
if command -v flock > /dev/null && [ -e "$root/.rig.lock" ] && ! flock -n -s "$root/.rig.lock" true; then
	echo "rig held: not installing"
	exit 75
fi
if pgrep -f "[r]ig.py (run|hold|install)" > /dev/null; then
	echo "a rig.py run, hold or install runs or waits: not installing"
	exit 75
fi
"$py" "$here/rig.py" install --commit "$commit" --owner "$owner"
rc=$?
if [ $rc -eq 0 ]; then
	# Written beside the old one, then renamed over it: a waiter running now (bash reads its script as it goes) keeps
	# reading the old file, and nothing ever sees half of the new one
	if cp "$here/$waiter" "$root/$waiter.new" && chmod 755 "$root/$waiter.new" && mv -f "$root/$waiter.new" "$root/$waiter"; then
		echo "$waiter installed: $root/$waiter"
	else
		rm -f "$root/$waiter.new"
		echo "install.sh: $waiter could NOT be put in $root (the lock is installed)" >&2
		rc=1
	fi
fi
echo "install exit $rc"
"$py" "$root/rig.py" status 2>&1 | sed -n 2p
grep -E "^(backup|previous):" "$root/RIG_INSTALLED" 2> /dev/null
exit $rc
