#!/bin/zsh
# Draws every state of the app that docs/experience.md audits, on the invented sample, at
# 1200x760 and 1000x640, light and dark, into the directory given, through a debug build's
# `-snapshot` (apple/README.md). Each state is its own launch of the app, which quits once it has
# drawn its window, so a copy of the app someone is using is never touched.
#
# The app's own executable is run directly, never through `open` or its bundle id, either of
# which can start another copy of Hearth that Launch Services knows by the same id; and the
# process that ran is checked to be the very file given, or the script stops. The window opens
# with its sidebar at its own width, whatever a last run remembered.
#
#   apple/scripts/snapshots.sh <out-dir> <path to a Debug Hearth.app> [state-name ...]
#
# Writes <out-dir>/<state>-<width>x<height>-<light|dark>.png, and beside it any window of its
# own a state opens, such as Settings. With state names, draws only those.
#
# A state marked `-household` is drawn on an invented household on disk rather than the sample,
# signed in as Avery: the one `tests.native.edited` writes, whose own ledger was brought in and
# changed by both members, given as HEARTH_SNAPSHOT_HOUSEHOLD with its password as
# HEARTH_SNAPSHOT_PASSWORD. One marked `-fixture` is drawn on the household
# `tests.native.on_disk` writes, whose bank sent a transfer to an account nobody connected, given
# as HEARTH_SNAPSHOT_FIXTURE with the same password, a fresh copy of it for every launch, as a
# state may change it, such as one that starts its categories from a set. One marked `-unusual` is drawn on the
# household `tests.native.unusual` writes, whose Review holds the rows the sample has none of,
# given as HEARTH_SNAPSHOT_UNUSUAL, signed in as Avery with the password that module names, a
# fresh copy of it for every launch too, as a state may decide something, such as answering a
# group.
# Without them those states are skipped, and said so. One marked `-refused newer` or `-refused not_household` is drawn on a folder made here
# whose database a newer hearth wrote, that is no database at all, or, `-refused no_key`, whose
# household's key was taken out; `-refused not_empty` on one holding hearth's database, unused,
# with a file beside it hearth does not know, which `hearth bridge --which` itself refuses.
# One marked `-firstRun` opens the first run at that step, on the sample's throwaway household
# (`hearth demo --bridge --from-zero`), never a folder of this Mac's. One marked `-connect`
# presses connecting a bank to that state (`ConnectLaunch`), most on that throwaway household
# once the first run has opened its books (`-firstRun books`), through the stand-in for Plaid;
# it is given longer, as the first run and the connection both take their time. One marked
# `-claim` or `-keys` presses saying whose a bank's accounts are, or entering a Plaid account's
# keys, to that state (`ClaimLaunch`), on that household, and is given longer still.
set -euo pipefail

if (( $# < 2 )); then
    print -u2 "usage: $0 <out-dir> <Hearth.app> [state-name ...]"
    exit 2
fi
out=${1:A}
app=${2:A}
shift 2
binary=$app/Contents/MacOS/Hearth
if [[ ! -x $binary ]]; then
    print -u2 "no Hearth executable at $binary"
    exit 2
fi
binary=${binary:A}
repo=${0:A:h:h:h}
if [[ $out == $repo || $out == $repo/* ]]; then
    print -u2 "snapshots go outside the repository, not into $out"
    exit 2
fi
mkdir -p $out

# Name, then the launch arguments that reach it. The sample stands on one day, so every
# snapshot is of the same books.
states=(
    home                "-startScreen home"
    home-networth       "-startScreen home:networth"
    sync                "-startScreen home -showSync YES"
    spending            "-startScreen spending"
    spending-groceries  "-startScreen spending:Groceries"
    categories          "-startScreen categories"
    categories-groceries "-startScreen categories:Groceries"
    categories-group    "-startScreen categories:Groceries -categoriesState group:Essentials:Housing,Groceries,Household"
    categories-undone   "-startScreen categories:Groceries -categoriesRename Groceries:Food_shop:undo"
    categories-kind     "-startScreen categories:Groceries -categoriesKind Groceries:not-spending"
    categories-learned  "-unusual -startScreen categories:Home"
    categories-merge    "-startScreen categories:Coffee -categoriesMerge Coffee:Dining:ask"
    categories-merged   "-startScreen categories:Dining -categoriesMerge Coffee:Dining"
    categories-new      "-startScreen categories -categoriesNew open"
    categories-new-refused "-startScreen categories -categoriesNew spending|hobbies"
    categories-made     "-startScreen categories -categoriesNew spending|Hobbies|Hobbies_and_crafts"
    categories-removed  "-startScreen categories -categoriesNew spending|Hobbies -categoriesRemove Hobbies"
    categories-start-set "-fixture -startScreen categories"
    starters            "-fixture -startScreen categories -categoriesStart open"
    starters-detailed   "-fixture -startScreen categories -categoriesStart detailed:ask"
    starters-ledger     "-startScreen categories -categoriesStart open"
    starters-refused    "-startScreen categories -categoriesStart simple"
    categories-started  "-fixture -startScreen categories:Other_income -categoriesStart simple"
    categories-in-use   "-fixture -startScreen categories:Other_income -categoriesStart simple -categoriesRemove Other_income"
    spending-edit       "-startScreen spending:Housing -clickThrough editCategory:Housing"
    settings            "-startScreen settings"
    settings-banks      "-startScreen settings:banks"
    settings-data       "-startScreen settings:data"
    settings-appearance "-startScreen settings:appearance"
    review              "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState decide:1"
    review-search       "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState search:din"
    review-sheet        "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState sheet"
    review-split        "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState split"
    review-note         "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState note:Half_is_a_gift"
    review-entry        "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState entry"
    review-history      "-startScreen review:row:Kibble_Co -firstReview YES -reviewState decide:3,history"
    review-list         "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState list"
    review-help         "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState help"
    review-leave        "-startScreen review:row:Greenleaf_Market -firstReview YES -reviewState leaving"
    review-unsure       "-startScreen review -firstReview YES"
    review-refusal      "-startScreen review:row:Hilltop_Cafe -firstReview YES -reviewState refusal:garden"
    review-end          "-startScreen review -reviewState decide:1,leave"
    review-not-held     "-startScreen review -reviewNotHeld YES"
    review-end-not-held "-startScreen review -reviewState decide:1,leave -reviewNotHeld YES"
    review-not-held-drawer "-startScreen review -reviewNotHeld YES -reviewState rail"
    review-end-skipped  "-startScreen review -reviewState end"
    review-where        "-fixture -startScreen review:where"
    review-choose       "-startScreen review:choose:Kibble_Co"
    review-count        "-unusual -startScreen review:row:Difference_with_your_count"
    review-count-entry  "-unusual -startScreen review:row:Difference_with_your_count -reviewState entry"
    review-carried      "-unusual -startScreen review:row:The_imported_ledger"
    review-left-for     "-unusual -startScreen review:row:Zq_Hardware_Ibis"
    review-changed      "-unusual -startScreen review -reviewState changed:Zq_Hardware_Heron"
    review-learned      "-unusual -startScreen review:row:Payment_to_Zq_Pipit"
    review-pay-days     "-unusual -startScreen review:row:ACH_Electronic_CreditZQ_WREN_PAY_004411"
    review-pay-days-ask "-unusual -startScreen review:row:ACH_Electronic_CreditZQ_WREN_PAY_004411 -reviewState answer"
    review-pay-days-book "-unusual -startScreen review:row:ACH_Electronic_CreditZQ_WREN_PAY_004411 -reviewState answer:Home"
    review-pay-days-move "-unusual -startScreen review:row:ACH_Electronic_CreditZQ_WREN_PAY_004411 -reviewState answer:Zq_Cash_jar"
    review-pay-days-done "-unusual -startScreen review:row:ACH_Electronic_CreditZQ_WREN_PAY_004411 -reviewState answer:Home,group"
    review-pay-days-undo "-unusual -startScreen review:row:ACH_Electronic_CreditZQ_WREN_PAY_004411 -reviewState answer:Home,group,undo"
    refused-newer       "-refused newer"
    refused-folder      "-refused not_household"
    refused-key         "-refused no_key"
    refused-not-empty   "-refused not_empty"
    first-run-welcome   "-firstRun welcome"
    first-run-household "-firstRun household"
    first-run-household-partner "-firstRun household:partner"
    first-run-household-name "-firstRun household:name"
    first-run-household-username "-firstRun household:username"
    first-run-household-password "-firstRun household:password"
    first-run-partner   "-firstRun partner"
    first-run-partner-taken "-firstRun partner:taken"
    first-run-banks     "-firstRun banks"
    first-run-banks-malformed "-firstRun banks:malformed"
    first-run-saved     "-firstRun saved"
    first-run-connected "-firstRun connected"
    first-run-whose     "-firstRun whose"
    first-run-whose-name "-firstRun whose:name"
    first-run-whose-malformed "-firstRun whose:malformed"
    first-run-whose-twice "-firstRun whose:twice"
    first-run-whose-none "-firstRun whose:none"
    first-run-categories "-firstRun categories"
    first-run-categories-none "-firstRun categories:none"
    first-run-ready     "-firstRun ready"
    first-run-ready-none "-firstRun ready:none"
    first-run-connect   "-firstRun connected -connect banks"
    first-run-connect-new "-firstRun connected -connect connected"
    first-run-connect-asking "-firstRun connected -connect asking"
    first-run-connect-waiting "-firstRun connected -connect waiting"
    connect-confirm     "-firstRun books -startScreen accounts -connect confirm"
    connect-starting    "-firstRun books -startScreen accounts -connect starting"
    connect-browser     "-firstRun books -startScreen accounts -connect browser"
    connect-resumed     "-firstRun books -startScreen accounts -connect resumed"
    connect-banks       "-firstRun books -startScreen accounts -connect banks"
    connect-choosing    "-firstRun books -startScreen accounts -connect choosing"
    connect-connected   "-firstRun books -startScreen accounts -connect connected"
    connect-closed      "-firstRun books -startScreen accounts -connect closed"
    connect-left        "-firstRun books -startScreen accounts -connect left"
    connect-failed      "-firstRun books -startScreen accounts -connect failed"
    connect-expired     "-firstRun books -startScreen accounts -connect expired"
    connect-claim-lock  "-firstRun books -startScreen accounts -connect claimLock"
    connect-no-slot     "-firstRun books -startScreen accounts -connect noSlot"
    connect-no-keys     "-firstRun books -startScreen accounts -connect noKeys"
    connect-signed-out  "-firstRun books -startScreen accounts -connect signedOut"
    connect-not-signed-in "-firstRun books -startScreen accounts -connect notSignedIn"
    connect-stopped     "-firstRun books -startScreen accounts -connect stopped"
    connect-waiting     "-firstRun books -startScreen accounts -connect waiting"
    connect-sample      "-startScreen accounts -connect sample"
    connect-settings    "-firstRun books -startScreen settings:banks -connect waiting"
    connect-asking      "-firstRun books -startScreen settings:banks -connect asking"
    sign-in-row         "-firstRun books -needsSignIn YES -startScreen settings:banks"
    sign-in-home        "-firstRun books -needsSignIn YES -startScreen home"
    sign-in-panel       "-firstRun books -needsSignIn YES -startScreen home -showSync YES"
    sign-in-account     "-firstRun books -needsSignIn YES -startScreen account:Pinecone_Card_Credit_card"
    sign-in-confirm     "-firstRun books -needsSignIn YES -startScreen home -signInAgain confirm"
    sign-in-starting    "-firstRun books -needsSignIn YES -startScreen home -signInAgain starting"
    sign-in-browser     "-firstRun books -needsSignIn YES -startScreen home -signInAgain browser"
    sign-in-resumed     "-firstRun books -needsSignIn YES -startScreen home -signInAgain resumed"
    sign-in-banks       "-firstRun books -needsSignIn YES -startScreen home -signInAgain banks"
    sign-in-choosing    "-firstRun books -needsSignIn YES -startScreen home -signInAgain choosing"
    sign-in-connected   "-firstRun books -needsSignIn YES -startScreen home -signInAgain connected"
    sign-in-closed      "-firstRun books -needsSignIn YES -startScreen home -signInAgain closed"
    sign-in-left        "-firstRun books -needsSignIn YES -startScreen home -signInAgain left"
    sign-in-failed      "-firstRun books -needsSignIn YES -startScreen home -signInAgain failed"
    sign-in-claim-lock  "-firstRun books -needsSignIn YES -startScreen home -signInAgain claimLock"
    sign-in-expired     "-firstRun books -needsSignIn YES -startScreen home -signInAgain expired"
    sign-in-busy        "-firstRun books -needsSignIn YES -startScreen home -signInAgain busy"
    sign-in-not-needed  "-firstRun books -needsSignIn YES -startScreen home -signInAgain notNeeded"
    sign-in-missing     "-firstRun books -needsSignIn YES -startScreen home -signInAgain missing"
    sign-in-no-keys     "-firstRun books -needsSignIn YES -startScreen home -signInAgain noKeys"
    sign-in-signed-out  "-firstRun books -needsSignIn YES -startScreen home -signInAgain signedOut"
    sign-in-not-signed-in "-firstRun books -needsSignIn YES -startScreen home -signInAgain notSignedIn"
    sign-in-stopped     "-firstRun books -needsSignIn YES -startScreen home -signInAgain stopped"
    sign-in-waiting     "-firstRun books -needsSignIn YES -startScreen settings:banks -signInAgain waiting"
    sign-in-waiting-home "-firstRun books -needsSignIn YES -startScreen home -signInAgain waiting"
    sign-in-done-row    "-firstRun books -needsSignIn YES -startScreen settings:banks -signInAgain connected"
    sign-in-sample      "-startScreen settings:banks -signInAgain sample"
    accounts-none       "-firstRun books:unkeyed -startScreen accounts"
    accounts-from-zero  "-firstRun books -startScreen accounts"
    claim-sheet         "-firstRun books -startScreen accounts -claim sheet"
    claim-refused       "-firstRun books -startScreen accounts -claim refused"
    claim-banner        "-firstRun books -startScreen accounts -claim banner"
    claim-found         "-firstRun books -startScreen accounts -claim found"
    claim-claimed       "-firstRun books -startScreen accounts -claim claimed"
    claim-empty         "-firstRun books:unkeyed -startScreen accounts -keys saved -claim banner"
    keys-none           "-firstRun books:unkeyed -startScreen settings:banks"
    keys-form           "-firstRun books:unkeyed -startScreen settings:banks -keys form"
    keys-refused        "-firstRun books:unkeyed -startScreen settings:banks -keys refused"
    keys-saved          "-firstRun books:unkeyed -startScreen settings:banks -keys saved"
    keys-entered        "-firstRun books -startScreen settings:banks"
    settings-scrolled   "-startScreen settings:household -settingsScrolled YES"
    settings-banks-scrolled "-startScreen settings:banks -settingsScrolled YES"
    settings-data-scrolled "-startScreen settings:data -settingsScrolled YES"
    settings-appearance-scrolled "-startScreen settings:appearance -settingsScrolled YES"
    keys-form-scrolled  "-firstRun books:unkeyed -startScreen settings:banks -keys form -settingsScrolled YES"
    transactions        "-startScreen transactions"
    transaction         "-startScreen transaction:Greenleaf_Market"
    transaction-split   "-startScreen transaction:Example_Employer"
    edit                "-startScreen edit:Greenleaf_Market"
    edit-split          "-startScreen edit:Greenleaf_Market -editState split"
    edit-warning        "-startScreen edit:Kibble_Co -editState warning"
    edit-refused        "-startScreen edit:Greenleaf_Market -editState refused"
    review-edit         "-startScreen review:edit:Greenleaf_Market"
    edit-history        "-household -startScreen edit:Joint_dinner_Zq"
    kept-account        "-household -startScreen account:Wallet"
    kept-new            "-household -startScreen account:Wallet -byHand new"
    kept-count          "-household -startScreen account:Wallet -byHand count -byHandState typed"
    kept-count-ahead    "-household -startScreen account:Wallet -byHand count -byHandState future"
    kept-name           "-household -startScreen accounts -byHand name -byHandState typed"
    kept-named          "-startScreen accounts -byHand name -byHandState named"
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
    lead-cell           "-startScreen statements:income -clickThrough cell:Groceries:0"
    lead-balance        "-startScreen statements:balance -clickThrough balance:Everyday_checking"
    lead-net-worth      "-startScreen statements:summary -clickThrough summaryNetWorth"
    lead-holding        "-startScreen holding:INTX"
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
    home-mine           "-startScreen home -whose Mine"
    home-joint          "-startScreen home -whose Joint"
    spending-mine       "-startScreen spending -whose Mine"
    spending-joint      "-startScreen spending -whose Joint"
    review-everything   "-startScreen review"
    review-mine         "-startScreen review -whose Mine"
    review-joint        "-startScreen review -whose Joint"
    transactions-mine   "-startScreen transactions -whose Mine"
    transactions-joint  "-startScreen transactions -whose Joint"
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
    fresh=0
    refusing=${args[(Ie)-refused]}
    if (( refusing )); then
        kind=${args[refusing+1]}
        args=(${args[1,refusing-1]} ${args[refusing+2,-1]})
        folder=$(mktemp -d)
        if [[ $kind == newer ]]; then
            # A database one migration past any this hearth knows.
            sqlite3 $folder/hearth.sqlite3 "CREATE TABLE ahead (x); PRAGMA user_version = 999;"
        elif [[ $kind == "not empty" ]]; then
            # Nobody's household: an unused database, and a file beside it hearth does not know.
            : > $folder/hearth.sqlite3
            print "invented notes" > $folder/notes.txt
        elif [[ $kind == "no key" ]]; then
            # A household's database, as this hearth makes one, its key taken out of it.
            (cd $repo && uv run python -c "import sys; from pathlib import Path; from hearth import db; db.initialise(Path(sys.argv[1]))" $folder/hearth.sqlite3)
            sqlite3 $folder/hearth.sqlite3 "DELETE FROM household_key;"
        else
            print "not a database" > $folder/hearth.sqlite3
        fi
        books=(-openBooks own -signInAs avery -askAboutLedger NO)
        env=(HEARTH_DATA_DIR=$folder HEARTH_SIGN_IN_PASSWORD=invented-passphrase)
    elif (( ${args[(Ie)-firstRun]} )); then
        books=(-askAboutLedger NO)
    elif (( ${args[(Ie)-unusual]} )); then
        if [[ -z ${HEARTH_SNAPSHOT_UNUSUAL:-} ]]; then
            print -u2 "$name: skipped, as HEARTH_SNAPSHOT_UNUSUAL is not set"
            continue
        fi
        args=(${args:#-unusual})
        books=(-openBooks own -signInAs avery -askAboutLedger NO)
        # The invented password `tests.conftest.password_of` gives Avery.
        env=(HEARTH_DATA_DIR=$HEARTH_SNAPSHOT_UNUSUAL HEARTH_SIGN_IN_PASSWORD=avery-invented-passphrase)
        # A fresh copy for every launch, as a state may decide, as `group` does.
        fresh=1
        origin=$HEARTH_SNAPSHOT_UNUSUAL
        password=avery-invented-passphrase
    elif (( ${args[(Ie)-fixture]} )); then
        if [[ -z ${HEARTH_SNAPSHOT_FIXTURE:-} || -z ${HEARTH_SNAPSHOT_PASSWORD:-} ]]; then
            print -u2 "$name: skipped, as HEARTH_SNAPSHOT_FIXTURE and HEARTH_SNAPSHOT_PASSWORD are not set"
            continue
        fi
        args=(${args:#-fixture})
        books=(-openBooks own -signInAs avery -askAboutLedger NO)
        env=(HEARTH_DATA_DIR=$HEARTH_SNAPSHOT_FIXTURE HEARTH_SIGN_IN_PASSWORD=$HEARTH_SNAPSHOT_PASSWORD)
        fresh=1
        origin=$HEARTH_SNAPSHOT_FIXTURE
        password=$HEARTH_SNAPSHOT_PASSWORD
    elif (( ${args[(Ie)-household]} )); then
        if [[ -z ${HEARTH_SNAPSHOT_HOUSEHOLD:-} || -z ${HEARTH_SNAPSHOT_PASSWORD:-} ]]; then
            print -u2 "$name: skipped, as HEARTH_SNAPSHOT_HOUSEHOLD and HEARTH_SNAPSHOT_PASSWORD are not set"
            continue
        fi
        args=(${args:#-household})
        books=(-openBooks own -signInAs avery -askAboutLedger NO)
        env=(HEARTH_DATA_DIR=$HEARTH_SNAPSHOT_HOUSEHOLD HEARTH_SIGN_IN_PASSWORD=$HEARTH_SNAPSHOT_PASSWORD)
    fi
    for size in 1200x760 1000x640; do
        for look in light dark; do
            file=$out/$name-$size-$look.png
            rm -f $file
            copy=
            if (( fresh )); then
                copy=$(mktemp -d)
                cp -R $origin $copy/household
                env=(HEARTH_DATA_DIR=$copy/household HEARTH_SIGN_IN_PASSWORD=$password)
            fi
            # Its own process, in the background (`env` becomes the executable, keeping its
            # pid); a state that fails to draw within its time is said and stopped, never
            # waited on.
            longest=12
            if (( ${args[(Ie)-connect]} || ${args[(Ie)-signInAgain]} || ${args[(Ie)-needsSignIn]} )); then longest=75; fi
            # Saying whose a bank's accounts are waits on the engine started again, a bank
            # connected and its first sync, one after another.
            if (( ${args[(Ie)-claim]} || ${args[(Ie)-keys]} )); then longest=150; fi
            env "${env[@]}" $binary -ApplePersistenceIgnoreState YES "${books[@]}" \
                -windowSize $size -appearance $look -snapshot $file -snapshotAfter $longest \
                "${args[@]}" >/dev/null 2>&1 &
            pid=$!
            # Past the fork, the process is the executable itself, not this shell.
            sleep 1
            ran=$(ps -o comm= -p $pid 2>/dev/null || true)
            if [[ -n $ran && ${ran:A} != $binary ]]; then
                kill $pid 2>/dev/null || true
                print -u2 "ran $ran, not $binary"
                exit 1
            fi
            for _ in {1..$(( longest * 2 + 36 ))}; do
                kill -0 $pid 2>/dev/null || break
                sleep 0.5
            done
            if kill -0 $pid 2>/dev/null; then
                kill $pid 2>/dev/null || true
                print -u2 "$name at $size, $look: did not finish"
            fi
            wait $pid 2>/dev/null || true
            if [[ -n $copy ]]; then rm -rf -- "$copy"; fi
            if [[ -f $file ]]; then
                # Drawn at exactly the size asked, at any whole scale: a window that grew, as
                # one did when an inspector opened beside a screen, is no picture of that size.
                drawn=($(sips -g pixelWidth -g pixelHeight $file | awk '/pixel/ {print $2}'))
                asked=(${(s:x:)size})
                scale=$(( drawn[1] / asked[1] ))
                if (( scale < 1 || drawn[1] != asked[1] * scale || drawn[2] != asked[2] * scale )); then
                    print -u2 "$name at $size, $look: drawn ${drawn[1]}x${drawn[2]} pixels, not $size"
                    wrong=1
                fi
                print $file
            fi
        done
    done
done
# A picture not of the size it was asked at fails the run.
exit ${wrong:-0}
