#!/bin/bash
# Runs a command that fetches over the network until it succeeds, at most TRIES times (4),
# waiting 15, 30, then 60 seconds between tries, so one DNS blip or dropped connection on a
# CI runner does not fail the job. Only for setting up: never around a test, whose failure
# must stay a failure.
#
#   apple/scripts/retry.sh <command> [<argument>...]
#
# The exit status is the last try's.
set -uo pipefail

TRIES=${TRIES:-4}
wait=15
try=1
while true; do
    "$@"
    status=$?
    (( status == 0 )) && exit 0
    if (( try >= TRIES )); then
        echo "::error::$1 failed $TRIES times, the last with status $status"
        exit "$status"
    fi
    echo "::warning::$1 failed with status $status (try $try of $TRIES); trying again in ${wait}s"
    sleep "$wait"
    (( try += 1, wait *= 2 ))
done
