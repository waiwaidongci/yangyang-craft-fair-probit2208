from enum import StrEnum


class Role(StrEnum):
    ANALYST = "analyst"
    REVIEWER = "reviewer"
    READER = "reader"


class RunState(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class Verdict(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class BoardStatus(StrEnum):
    CANDIDATE = "candidate"
    SELECTED = "selected"
    SUPERSEDED = "superseded"


class CallStatus(StrEnum):
    CALLED = "called"
    RETAINED = "retained"
