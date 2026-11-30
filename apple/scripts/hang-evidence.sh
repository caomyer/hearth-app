#!/bin/bash
# What a UI test run that stopped answering leaves to read, for CI's apple job when it fails or
# is cancelled: every Hearth crash and hang report; what is still running; where each live
# Hearth is; and what was logged by Hearth, and of launching it, over the last 40 minutes. A
# launch that never returns leaves no report of its own, so the rest is its evidence.
#
# Only names, ids and states of processes are printed, never their arguments or environment,
# and the log only Hearth's own process and subsystem and what runningboardd says of its
# bundle, bounded in time and in lines.
set -uo pipefail
shopt -s nullglob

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
    | grep -E " (Hearth|python3[.0-9]*|xctest|testmanagerd|HearthUITests-Runner)$" || true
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
