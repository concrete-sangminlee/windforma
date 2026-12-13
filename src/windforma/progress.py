"""Report analysis stages on standard error when the caller asks for them."""

from contextlib import contextmanager
import json
import os
import sys


VARIABLE = "WINDFORMA_PROGRESS"
PREFIX = "windforma-progress "
UPDATES = 200
SCOPES: list[str] = []


@contextmanager
def scope(stage: str):
    SCOPES.append(stage)
    try:
        yield
    finally:
        SCOPES.pop()


def report(stage: str, done: int | None = None, total: int | None = None) -> None:
    if os.environ.get(VARIABLE) != "1":
        return
    record = {"stage": SCOPES[-1], "part": stage} if SCOPES else {"stage": stage}
    if total is not None:
        record.update(done=done, total=total)
    sys.stderr.write(PREFIX + json.dumps(record) + "\n")
    sys.stderr.flush()


def stride(total: int) -> int:
    return max(1, total // UPDATES)
