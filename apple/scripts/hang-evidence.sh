#!/bin/bash
# What a UI test run that stopped answering leaves to read, for CI's apple job when it fails or
# is cancelled: every Hearth crash and hang report; what is still running; where each live
# Hearth is; and what was logged by Hearth, and of launching it, over the last 40 minutes. A
# launch that never returns leaves no report of its own, so the rest is its evidence.
#
#   apple/scripts/hang-evidence.sh [<evidence-dir>]
#
# With a directory, the larger evidence of the machine itself is written there too, for the
# job to keep as an artifact: a spindump of every process (or, where spindump is refused, a
# sample of the window server), the login session's launchd state, power assertions, the
# displays, and a wider log of the window server and the services a launch goes through.
#
# Only names, ids and states of processes are printed, never their arguments or environment,
# and the logs only the processes named, bounded in time and in lines.
set -uo pipefail
shopt -s nullglob
evidence=${1:-}

for report in ~/Library/Logs/DiagnosticReports/Hearth* /Library/Logs/DiagnosticReports/Hearth*; do
    echo "::group::$report"
    head -c 200000 "$report"
    echo "::endgroup::"
done

echo "::group::What is still running"
# The executable's own name, never its path, its arguments or its environment.
ps -axo pid=,ppid=,stat=,etime=,comm= \
    | awk '{ path = $5; for (i = 6; i <= NF; i++) path = path " " $i
             n = split(path, part, "/"); print $1, $2, $3, $4, part[n] }' \
    | grep -E " (Hearth|python3[.0-9]*|xctest|testmanagerd|HearthUITests-Runner|WindowServer|loginwindow)$" || true
echo "::endgroup::"

for pid in $(pgrep -x Hearth); do
    echo "::group::Where Hearth $pid is"
    sample "$pid" 3 -mayDie 2>&1 | head -c 200000 || true
    echo "::endgroup::"
done

echo "::group::What Hearth logged, and what was logged of launching it"
log show --last 40m --style compact --info \
    --predicate 'process == "Hearth" OR subsystem == "dev.hearth.Hearth" OR (process == "runningboardd" AND eventMessage CONTAINS "dev.hearth.Hearth")' \
    2>&1 | tail -n 600 || true
echo "::endgroup::"

[[ -n $evidence ]] || exit 0
mkdir -p "$evidence"

echo "::group::The machine, into the evidence"
# Every process's stacks at once, the window server's among them: whether it was itself stuck.
if sudo -n spindump -notarget 10 -file "$evidence/spindump.txt" > /dev/null 2>&1; then
    echo "spindump: written"
else
    echo "spindump refused; sampling the window server instead"
    sudo -n sample WindowServer 3 -file "$evidence/windowserver-sample.txt" > /dev/null 2>&1 \
        || echo "the window server could not be sampled"
fi
# The login session's services and their states, never their environments.
launchctl print "gui/$(id -u)" 2>&1 \
    | grep -E '^\s*(state|pid|domain|name|active count|on-demand|last exit code) =|^\S.* = \{$' \
    | head -n 2000 > "$evidence/launchctl-gui.txt" || true
pmset -g assertions > "$evidence/pmset-assertions.txt" 2>&1 || true
system_profiler SPDisplaysDataType > "$evidence/displays.txt" 2>&1 || true
log show --last 40m --style compact --info \
    --predicate 'process == "WindowServer" OR process == "loginwindow" OR process == "launchservicesd" OR process == "testmanagerd" OR subsystem == "com.apple.SkyLight" OR process == "Hearth" OR subsystem == "dev.hearth.Hearth"' \
    2>&1 | tail -n 20000 > "$evidence/log-wide.txt" || true
ls -l "$evidence"
echo "::endgroup::"
