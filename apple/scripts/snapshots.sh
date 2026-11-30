#!/bin/zsh
# Draws every state of the app that docs/experience.md audits, on the invented sample, at
# 1200x760 and 1000x640, light and dark, into the directory given, through a debug build's
# `-snapshot` (apple/README.md). Each state is its own launch of the app, which quits once it has
# drawn its window, so a copy of the app someone is using is never touched.
#
#   apple/scripts/snapshots.sh <out-dir> <path to a Debug Hearth.app> [state-name ...]
#
# Writes <out-dir>/<state>-<width>x<height>-<light|dark>.png, and beside it any window of its
# own a state opens, such as Settings. With state names, draws only those.
#
# A state marked `-household` is drawn on an invented household on disk rather than the sample,
# signed in as Avery: the one `tests.native.edited` writes, whose own ledger was brought in and
# changed by both members, given as HEARTH_SNAPSHOT_HOUSEHOLD with its password as
# HEARTH_SNAPSHOT_PASSWORD. Without them those states are skipped, and said so.
set -euo pipefail

if (( $# < 2 )); then
    print -u2 "usage: $0 <out-dir> <Hearth.app> [state-name ...]"
    exit 2
fi
out=${1:A}
app=${2:A}
shift 2
repo=${0:A:h:h:h}
if [[ $out == $repo || $out == $repo/* ]]; then
    print -u2 "snapshots go outside the repository, not into $out"
    exit 2
fi
mkdir -p $out

# Name, then the launch arguments that reach it. The sample stands on one day, so every
# snapshot is of the same books.
states=(
    overview            "-startScreen overview"
    sync                "-startScreen overview -showSync YES"
    settings            "-startScreen settings"
    review              "-startScreen review"
    review-one-by-one   "-startScreen review -reviewView oneByOne"
    review-row          "-startScreen review:row:Greenleaf_Market"
    review-choose       "-startScreen review:choose:Kibble_Co"
    review-first        "-startScreen review -firstReview YES"
    review-where        "-startScreen review:where -firstReview YES"
    transactions        "-startScreen transactions"
    transaction         "-startScreen transaction:Greenleaf_Market"
    transaction-split   "-startScreen transaction:Example_Employer"
    edit                "-startScreen edit:Greenleaf_Market"
    edit-split          "-startScreen edit:Greenleaf_Market -editState split"
    edit-warning        "-startScreen edit:Kibble_Co -editState warning"
    edit-refused        "-startScreen edit:Greenleaf_Market -editState refused"
    review-edit         "-startScreen review:edit:Greenleaf_Market"
    edit-history        "-household -startScreen edit:Joint_dinner_Zq"
    transactions-find   "-startScreen transactions:find:market"
    holdings            "-startScreen holdings"
    holdings-cost       "-startScreen holdings -holdings.atCost YES"
    holding             "-startScreen holding:INTX"
    summary             "-startScreen statements:summary"
    summary-tax         "-startScreen statements:summary -spending.includesTax YES"
    summary-2025        "-startScreen statements:summary -statementsPeriod 2025"
    income              "-startScreen statements:income"
    income-quarter      "-startScreen statements:income -statementsColumns quarter"
    balance             "-startScreen statements:balance"
    balance-cost        "-startScreen statements:balance -statementsValuation cost"
    years               "-startScreen statements:years"
    accounts            "-startScreen accounts"
    accounts-many       "-startScreen accounts -sampleMany YES"
    accounts-collapsed  "-startScreen accounts -sampleMany YES -accountsCollapsed YES"
    accounts-filtered   "-startScreen accounts -sampleMany YES -accountsFilter Birch"
    accounts-quiet      "-startScreen accounts -sampleMany YES -accountsShowQuiet YES"
    overview-widest     "-startScreen overview -sidebarWidth 240"
    summary-widest      "-startScreen statements:summary -sidebarWidth 240"
    account             "-startScreen account:Everyday_checking"
    account-card        "-startScreen account:Rewards_card"
    account-brokerage   "-startScreen account:Individual_brokerage"
    account-joint       "-startScreen account:Joint_checking"
    account-joint-blake "-startScreen account:Joint_checking -sampleAs blake"
)
wanted=("$@")

for (( i = 1; i <= ${#states}; i += 2 )); do
    name=${states[i]}
    if (( ${#wanted} )) && (( ! ${wanted[(Ie)$name]} )); then continue; fi
    # Underscores stand for the spaces of a payee or an account's name.
    args=(${=states[i+1]})
    args=(${args//_/ })
    books=(-openBooks sample -askAboutLedger NO -sampleAsOf 2026-11-20)
    env=()
    if (( ${args[(Ie)-household]} )); then
        if [[ -z ${HEARTH_SNAPSHOT_HOUSEHOLD:-} || -z ${HEARTH_SNAPSHOT_PASSWORD:-} ]]; then
            print -u2 "$name: skipped, as HEARTH_SNAPSHOT_HOUSEHOLD and HEARTH_SNAPSHOT_PASSWORD are not set"
            continue
        fi
        args=(${args:#-household})
        books=(-openBooks own -signInAs avery -askAboutLedger NO)
        env=(--env HEARTH_DATA_DIR=$HEARTH_SNAPSHOT_HOUSEHOLD --env HEARTH_SIGN_IN_PASSWORD=$HEARTH_SNAPSHOT_PASSWORD)
    fi
    for size in 1200x760 1000x640; do
        for look in light dark; do
            file=$out/$name-$size-$look.png
            rm -f $file
            # Launched as a new instance, in the background, so it never takes the front from
            # whoever is at the Mac; a state that fails to draw within its time is said and
            # skipped, never waited on.
            open -n -g "${env[@]}" $app --args "${books[@]}" \
                -windowSize $size -appearance $look -snapshot $file -snapshotAfter 12 "${args[@]}"
            for _ in {1..60}; do
                sleep 0.5
                pgrep -f -- "-snapshot $file" >/dev/null || break
            done
            if pgrep -f -- "-snapshot $file" >/dev/null; then
                pkill -f -- "-snapshot $file" || true
                print -u2 "$name at $size, $look: did not finish"
            fi
            [[ -f $file ]] && print $file
        done
    done
done
