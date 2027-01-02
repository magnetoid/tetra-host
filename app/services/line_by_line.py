"""Running a command and hearing each line it writes, while it runs."""

import asyncio
import codecs
import logging
import os
import signal
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import suppress

from app.services.child_env import child_env

logger = logging.getLogger(__name__)

# per-output-line sink, awaited for each build line as it is produced
LineSink = Callable[[str], Awaitable[None]]

# The log is kept in the database and saved again every second.
MOST_OF_A_LINE = 4000

# How long a command that was killed may take to be gone.
_GONE_SECONDS = 10.0


async def end_command(proc: asyncio.subprocess.Process) -> None:
    """Stop a command whose deploy was cancelled, so git/docker/nixpacks don't keep running.

    With what it started: git's helper for https and ssh would go on, and as it holds git's output
    open, waiting for git alone would never end. Commands run in a group of their own for this."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):  # gone already; macOS says it the second way
        pass
    try:
        async with asyncio.timeout(_GONE_SECONDS):
            await proc.wait()
    except TimeoutError:
        logger.warning("a command that was stopped is still running (process %s)", proc.pid)


def _shown(line: str) -> str:
    return line.rstrip("\r") if len(line) <= MOST_OF_A_LINE else f"{line[:MOST_OF_A_LINE]} (cut)"


async def _lines(stream: asyncio.StreamReader) -> AsyncIterator[str]:
    """Its lines as they come, long ones cut. Reading line by line with asyncio fails on one that
    is longer than its buffer, such as a warning that quotes minified code."""
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    line = ""
    while chunk := await stream.read(65536):
        first, *more = decoder.decode(chunk).split("\n")
        line += first
        for following in more:
            yield _shown(line)
            line = following
        # What will be cut anyway isn't collected.
        line = line[: MOST_OF_A_LINE + 1]
    line += decoder.decode(b"", final=True)
    if line:
        yield _shown(line)


async def run_line_by_line(
    argv: list[str], cwd: str | None, sink: LineSink, *, stdin: str | None = None,
    env: dict[str, str] | None = None,
) -> tuple[int, str]:
    """Run ``argv`` and forward each output line to ``sink`` as it is produced.

    stderr is merged into stdout so build progress (docker/nixpacks write it there)
    streams in emission order. Returns ``(returncode, combined_output)`` — the joined
    output preserves the existing ``_exec`` error-detail behaviour.
    """
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=child_env(env),
        stdin=asyncio.subprocess.PIPE if stdin is not None else None,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    captured: list[str] = []
    assert proc.stdout is not None
    try:
        if stdin is not None:
            assert proc.stdin is not None
            # When it ends before it has read all, its output says why.
            with suppress(BrokenPipeError, ConnectionResetError):
                proc.stdin.write(stdin.encode())
                await proc.stdin.drain()
            proc.stdin.close()
        async for line in _lines(proc.stdout):
            captured.append(line)
            await sink(line)
        rc = await proc.wait()
    except BaseException:  # also when the sink fails: nobody would wait for the command
        await end_command(proc)
        raise
    return rc or 0, "\n".join(captured)
