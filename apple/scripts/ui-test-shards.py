"""Splits CI's UI tests among the shards that run them side by side, and proves each ran once.

    python3 -I apple/scripts/ui-test-shards.py pick <enumerated> <durations> <shard> <shards>
    python3 -I apple/scripts/ui-test-shards.py ran <xcodebuild log>
    python3 -I apple/scripts/ui-test-shards.py once <shards> <ran-dir>...

`pick` prints, one to a line, the tests shard `<shard>` of `<shards>` runs, as
`HearthUITests/<class>/<method>` for `-only-testing`. The tests are every one xcodebuild
enumerated (`-enumerate-tests`, written to `<enumerated>`), never a list kept by hand, so a
test added is run without anyone saying so. They are dealt by their usual seconds
(`<durations>`, `<test> <seconds>` a line; a test not in it counts as the median), longest
first, each to the shard with the fewest seconds so far, ties by name and by shard, so every
shard deals the same and each test falls to exactly one.

`ran` prints every test the log says passed or failed, as `<test> <seconds> <outcome>`.

`once` reads each `<ran-dir>`, a shard's `shard`, `attempt`, `enumerated.txt` and `ran.txt`,
keeping each shard's latest attempt, and exits 1 unless the shards enumerated the same tests
and every one of them ran exactly once across the `<shards>` shards, and nothing else ran. It
prints the seconds each test took, in the shape of `<durations>`, to refresh it from.

Only the standard library, so any Python 3 runs it.
"""

import re
import statistics
import sys
from pathlib import Path

TEST = re.compile(r"\bHearthUITests/(\w+)/(test\w*)\b")
"""A UI test as `-enumerate-tests` names one, in any of its formats."""

CASE = re.compile(
    r"Test Case '-\[HearthUITests\.(\w+) (test\w*)\]' (passed|failed) \((\d+(?:\.\d+)?) seconds\)"
)
"""A UI test's end as XCTest logs it."""


def enumerated(path: Path) -> list[str]:
    found = sorted({f"HearthUITests/{c}/{m}" for c, m in TEST.findall(path.read_text())})
    if not found:
        raise SystemExit(f"no UI test is named in {path}")
    return found


def durations(path: Path) -> dict[str, float]:
    usual: dict[str, float] = {}
    for line in path.read_text().splitlines():
        if line.strip() and not line.startswith("#"):
            test, seconds = line.split()
            usual[test] = float(seconds)
    return usual


def deal(tests: list[str], usual: dict[str, float], shards: int) -> list[list[str]]:
    """Every test to one shard, longest first, each to the shard with the fewest seconds."""
    known = [usual[t] for t in tests if t in usual]
    default = statistics.median(known) if known else 1.0
    weight = {t: usual.get(t, default) for t in tests}
    dealt: list[list[str]] = [[] for _ in range(shards)]
    load = [0.0] * shards
    for test in sorted(tests, key=lambda t: (-weight[t], t)):
        least = min(range(shards), key=lambda s: (load[s], s))
        dealt[least].append(test)
        load[least] += weight[test]
    return dealt


def pick(enumerated_at: Path, durations_at: Path, shard: int, shards: int) -> int:
    if not 1 <= shard <= shards:
        raise SystemExit(f"shard {shard} is not one of {shards}")
    mine = deal(enumerated(enumerated_at), durations(durations_at), shards)[shard - 1]
    if not mine:
        # An empty -only-testing would run every test, not none.
        raise SystemExit(f"shard {shard} of {shards} has no UI test to run")
    print("\n".join(sorted(mine)))
    return 0


def ran(log: Path) -> int:
    for c, m, outcome, seconds in CASE.findall(log.read_text(errors="replace")):
        print(f"HearthUITests/{c}/{m} {seconds} {outcome}")
    return 0


def once(shards: int, dirs: list[Path]) -> int:
    latest: dict[int, tuple[int, Path]] = {}
    for d in dirs:
        shard, attempt = int((d / "shard").read_text()), int((d / "attempt").read_text())
        if shard not in latest or attempt > latest[shard][0]:
            latest[shard] = (attempt, d)
    wrong = []
    if sorted(latest) != list(range(1, shards + 1)):
        wrong.append(f"shards that said what they ran: {sorted(latest)}, not 1 to {shards}")
    counts: dict[str, int] = {}
    seconds: dict[str, str] = {}
    for shard, (attempt, d) in sorted(latest.items()):
        lines = (d / "ran.txt").read_text().split("\n")
        tests = [line.split() for line in lines if line.strip()]
        print(f"shard {shard} (attempt {attempt}) ran {len(tests)}")
        for test, took, _outcome in tests:
            counts[test] = counts.get(test, 0) + 1
            seconds[test] = took
    lists = {tuple(enumerated(d / "enumerated.txt")) for _, d in latest.values()}
    if len(lists) != 1:
        wrong.append("the shards did not enumerate the same UI tests")
    expected = sorted(set().union(*lists))
    wrong += [f"never ran: {t}" for t in expected if t not in counts]
    wrong += [f"ran {n} times: {t}" for t, n in sorted(counts.items()) if n > 1]
    wrong += [f"ran but was not enumerated: {t}" for t in sorted(counts) if t not in expected]
    print(f"{len(expected)} UI tests enumerated, {sum(counts.values())} run across the shards")
    print("# seconds each took, to refresh apple/scripts/ui-test-durations.txt from")
    for test in sorted(seconds):
        print(f"{test} {round(float(seconds[test]))}")
    for line in wrong:
        print(f"::error::{line}")
    return 1 if wrong else 0


def main(argv: list[str]) -> int:
    match argv:
        case ["pick", enumerated_at, durations_at, shard, shards]:
            return pick(Path(enumerated_at), Path(durations_at), int(shard), int(shards))
        case ["ran", log]:
            return ran(Path(log))
        case ["once", shards, *dirs] if dirs:
            return once(int(shards), [Path(d) for d in dirs])
    raise SystemExit(__doc__)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
