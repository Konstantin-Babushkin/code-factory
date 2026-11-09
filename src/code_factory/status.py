from enum import StrEnum


class Status(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    WAITING = "waiting"
    BLOCKED = "blocked"
    FAILED = "failed"
    HELD = "held"
    DONE = "done"
    CANCELLED = "cancelled"


PARKED_STATUSES: frozenset[Status] = frozenset({Status.HELD, Status.BLOCKED})
FINISHED_STATUSES: frozenset[Status] = frozenset({Status.DONE, Status.CANCELLED})
