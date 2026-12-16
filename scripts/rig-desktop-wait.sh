#!/bin/bash
# rig-desktop-wait.sh <ssh host> <done file> [minutes]: wait for a rig_desktop.ps1 run's done file on a Windows machine,
# then print it and exit with the run's exit code (its exit= line). It looks once a minute, each time over an ssh
# connection of its own, so a dropped connection only delays it. The done file is named by the run's id, which is new
# at every start (rig_desktop.ps1 prints the path as it starts the run), so an older run's can't be taken for it; and
# it is written whole or not at all, so once it is there the run has ended.
#
#   scripts/rig-desktop-wait.sh <host> 'C:\tests\x\job.20261215-231502-a3f9.done' 90
#
#   RIG_WAIT_EVERY  seconds between looks (default 60)
# Exit: the run's exit code (1 if it isn't one of 0-255), 69 no done file after [minutes] (default 180), 2 wrong
# arguments. 69 (sysexits' EX_UNAVAILABLE, as rig.py's 75 is EX_TEMPFAIL) is none of rig_desktop.ps1's own codes
# (0-2, 10-19, 75, 124: 124 is a run ended at its -TimeLimit), so a run that came to its time limit and a waiter
# that stopped waiting don't look alike.
set -u
usage() { echo "usage: rig-desktop-wait.sh <ssh host> <done file> [minutes]" >&2; exit 2; }
[ $# -ge 2 ] && [ $# -le 3 ] || usage
host=$1
done_file=$2
minutes=${3:-180}
[[ $minutes =~ ^[0-9]+$ ]] || usage
[[ $done_file == *.done ]] || { echo "rig-desktop-wait.sh: $done_file is not a .done file" >&2; exit 2; }
every=${RIG_WAIT_EVERY:-60}
echo "$(date '+%I:%M %p') waiting for $done_file on $host (at most $minutes min)"
start=$SECONDS
while :; do
	# type: cmd's, or Get-Content's alias in PowerShell, whichever the machine's ssh shell is
	text=$(ssh -n -o BatchMode=yes -o ConnectTimeout=20 "$host" "type \"$done_file\"" 2>/dev/null | tr -d '\r')
	if [[ $text == *exit=* ]]; then
		printf '%s\n' "$text"
		code=$(printf '%s\n' "$text" | sed -n 's/^exit=//p' | head -1)
		if [[ $code =~ ^[0-9]+$ ]] && ((code <= 255)); then exit "$code"; fi
		exit 1
	fi
	if ((SECONDS - start >= minutes * 60)); then
		echo "rig-desktop-wait.sh: no $done_file after $minutes min" >&2
		exit 69
	fi
	sleep "$every"
done
