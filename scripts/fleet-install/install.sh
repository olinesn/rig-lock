#!/bin/bash
# install.sh <commit> <owner>: install the rig lock from this folder on a Linux or macOS machine.
#
# This folder is ~/rig-lock-<commit>: the lock's seven files copied from that commit of olinesn/rig-lock, and
# this script (README.md here). It refuses, changing nothing (exit 75), while the rig is held or a rig.py run,
# hold or install runs or waits, checked without starting Python; then runs rig.py install --commit <commit>,
# which takes the rig without waiting and refuses the same way.
#
#   RIG_ROOT    the lock's folder (default ~/sleap-bench)
#   RIG_PYTHON  the Python to run rig.py with (default /usr/bin/python3)
# Exit: rig.py install's (0 installed or already this one), 75 the rig busy, 2 wrong arguments.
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
echo "install exit $rc"
"$py" "$root/rig.py" status 2>&1 | sed -n 2p
grep -E "^(backup|previous):" "$root/RIG_INSTALLED" 2> /dev/null
exit $rc
