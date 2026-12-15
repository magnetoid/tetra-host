"""The steps of a deployment, with how long each took."""

import time
from collections.abc import Callable
from typing import Literal

StepName = Literal["code", "build", "health", "live"]

ALL_STEPS: tuple[StepName, ...] = ("code", "build", "health", "live")
# A rollback starts an image that is already there.
ROLLBACK_STEPS: tuple[StepName, ...] = ("health", "live")


class StepLog:
    def __init__(
        self, names: tuple[StepName, ...] = ALL_STEPS, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._clock = clock
        self._began = 0.0
        self._steps = [{"name": name, "state": "waiting", "seconds": None} for name in names]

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
        next(s for s in self._steps if s["name"] == name)["state"] = "running"

    def finish(self) -> None:
        self._end("done")

    def fail(self) -> None:
        self._end("failed")

    def _end(self, state: str) -> None:
        for step in self._steps:
            if step["state"] == "running":
                step.update(state=state, seconds=round(self._clock() - self._began, 1))

    def view(self) -> list[dict]:
        return [dict(step) for step in self._steps]
