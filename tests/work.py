"""Work counted, not timed, for the tests that bound how the work of a call grows with its input.

A bound on growth read from a clock is decided by the machine as much as by the code: a small
side of a few milliseconds is mostly allocator, cache and warm-up, and the ratio wobbles across
any bound tight enough to mean something. So these tests count instead. `work` is the number
of Python bytecode instructions one call runs, in hearth and in anything it calls, on the
calling thread alone; the same input always runs the same instructions, whatever the machine,
its load or its warm-up, so a bound on the count holds or fails on its own.

What runs inside C is not counted: a sort, a dictionary lookup, or a scan of a list by `in`.
A test that guards against a scan by `in` gives the values scanned Python comparisons
(`Compared`), which then run as instructions of their own; a test of a query counts the
work SQLite does as well (`sqlite_steps`).
"""

import gc
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

STEPS = 100
"""How many of SQLite's virtual machine instructions each count of `sqlite_steps` stands for."""


def work[T](call: Callable[[], T]) -> tuple[T, int]:
    """What `call` returns, and the Python bytecode instructions it ran on this thread.

    The collector is held off while it runs, so no finaliser of an earlier test runs among
    them."""
    monitoring = sys.monitoring
    tool = next(i for i in range(6) if monitoring.get_tool(i) is None)
    here = threading.get_ident()
    ran = 0

    def counted(code: object, offset: int) -> None:
        nonlocal ran
        if threading.get_ident() == here:
            ran += 1

    monitoring.use_tool_id(tool, "tests.work")
    collecting = gc.isenabled()
    gc.collect()
    gc.disable()
    try:
        monitoring.register_callback(tool, monitoring.events.INSTRUCTION, counted)
        monitoring.set_events(tool, monitoring.events.INSTRUCTION)
        try:
            result = call()
        finally:
            monitoring.set_events(tool, monitoring.events.NO_EVENTS)
    finally:
        if collecting:
            gc.enable()
        monitoring.register_callback(tool, monitoring.events.INSTRUCTION, None)
        monitoring.free_tool_id(tool)
    return result, ran


@contextmanager
def sqlite_steps(conn: sqlite3.Connection) -> Iterator[list[int]]:
    """The work SQLite does on `conn` while the block runs, in hundreds of its virtual machine
    instructions (`STEPS`): a list whose one item is the count so far."""
    steps = [0]

    def step() -> int:
        steps[0] += 1
        return 0

    conn.set_progress_handler(step, STEPS)
    try:
        yield steps
    finally:
        conn.set_progress_handler(None, STEPS)


class Compared(str):
    """A string whose hashing and comparing run as Python, so `work` counts what a set, a
    dictionary or a scan by `in` does with it, which for a plain string runs inside C."""

    __slots__ = ()

    def __eq__(self, other: object) -> bool:
        return str.__eq__(self, other)

    def __ne__(self, other: object) -> bool:
        return str.__ne__(self, other)

    def __hash__(self) -> int:
        return str.__hash__(self)
