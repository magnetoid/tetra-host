"""Builder — turns a git repo into a runnable OCI image (the zero-config deploy core).

Detection follows the universal rule: a **Dockerfile at the repo root wins** (built with Docker's
own BuildKit, already on the host); otherwise we shell out to **Nixpacks**, which inspects the
repo, generates a build, and produces a local image via the Docker daemon. Commands run through an
**injectable async runner**, so the whole thing is unit-testable without git/docker/nixpacks present
(mirrors app/services/docker_engine.py).
"""

import asyncio
import base64
import codecs
import copy
import json
import logging
import os
import re
import shutil
import signal
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from app.services.child_env import child_env
from app.services.git_ssh import GitAccess, ssh_for
from app.services.git_web import TRACE, is_web_address, only_there, sent_on_to
from app.services.public_address import NoSuchName, NotPublic
from app.services.repository import KNOWN_HOSTS, repository_of

logger = logging.getLogger(__name__)

# (argv, cwd[, env]) -> (returncode, stdout, stderr); env comes only with a command that needs one
CommandRunner = Callable[..., Awaitable[tuple[int, str, str]]]
# per-output-line sink, awaited for each build line as it is produced
LineSink = Callable[[str], Awaitable[None]]
# (argv, cwd, sink) -> (returncode, combined_output) — streams each line to `sink` live
StreamRunner = Callable[[list[str], str | None, LineSink], Awaitable[tuple[int, str]]]

_SHA = re.compile(r"^[0-9a-f]{7,40}$")
_WHOLE_SHA = re.compile(r"^[0-9a-f]{40}$")

# The log is kept in the database and saved again every second.
MOST_OF_A_LINE = 4000

_WEB_PORTS = (80, 8080, 3000)


@dataclass(slots=True)
class BuildError(Exception):
    message: str
    code: int | None = None

    def __str__(self) -> str:
        return self.message


@dataclass(slots=True)
class BuildResult:
    image: str
    builder: str  # "dockerfile" | "nixpacks"
    commit: str = ""
    port: int = 0  # chosen from the image's EXPOSE, 0 if none


@dataclass(frozen=True, slots=True)
class BuildOptions:
    """What an app's Build settings say. Empty means the usual way."""

    folder: str = ""
    build_command: str = ""
    start_command: str = ""
    # What the build may know. It stays readable in the image.
    variables: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Source:
    """The commit that was fetched."""

    commit: str
    author: str = ""
    message: str = ""


# awaited once the code is there and before the build starts
SourceSink = Callable[[Source], Awaitable[None]]


# How long a command that was killed may take to be gone.
_GONE_SECONDS = 10.0


async def _kill(proc: asyncio.subprocess.Process) -> None:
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


async def _default_runner(
    argv: list[str], cwd: str | None, env: dict[str, str] | None = None
) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=child_env(env),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out_b, err_b = await proc.communicate()
    except asyncio.CancelledError:
        await _kill(proc)
        raise
    return proc.returncode or 0, out_b.decode("utf-8", "replace"), err_b.decode("utf-8", "replace")


def _cut(said: str) -> str:
    """What a command wrote when it failed: the start, and the end, which often says why."""
    return said if len(said) <= 700 else f"{said[:500]} … {said[-200:]}"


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


async def _default_stream_runner(
    argv: list[str], cwd: str | None, sink: LineSink
) -> tuple[int, str]:
    """Run ``argv`` and forward each output line to ``sink`` as it is produced.

    stderr is merged into stdout so build progress (docker/nixpacks write it there)
    streams in emission order. Returns ``(returncode, combined_output)`` — the joined
    output preserves the existing ``_exec`` error-detail behaviour.
    """
    proc = await asyncio.create_subprocess_exec(
        *argv,
        cwd=cwd,
        env=child_env(),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        start_new_session=True,
    )
    captured: list[str] = []
    assert proc.stdout is not None
    try:
        async for line in _lines(proc.stdout):
            captured.append(line)
            await sink(line)
        rc = await proc.wait()
    except BaseException:  # also when the sink fails: nobody would wait for the command
        await _kill(proc)
        raise
    return rc or 0, "\n".join(captured)


_GITHUB = "https://github.com/"
# How long a look at a repository may take.
CHECK_SECONDS = 20.0
# How many addresses are asked when each sends on to the next one.
_MOST_ASKED = 4

NO_ACCESS, HOST_CHANGED, NOT_PUBLIC, NO_ANSWER = "no_access", "host_changed", "not_public", "no_answer"
MOVED = "moved"
WHY_NOT = {
    NO_ACCESS: "This repository doesn't know the panel's key.",
    HOST_CHANGED: "The Git host isn't the one it was. Check its fingerprint before you go on.",
    NOT_PUBLIC: "This Git host isn't reachable from the internet, so the panel doesn't connect to it.",
    MOVED: "The Git host sends this address on to a page that isn't a repository. Check the address.",
}
NOT_AN_ADDRESS = "That isn't the address of a Git repository."
NO_SSH = "This server can't read private repositories yet: ssh isn't installed on it."
_CHANGED = ("REMOTE HOST IDENTIFICATION HAS CHANGED", "Host key verification failed")
_REFUSED = re.compile(
    r"permission denied|access denied|could not read username|authentication failed"
    r"|repository\b.*\bnot found|could not be found|repository\b.*\bdoes not exist"
    r"|does not appear to be a git repository|cannot find repository|is not authorized to", re.IGNORECASE
)
# git may not follow (``only_there``).
_SENT_ON = re.compile(r"returned error: 30\d")
_NO_BRANCH = re.compile(r"Remote branch (.+) not found in upstream")
# Git runs this when a server asks who it is, and only then.
_TOKEN_HELPER = """!f() { test "$1" = get && echo username=x-access-token && echo "password=$TETRA_GIT_TOKEN"; }; f"""

# A web or ssh address. Not a path on this server, not an option, and not a helper program.
_GIT_ADDRESS = re.compile(
    r"(?:(?:https?|ssh|git)://[^\s-]\S*|[A-Za-z0-9_][\w.-]*@[A-Za-z0-9_][\w.-]*:[^\s-]\S*)"
)


def is_git_address(value: str) -> bool:
    return _GIT_ADDRESS.fullmatch(value) is not None


def _over_ssh(address: str) -> bool:
    return address.startswith("ssh://") or "://" not in address


def _as_anybody(address: str) -> str:
    """The address that is read without a key. Empty: it can't be, as a host asks everybody for a
    key over SSH. The big ones give the same code over https, so nobody has to know the difference."""
    if not _over_ssh(address):
        return address
    repository = repository_of(address)
    return f"https://{repository.host}/{repository.path}" if repository and repository.host in KNOWN_HOSTS else ""


def _not_there(problem: NotPublic) -> BuildError:
    if isinstance(problem, NoSuchName):
        return BuildError(
            message=f"The name {problem} couldn't be looked up. Check the repository's address, or try again in a moment.",
            code=502,
        )
    return BuildError(message=WHY_NOT[NOT_PUBLIC], code=422)


def _need_ssh() -> None:
    """Without it git's shell says "ssh: not found", which reads like an answer of the host."""
    if shutil.which("ssh") is None:
        raise BuildError(message=NO_SSH, code=503)


def _reason(said: str) -> str:
    """Why a repository couldn't be read, from what git and ssh wrote."""
    if any(words in said for words in _CHANGED):
        return HOST_CHANGED
    if _SENT_ON.search(said):
        return MOVED
    return NO_ACCESS if _REFUSED.search(said) else NO_ANSWER


@dataclass(frozen=True, slots=True)
class Read:
    """Whether a repository can be read, and who its host said it was."""

    ok: bool
    reason: str = ""
    host_key: str = ""


class Builder:
    def __init__(
        self,
        *,
        runner: CommandRunner | None = None,
        stream_runner: StreamRunner | None = None,
        docker_bin: str = "docker",
        nixpacks_bin: str = "nixpacks",
        git_bin: str = "git",
        workdir: str = "/tmp/tetra-builds",
        github_token: str = "",
    ) -> None:
        self._run = runner or _default_runner
        self._stream = stream_runner or _default_stream_runner
        self.docker = docker_bin
        self.nixpacks = nixpacks_bin
        self.git = git_bin
        self.workdir = workdir.rstrip("/")
        self.github_token = github_token
        # Set when the token isn't the panel's own but one for a single repository.
        self.app_token = ""

    def with_token(self, token: str) -> "Builder":
        """One that reads github.com with this token, for one build. The shared one stays as it is,
        because several builds can use it at once."""
        other = copy.copy(self)
        other.github_token = other.app_token = token
        return other

    def _git_for(self, git_url: str, panel_access: bool) -> tuple[list[str], dict[str, str]]:
        """``git`` and its variables, with the panel's token for private repositories on
        github.com if it may be used. In the address, git would save the token in the folder,
        and from there it would get into the app's image. Git offers it only when GitHub asks:
        GitHub refuses a token that has expired for public repositories too."""
        if not (panel_access and self.github_token and git_url.startswith(_GITHUB)):
            return [self.git], {}
        options = ["-c", "credential.helper=", "-c", f"credential.{_GITHUB}.helper={_TOKEN_HELPER}"]
        return [self.git, *options], {"TETRA_GIT_TOKEN": self.github_token}

    def _encoded(self) -> str:
        return base64.b64encode(f"x-access-token:{self.github_token}".encode()).decode()

    def _scrub(self, text: str) -> str:
        """Never let the token reach a build log or error surface."""
        if not self.github_token:
            return text
        return text.replace(self.github_token, "***").replace(self._encoded(), "***")

    async def _exec(
        self, argv: list[str], *, cwd: str | None = None, on_line: LineSink | None = None,
        env: dict[str, str] | None = None,
    ) -> str:
        """Run a command. When ``on_line`` is given, stream each output line to it live
        (used for the long build step); otherwise capture and return the output."""
        try:
            if on_line is not None:
                async def scrubbed(line: str) -> None:
                    await on_line(self._scrub(line))

                rc, out = await self._stream(argv, cwd, scrubbed)
                err = ""
            else:
                rc, out, err = await self._run(argv, cwd, **({"env": env} if env else {}))
        except OSError as exc:
            raise BuildError(message=f"{argv[0]} not available: {exc}", code=503) from exc
        if rc != 0:
            detail = _cut(self._scrub(err.strip() or out.strip() or f"{argv[0]} failed"))
            raise BuildError(message=f"{detail} (exit {rc})", code=502)
        return out

    async def _has_dockerfile(self, src_dir: str) -> bool:
        rc, _, _ = await self._run(["test", "-f", f"{src_dir}/Dockerfile"], None)
        return rc == 0

    async def readable(
        self, git_url: str, *, access: GitAccess | None = None, panel_access: bool = False
    ) -> Read:
        """Whether git can read this repository now. Fetches nothing."""
        if access is None and not is_git_address(git_url):
            raise BuildError(message=NOT_AN_ADDRESS, code=422)
        if access is None and not (git_url := _as_anybody(git_url)):
            return Read(False, NO_ACCESS)
        if access is not None:
            _need_ssh()
        try:
            async with asyncio.timeout(CHECK_SECONDS):
                if access is None:
                    return await self._look_on_web(git_url, panel_access)
                async with ssh_for(access) as ssh:
                    address = access.repository.ssh_url
                    read = await self._look([self.git, "ls-remote", "--heads", "--", address], ssh.env)
                    return replace(read, host_key=ssh.host_key())
        except NotPublic as problem:
            return Read(False, NO_ANSWER if isinstance(problem, NoSuchName) else NOT_PUBLIC)
        except TimeoutError:
            return Read(False, NO_ANSWER)

    async def _on_web(self, git_url: str, panel_access: bool) -> tuple[list[str], str, dict[str, str]]:
        """The command, the address and the variables with which git reads only from where it was checked."""
        if not is_web_address(git_url):
            raise BuildError(message=NOT_AN_ADDRESS, code=422)
        git, env = self._git_for(git_url, panel_access)
        way = await only_there(git_url)
        return [*git, *way.options], way.address, {**env, **way.env}

    async def _sent_on_to(self, git_url: str, panel_access: bool) -> str:
        """Where the host sends this address on to, with .git at the end for example, or to the new name
        of a repository. Empty: to no repository."""
        git, address, env = await self._on_web(git_url, panel_access)
        _, _, said = await self._run([*git, "ls-remote", "--heads", "--", address], None, env={**env, **TRACE})
        return sent_on_to(git_url, said)

    async def _look_on_web(self, git_url: str, panel_access: bool) -> Read:
        for left in reversed(range(_MOST_ASKED)):
            git, address, env = await self._on_web(git_url, panel_access)
            read = await self._look([*git, "ls-remote", "--heads", "--", address], env)
            if read.reason != MOVED or not left or not (git_url := await self._sent_on_to(git_url, panel_access)):
                break
        return read

    async def _fetch_from_web(self, git_url: str, panel_access: bool, ref: str, dest: str, commit: str) -> None:
        for left in reversed(range(_MOST_ASKED)):
            git, address, env = await self._on_web(git_url, panel_access)
            try:
                return await self._fetch(git, address, ref, dest, commit, env)
            except BuildError as exc:
                if _reason(exc.message) != MOVED or not left:
                    raise
                if not (git_url := await self._sent_on_to(git_url, panel_access)):
                    raise

    async def _look(self, argv: list[str], env: dict[str, str]) -> Read:
        try:
            rc, out, err = await self._run(argv, None, **({"env": env} if env else {}))
        except OSError as exc:
            raise BuildError(message=f"{argv[0]} not available: {exc}", code=503) from exc
        return Read(True) if rc == 0 else Read(False, _reason(err or out))

    async def _clone_with(self, access: GitAccess, ref: str, dest: str, commit: str) -> None:
        _need_ssh()
        try:
            async with ssh_for(access) as ssh:
                await self._fetch([self.git], access.repository.ssh_url, ref, dest, commit, ssh.env)
        except NotPublic as exc:
            raise _not_there(exc) from exc
        except BuildError as exc:
            logger.warning("git clone failed for %s@%s: %s", access.repository.key, ref, exc.message)
            reason = _reason(exc.message)
            why = WHY_NOT.get(reason)
            if reason == HOST_CHANGED and access.repository.host not in KNOWN_HOSTS:
                why = f"{why} Check access in the app's Git settings to see it."
            raise BuildError(message=f"{why} ({exc.message})" if why else exc.message, code=exc.code) from exc

    async def _fetch(
        self, git: list[str], address: str, ref: str, dest: str, commit: str, env: dict[str, str]
    ) -> None:
        if commit:
            await self._exec([self.git, "init", "--quiet", dest])
            await self._exec([*git, "-C", dest, "fetch", "--depth", "1", "--", address, commit], env=env)
            await self._exec([self.git, "-C", dest, "checkout", "--quiet", "--detach", "FETCH_HEAD"])
        else:
            try:
                await self._exec([*git, "clone", "--depth", "1", "--branch", ref, "--", address, dest], env=env)
            except BuildError as exc:
                if _NO_BRANCH.search(exc.message):
                    raise BuildError(message=f"There is no branch '{ref}' in this repository.", code=422) from exc
                raise

    async def clone(
        self, git_url: str, ref: str, dest: str, *, commit: str = "", panel_access: bool = False,
        access: GitAccess | None = None,
    ) -> str:
        """Shallow-clone ``ref`` of ``git_url`` into ``dest``; return the resolved commit SHA.
        With ``commit`` exactly that commit is fetched, wherever the branch is now.

        ``panel_access`` lets it read what the panel's own GitHub token can read. Only for the
        platform's own apps: whoever can deploy a repository can read it.

        With ``access`` its repository is read with that key, however ``git_url`` is written."""
        if commit and not _WHOLE_SHA.match(commit):
            raise BuildError(message="That isn't a whole commit id.", code=422)
        if access is not None:
            await self._clone_with(access, ref, dest, commit)
            return await self._commit_in(dest)
        # Checked here as well as when it is saved: rows can be older than that check.
        if not is_git_address(git_url):
            raise BuildError(message=NOT_AN_ADDRESS, code=422)
        if not (git_url := _as_anybody(git_url)):
            # It would fail anyway, after connecting to wherever the address leads.
            raise BuildError(message=WHY_NOT[NO_ACCESS], code=422)
        try:
            await self._fetch_from_web(git_url, panel_access, ref, dest, commit)
        except NotPublic as exc:
            raise _not_there(exc) from exc
        except BuildError as exc:
            message = self._scrub(exc.message)
            if _reason(exc.message) == MOVED:
                message = f"{WHY_NOT[MOVED]} ({message})"
            elif "could not read Username" in exc.message or "Authentication failed" in exc.message:
                if self.app_token:
                    hint = "GitHub didn't let the panel read this repository just now. Deploy again in a moment."
                elif panel_access and git_url.startswith(_GITHUB):
                    hint = (
                        "GitHub didn't accept the panel's GITHUB_TOKEN. It may have expired."
                        if self.github_token else
                        "Authentication required: this looks like a private repository. "
                        "Set GITHUB_TOKEN on the host (a PAT with repo:read) to deploy it."
                    )
                elif "Authentication failed" in exc.message:
                    hint = "The user name or password in the repository's address was refused."
                else:
                    hint = (
                        "This repository is private, or its address is wrong. "
                        "A private one needs a deploy key, in the app's Git settings."
                    )
                message = f"{hint} ({message})"
            logger.warning("git clone failed for %s@%s: %s", git_url, ref, message)
            raise BuildError(message=message, code=exc.code) from exc
        return await self._commit_in(dest)

    async def _commit_in(self, dest: str) -> str:
        out = await self._exec([self.git, "-C", dest, "rev-parse", "HEAD"])
        sha = out.strip()
        return sha if _SHA.match(sha) else ""

    async def _describe(self, dest: str, commit: str) -> Source:
        rc, out, _ = await self._run([self.git, "-C", dest, "log", "-1", "--format=%an%x00%s"], None)
        author, _, message = out.strip("\n").partition("\0") if rc == 0 else ("", "", "")
        return Source(commit=commit, author=author.strip()[:120], message=message.strip()[:300])

    @staticmethod
    def _folder(dest: str, folder: str) -> str:
        """The folder to build, which may not lead out of the repository, also not by a link."""
        if not folder:
            return dest
        root = os.path.realpath(dest)
        path = os.path.realpath(os.path.join(root, folder))
        if not path.startswith(root + os.sep) or not os.path.isdir(path):
            raise BuildError(message=f"There is no folder '{folder}' in this repository.", code=422)
        return os.path.join(dest, folder)

    @staticmethod
    def _refuse_links_out(repo: str, names: list[str] | None = None) -> None:
        """Nixpacks runs on the server as the panel's user and follows links, so one in the
        repository could show it any file that the panel can read, such as its `.env`.
        With ``names`` only those files in ``repo``'s own folder are looked at."""
        root = os.path.realpath(repo)
        paths = (
            (os.path.join(repo, name) for name in names) if names is not None else
            (os.path.join(at, name) for at, folders, files in os.walk(repo) for name in folders + files)
        )
        for path in paths:
            if os.path.islink(path):
                target = os.path.realpath(path)
                if target != root and not target.startswith(root + os.sep):
                    raise BuildError(
                        message=f"'{os.path.relpath(path, repo)}' is a link to a file outside "
                        "this repository.",
                        code=422,
                    )

    async def detect_port(self, image: str, wanted: Sequence[int] = ()) -> int:
        """The EXPOSE port of a built image that gets the visitors (0 if none declared): the first
        of ``wanted`` that it has, else a usual one for web servers. Docker lists them sorted as
        text, so the first says nothing. 443 is the last choice: the router speaks plain HTTP.
        2019 is where Caddy is administered, from inside only."""
        out = await self._exec([self.docker, "inspect", "--format", "{{json .Config.ExposedPorts}}", image])
        try:
            ports = json.loads(out.strip() or "null")
        except json.JSONDecodeError:
            return 0
        if not isinstance(ports, dict):
            return 0
        exposed: list[int] = []
        for key in ports:
            number, _, protocol = str(key).partition("/")
            if number.isdigit() and protocol in ("", "tcp"):
                exposed.append(int(number))
        if len(exposed) > 1:
            exposed = [port for port in exposed if port != 2019]
        for port in (*wanted, *_WEB_PORTS):
            if port in exposed:
                return port
        return next((port for port in exposed if port != 443), exposed[0] if exposed else 0)

    async def build(
        self, src_dir: str, image: str, *, on_line: LineSink | None = None,
        options: BuildOptions | None = None, wanted_ports: Sequence[int] = (),
    ) -> BuildResult:
        """Build ``src_dir`` into ``image`` — Dockerfile if present, else Nixpacks.

        ``on_line`` (when given) receives each build-output line live, so the deploy
        can stream real build logs instead of freezing until the build finishes.
        """
        options = options or BuildOptions()
        # One word each, so that no name is taken for an option of the command.
        variables = [f"{name}={value}" for name, value in options.variables.items()]
        if await self._has_dockerfile(src_dir):
            if on_line is not None and (options.build_command or options.start_command):
                await on_line(
                    "This app has a Dockerfile, so the build command and start command in "
                    "Settings aren't used."
                )
            await self._exec(
                [self.docker, "build", "-t", image, *(f"--build-arg={v}" for v in variables), src_dir],
                on_line=on_line,
            )
            builder = "dockerfile"
        else:
            argv = [self.nixpacks, "build", src_dir, "--name", image, *(f"--env={v}" for v in variables)]
            if options.build_command:
                argv.append(f"--build-cmd={options.build_command}")
            if options.start_command:
                argv.append(f"--start-cmd={options.start_command}")
            await self._exec(argv, on_line=on_line)
            builder = "nixpacks"
        return BuildResult(image=image, builder=builder, port=await self.detect_port(image, wanted_ports))

    async def build_from_git(
        self, git_url: str, ref: str, *, project: str, commit: str = "",
        options: BuildOptions | None = None, on_line: LineSink | None = None,
        on_source: SourceSink | None = None, panel_access: bool = False,
        wanted_ports: Sequence[int] = (), build_id: str = "", access: GitAccess | None = None,
    ) -> BuildResult:
        """Clone + build a git repo into a ``tetra-<project>:<sha>-<build_id>`` image. Without the
        id, building a commit again with other settings would replace the image that a rollback
        goes back to."""
        logger.info("building project '%s' from %s@%s", project, git_url, ref)
        dest = f"{self.workdir}/{project}"
        await self._exec(["rm", "-rf", dest])
        sha = await self.clone(git_url, ref, dest, commit=commit, panel_access=panel_access, access=access)
        src_dir = self._folder(dest, options.folder if options else "")
        # Docker itself only reads these two. Other links point into the image.
        self._refuse_links_out(src_dir, ["Dockerfile", ".dockerignore"])
        if not await self._has_dockerfile(src_dir):
            await asyncio.to_thread(self._refuse_links_out, dest)
        if on_source is not None:
            await on_source(await self._describe(dest, sha))
        tag = sha[:12] if sha else "latest"
        image = f"tetra-{project}:{tag}" + (f"-{build_id}" if build_id else "")
        result = await self.build(
            src_dir, image, on_line=on_line, options=options, wanted_ports=wanted_ports
        )
        result.commit = sha
        logger.info("built image %s via %s (commit %s)", result.image, result.builder, sha or "?")
        return result
