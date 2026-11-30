#!/bin/bash
# Runs CI's UI tests and watches them: the command given, its output both to the job's log and
# to <evidence>/ui-tests.log, which is how the watcher knows they still make progress.
#
#   apple/scripts/ui-tests.sh <evidence-dir> <window-server-probe> -- xcodebuild test ...
#
# When the log has not grown for STALL seconds (20), the watcher takes evidence of that stall
# once: a sample of every live Hearth and an answer, within PROBE_LIMIT seconds (10), from the
# window-server probe, a process that is not Hearth. At most STALLS stalls (5) are taken. When
# the log has not grown for GIVE_UP seconds (180), the tests are stopped and the run is
# classified by one last probe:
#
# - it did not answer: the runner's window server stopped answering. Exit 75, and
#   <evidence>/environmental says so, which the "Re-run what the runner broke" workflow reads
#   to run the apple job again, once, on a fresh runner.
# - it answered: Hearth stopped answering while the window server still did, an app hang.
#   Exit 76, never re-run.
#
# Otherwise the exit status is the command's. Only process names and ids are written, never a
# command line or an environment, which here holds a fixture's password.
set -uo pipefail

evidence=$1
probe=$2
shift 2
[[ ${1:-} == -- ]] && shift
STALL=${STALL:-20}
GIVE_UP=${GIVE_UP:-180}
STALLS=${STALLS:-5}
PROBE_LIMIT=${PROBE_LIMIT:-10}

mkdir -p "$evidence"
log=$evidence/ui-tests.log
: > "$log"

# The probe, stopped when it does not answer in time, which is said as 142.
ask_window_server() {
    perl -e '
        my $limit = shift;
        my $pid = fork // exit 1;
        exec @ARGV or exit 127 unless $pid;
        local $SIG{ALRM} = sub { kill "KILL", $pid; waitpid $pid, 0; exit 142 };
        alarm $limit;
        waitpid $pid, 0;
        exit($? >> 8);
    ' "$PROBE_LIMIT" "$probe" > "$1" 2>&1
    echo $? > "$1.status"
}

# Every live Hearth on CI's runner, which runs nothing else; anywhere else only those named in
# WATCH_PIDS, so a run beside a Hearth someone is using never samples or stops it.
hearths() {
    if [[ ${CI:-} == true ]]; then pgrep -x Hearth; else echo "${WATCH_PIDS:-}"; fi
}

hung() { [[ $(cat "$1.status" 2>/dev/null) == 142 ]]; }

take_stall() {
    local dir=$evidence/stall-$1
    mkdir -p "$dir"
    echo "::warning::the UI tests have shown no progress for ${STALL}s (stall $1); evidence in the artifact"
    for pid in $(hearths); do
        sample "$pid" 2 -mayDie > "$dir/hearth-$pid.txt" 2>&1 || true
    done
    ask_window_server "$dir/probe.txt"
    if hung "$dir/probe.txt"; then
        echo "stall $1: the window server probe did not answer within ${PROBE_LIMIT}s"
    else
        echo "stall $1: $(head -n 1 "$dir/probe.txt")"
    fi
}

"$@" > >(tee "$log") 2>&1 &
tests=$!

size=0
quiet=0
stalls=0
taken=0
while kill -0 "$tests" 2> /dev/null; do
    # Polled every five seconds, the grain of every interval above.
    sleep 5
    now=$(stat -f %z "$log")
    if (( now != size )); then
        size=$now
        quiet=0
        taken=0
        continue
    fi
    (( quiet += 5 ))
    if (( quiet >= STALL && ! taken && stalls < STALLS )); then
        (( stalls += 1 ))
        taken=1
        take_stall "$stalls"
    fi
    if (( quiet >= GIVE_UP )); then
        kill -TERM "$tests" 2> /dev/null
        for pid in $(hearths); do kill -TERM "$pid" 2> /dev/null; done
        wait "$tests" 2> /dev/null
        ask_window_server "$evidence/probe-at-the-end.txt"
        if hung "$evidence/probe-at-the-end.txt"; then
            echo "the runner's window server stopped answering (environmental)" | tee "$evidence/environmental"
            echo "::error::the runner's window server stopped answering (environmental): the UI tests made no progress for ${GIVE_UP}s and a process that is not Hearth got no answer from it either"
            exit 75
        fi
        echo "::error::Hearth stopped answering (an app hang): the UI tests made no progress for ${GIVE_UP}s while the window server still answered; Hearth's samples are in the evidence"
        exit 76
    fi
done
wait "$tests"
