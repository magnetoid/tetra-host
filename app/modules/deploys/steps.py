"""The steps of a deployment, with how long each took."""

import time
from collections.abc import Callable, Sequence
from typing import Literal

StepName = Literal["code", "build", "health", "live", "prepare", "download", "start", "check"]
# Why a step failed, when it wasn't what the step is about.
Why = Literal["", "variables", "restart"]

ALL_STEPS: tuple[StepName, ...] = ("code", "build", "health", "live")
# A rollback starts an image that is already there.
ROLLBACK_STEPS: tuple[StepName, ...] = ("health", "live")
# An app from the marketplace.
INSTALL_STEPS: tuple[StepName, ...] = ("prepare", "download", "start", "check")


class StepLog:
    """``log`` is what the deployment writes. Each step remembers at which line of it it began."""

    def __init__(
        self, names: tuple[StepName, ...] = ALL_STEPS, *, log: Sequence[str] = (),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._log = log
        self._clock = clock
        self._began = 0.0
        self._steps = [{"name": name, "state": "waiting", "seconds": None, "line": None} for name in names]

    @classmethod
    def saved(cls, steps: list[dict]) -> "StepLog":
        """Goes on where a deployment was left. Time counts from now."""
        log = cls(())
        log._began = log._clock()
        log._steps = [dict(step) for step in steps]
        return log

    def start(self, name: StepName) -> None:
        self.finish()
        self._began = self._clock()
        # One entry can be several lines, such as an error with its output.
        line = sum(entry.count("\n") + 1 for entry in self._log)
        next(s for s in self._steps if s["name"] == name).update(state="running", line=line)

    def finish(self) -> None:
        self._end("done")

    def fail(self, why: Why = "") -> None:
        self._end("failed", **({"why": why} if why else {}))

    def _end(self, state: str, **more: str) -> None:
        for step in self._steps:
            if step["state"] == "running":
                step.update(state=state, seconds=round(self._clock() - self._began, 1), **more)

    def began(self, name: StepName) -> bool:
        return any(step["name"] == name and step["state"] != "waiting" for step in self._steps)

    def view(self) -> list[dict]:
        return [dict(step) for step in self._steps]
