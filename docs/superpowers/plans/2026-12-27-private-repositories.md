# Private Repositories Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A customer deploys a private Git repository with an SSH deploy key that the panel makes and only that repository accepts.

**Architecture:** One key per team and repository, in the table `deploy_keys`. `app/services/deploy_keys.py` owns keys and answers "how does this team read this repository"; the answer (`GitAccess`) is handed to `Builder`, which writes the key to a file for one `git` process and deletes it. Console, CLI and AI tools use one small API, `/api/v1/repositories/*`.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, `cryptography` (already required), OpenSSH client, Next.js console, argparse CLI.

**Spec:** `docs/superpowers/specs/2026-12-27-customers-on-their-own-design.md`, Part 1 and "For all four".

## Global Constraints

- No answer, log line, audit entry or error ever holds a private key. It is stored only through `app/services/secrets.py`.
- Every query is by `tenant_id`; a key is used only for its own team's deploys.
- SSH addresses only ever connect to a public address that the panel looked up itself, also for the platform's own team. HTTPS clones stay as they are.
- Owners and managers make, change and remove keys (`require_team_manager`); everybody in the team sees the public half.
- No new dependency. New table through Alembic; take the parent that is the head when Task 3 starts (today `0027_mail_backups`; open branches add `0028` and `0030`).
- Interface words: "account", "team"; plain sentences, sentence case, no em dashes.
- Exact texts:
  - `The panel can read it.`
  - `This repository doesn't know the panel's key.`
  - `The Git host isn't the one it was. Check its fingerprint before you go on.`
  - `The key can't be read any more. Make a new one.`
  - `This Git host isn't reachable from the internet, so the panel doesn't connect to it.`
  - `For this Git host, enter the SSH address of the repository, such as git@git.example.com:acme/shop.git.`

## Review Focus

- The same repository typed in another way (`https://github.com/Acme/Shop.git/`, `git@github.com:acme/shop`): one key, found by every form. (Task 1)
- A new key is made but never pasted: deploys go on with the old one. (Task 3)
- Two deploys at once from one repository, an app and its preview: neither deletes the other's key file. (Task 2)
- A host name that resolves to both a public and a private address, or to another address at the next lookup: never connected to the private one. (Tasks 1, 2)
- A second team types the first team's repository: sees no key, gets "doesn't know the panel's key". (Tasks 3, 4)

---

### Task 1: What repository an address means, and whether its host may be reached

**Files:**
- Create: `app/services/repository.py`, `app/services/public_address.py`
- Test: `tests/test_repository.py`, `tests/test_public_address.py`

**Interfaces:**
- Produces:
  - `Repository` (frozen dataclass): `host: str`, `port: int`, `user: str`, `path: str`; properties `key: str` (what `deploy_keys.repository` holds) and `ssh_url: str`.
  - `repository_of(address: str) -> Repository | None`. `None` when only HTTPS is known for a host that isn't one of the three.
  - `KNOWN_HOSTS = ("github.com", "gitlab.com", "bitbucket.org")`, `add_key_url(repository: Repository) -> str` ("" for other hosts).
  - `class NotPublic(Exception)`; `async def public_address(host: str) -> str`: one address, or `NotPublic`.

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("address", [
    "https://github.com/Acme/Shop", "https://github.com/acme/shop.git/", "git@github.com:acme/shop.git",
    "ssh://git@github.com/acme/shop", "github.com/acme/shop",
])
def test_one_repository_however_it_is_typed(address):
    found = repository_of(address)
    assert found.key == "github.com/acme/shop"
    assert found.ssh_url == "ssh://git@github.com/acme/shop.git"

def test_another_host_keeps_its_user_port_and_capitals():
    found = repository_of("ssh://code@git.example.com:2222/Acme/Shop.git")
    assert (found.key, found.port) == ("git.example.com:2222/Acme/Shop", 2222)
    assert found.ssh_url == "ssh://code@git.example.com:2222/Acme/Shop.git"

def test_scp_style_of_another_host():
    assert repository_of("git@git.example.com:acme/shop.git").key == "git.example.com/acme/shop"

@pytest.mark.parametrize("address", ["https://git.example.com/acme/shop", "not an address", ""])
def test_no_ssh_way_known(address):
    assert repository_of(address) is None

def test_where_the_key_goes():
    assert add_key_url(repository_of("github.com/acme/shop")) == "https://github.com/acme/shop/settings/keys/new"
    assert add_key_url(repository_of("gitlab.com/a/b/c")) == "https://gitlab.com/a/b/c/-/settings/repository#js-deploy-keys-settings"
    assert add_key_url(repository_of("git@git.example.com:a/b")) == ""

# test_public_address.py; `looked_up` patches the loop's getaddrinfo
@pytest.mark.parametrize("answers", [
    ["127.0.0.1"], ["10.0.0.5"], ["172.17.0.1"], ["192.168.1.2"], ["169.254.169.254"], ["100.64.0.1"],
    ["::1"], ["fe80::1"], ["fd00::1"], ["::ffff:10.0.0.5"], ["0.0.0.0"], ["224.0.0.1"],
    ["140.82.121.4", "10.0.0.5"],
])
def test_not_public(looked_up, answers):
    looked_up(answers)
    with pytest.raises(NotPublic):
        asyncio.run(public_address("git.example.com"))

def test_public(looked_up):
    looked_up(["140.82.121.4"])
    assert asyncio.run(public_address("git.example.com")) == "140.82.121.4"

def test_an_unknown_name(looked_up):
    looked_up(OSError("no such host"))
    with pytest.raises(NotPublic):
        asyncio.run(public_address("nowhere.example"))
```

- [ ] **Step 2: Run** `pytest tests/test_repository.py tests/test_public_address.py -q`. Expected: import errors.
- [ ] **Step 3: Implement both files.** Only the three known hosts ignore capitals and take HTTPS as SSH. `public_address` refuses when *any* answer isn't `ipaddress.ip_address(...).is_global` or is multicast; an IPv4 address inside IPv6 counts as its IPv4 address.
- [ ] **Step 4: Run** the same. Expected: all pass.
- [ ] **Step 5: Commit** `feat: know a repository by any of its addresses, and whether its host is public`

### Task 2: Git over SSH with a key for one call

**Files:**
- Create: `app/services/git_ssh.py`
- Modify: `app/services/builder.py` (`clone`, `build_from_git`), `tests/deploy_fakes.py` (`build` takes and records `access`)
- Test: `tests/test_git_ssh.py`

**Interfaces:**
- Consumes: `Repository`, `public_address`.
- Produces:
  - `GitAccess` (frozen dataclass, `repr` without the key): `repository: Repository`, `private_key: str`, `host_key: str` (`"<type> <base64>"` lines, `""` = accept and report what the host shows).
  - `async with ssh_for(access: GitAccess) -> SshCall`; `SshCall.env: dict[str, str]`, `SshCall.host_key() -> str` (what the host showed, read from the file).
  - `clear_old_files() -> None`, called in `lifespan` of `app/main.py` beside `close_interrupted_deployments`.
  - `HOST_KEYS: dict[str, str]` for the three hosts; `fingerprint(public: str) -> str` (`SHA256:…`).
  - `Builder.clone(..., access: GitAccess | None = None)`, `Builder.build_from_git(..., access: GitAccess | None = None)`.
  - `Builder.readable(git_url: str, *, access: GitAccess | None = None, panel_access: bool = False) -> Read`; `Read(ok: bool, reason: str, host_key: str)` with reason one of `""`, `"no_access"`, `"host_changed"`, `"not_public"`, `"no_answer"`.

- [ ] **Step 1: Get the three hosts' keys** from their own pages (GitHub's `api.github.com/meta` and "GitHub's SSH key fingerprints", GitLab's "GitLab.com SSH host keys fingerprints", Bitbucket's "Configure SSH"). Write the source beside each. Check each key's fingerprint against the published one.
- [ ] **Step 2: Write the failing tests**

```python
def test_git_gets_the_key_for_one_call_only(monkeypatch):      # runner records env and reads the files it names
    ...
    assert seen.argv[:2] == ["git", "clone"] and "ssh://git@github.com/acme/shop.git" in seen.argv
    assert seen.key == PRIVATE and seen.key_mode == 0o600 and seen.folder_mode == 0o700
    command = shlex.split(seen.env["GIT_SSH_COMMAND"])
    for option in ("HostName=140.82.121.4", "HostKeyAlias=github.com", "IdentitiesOnly=yes", "IdentityAgent=none",
                   "BatchMode=yes", "StrictHostKeyChecking=yes", "GlobalKnownHostsFile=/dev/null", "ConnectTimeout=15"):
        assert option in command
    assert command[1:3] == ["-F", "/dev/null"]
    assert not Path(seen.key_path).exists()

@pytest.mark.parametrize("end", [RuntimeError, asyncio.CancelledError])
def test_the_file_goes_whatever_happens(end): ...
def test_two_calls_at_once_have_files_of_their_own(): ...
def test_the_file_is_never_in_the_folder_that_is_built(): ...
def test_a_host_that_isnt_public_is_never_asked():             # the runner isn't called; NotPublic -> BuildError 422 with the exact text
def test_an_unknown_host_is_accepted_once_and_reported():       # host_key="" -> StrictHostKeyChecking=accept-new, Read.host_key is what the file got
def test_files_from_before_a_restart_are_cleared(): ...
def test_a_key_isnt_in_the_repr(): assert PRIVATE not in repr(access)

@pytest.mark.parametrize(("said", "reason", "message"), [
    ("git@github.com: Permission denied (publickey).", "no_access", "This repository doesn't know the panel's key."),
    ("ERROR: Repository not found.", "no_access", "This repository doesn't know the panel's key."),
    ("Host key verification failed.", "host_changed", "The Git host isn't the one it was. Check its fingerprint before you go on."),
    ("ssh: connect to host x port 22: Connection timed out", "no_answer", None),
])
def test_failures_in_plain_words(said, reason, message): ...    # both readable() and clone()
def test_without_access_everything_is_as_before(): ...          # argv and env of clone equal today's
```

- [ ] **Step 3: Run** `pytest tests/test_git_ssh.py -q`. Expected: import errors.
- [ ] **Step 4: Implement.** Files go to a new `tempfile.mkdtemp` folder under `<workdir>-keys` (a sibling of the build folder), 0700. The command is made with `shlex.join`; no part of it comes from the address except the host used in `HostKeyAlias`. `readable` is `git ls-remote --heads -- <url>` with 20 seconds at most.
- [ ] **Step 5: Run** `pytest tests/test_git_ssh.py tests/test_builder.py tests/test_deploy_cancel.py tests/test_deploy_hooks.py tests/test_deploy_rollback.py -q`. Expected: all pass.
- [ ] **Step 6: Commit** `feat: git reads a repository over SSH with a key for one call`

### Task 3: Keys of a team

**Files:**
- Create: `app/models/deploy_key.py`, `alembic/versions/0031_deploy_keys.py`, `app/services/deploy_keys.py`
- Modify: `app/models/__init__.py`
- Test: `tests/test_deploy_keys.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - `DeployKey`: `id`, `tenant_id` String(36), `repository` String(500), `state` String(10) (`WAITING`/`IN_USE`), `public_key` String(200), `private_key` Text, `host_key` Text, `offered_host_key` Text, `made_at`, `checked_at` nullable. Unique `(tenant_id, repository, state)`.
  - `DeployKeys(session, builder)` with
    - `async get(tenant_id, address) -> KeyView`
    - `async make(tenant_id, address) -> KeyView` (replaces a waiting key)
    - `async check(tenant_id, address, *, panel_access) -> Check`; `Check(readable: bool, reason: str, message: str, key: KeyView)`
    - `async accept_host(tenant_id, address, fingerprint) -> KeyView`
    - `async remove(tenant_id, address) -> None`
    - `async access(tenant_id, address) -> GitAccess | None` (the key in use only)
  - `KeyView`: `repository`, `address` (SSH form), `add_url`, `in_use: Half | None`, `waiting: Half | None`, `host_fingerprint`, `offered_host_fingerprint`; `Half`: `public_key`, `fingerprint`, `made_at`, `checked_at`.
  - `class KeyProblem(Exception)` with `message`, `code`.

- [ ] **Step 1: Write the failing tests** (a fake builder whose `readable` answers from a set of accepted public keys)

```python
def test_a_key_is_made_once_and_its_private_half_is_encrypted(): ...  # row.private_key has no "PRIVATE KEY"; decrypt() gives an OpenSSH Ed25519 key; public_key starts "ssh-ed25519 " and ends " tetra github.com/acme/shop"
def test_the_first_check_puts_it_in_use(): ...
def test_a_new_key_waits_until_a_check_passes_with_it(): ...          # old stays in_use after a failed check, is gone after a passed one
def test_an_unpasted_new_key_doesnt_hide_that_the_old_one_works():     # readable True, waiting still there, message "The panel can read it."
def test_a_public_repository_needs_no_key(): ...                       # check without a key asks with access=None
def test_another_hosts_https_address_asks_for_the_ssh_one(): ...       # make -> KeyProblem 422, exact text
def test_the_host_key_is_kept_at_the_first_check_and_must_stay(): ...
def test_a_changed_host_is_accepted_only_by_its_fingerprint(): ...      # wrong fingerprint 409; right one replaces host_key, clears offered
def test_a_new_key_doesnt_accept_a_changed_host(): ...
def test_a_key_that_cant_be_decrypted_says_so(): ...                    # access() -> KeyProblem 409, exact text
def test_another_team_sees_and_uses_nothing(): ...                      # get, access, remove, accept_host with team B
def test_the_migration_goes_up_down_and_up_again(tmp_path): ...         # as in tests/test_ai_app_connections.py on its branch, or tests/test_alembic.py
```

- [ ] **Step 2: Run** `pytest tests/test_deploy_keys.py -q`. Expected: import errors.
- [ ] **Step 3: Implement.** `check` tries the waiting key first, then the one in use, then none. The host's key is read by a call without any key when it changed, so nothing is offered to a host nobody confirmed. One check at a time per team (`one_at_a_time(f"check:{tenant_id}")` from `app/services/app_turns.py`). The migration makes the table only when it isn't there, as `0027` does.
- [ ] **Step 4: Run** `pytest tests/test_deploy_keys.py tests/test_alembic.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: a team has a deploy key per repository`

### Task 4: Deploys use the key, and keys go when nobody needs them

**Files:**
- Modify: `app/modules/deploys/service.py` (`_run_deploy`), `app/services/deployment_history.py` (`remove_app_data`), `app/services/deploy_keys.py`, `app/services/scheduler.py`
- Test: `tests/test_private_deploys.py`

**Interfaces:**
- Produces: `async def repositories_in_use(session, tenant_id) -> set[str]` (keys from `AppSettings.repository`, `DeployHook.git_url` and `Deployment.git_url` with `removed_at IS NULL`); `async def drop_unused(now: datetime) -> int`, run by the scheduler once an hour.

- [ ] **Step 1: Write the failing tests** (with the `host` fixture of `tests/deploy_fakes.py`)

```python
def test_a_deploy_gets_the_key_of_its_team(host): ...              # built[-1].access.repository.key == "github.com/acme/shop"
def test_a_push_and_a_preview_use_it_too(host): ...
def test_a_new_repository_in_the_settings_brings_its_own_key(host): ...
def test_another_teams_deploy_of_the_same_repository_gets_none(host): ...
def test_the_key_goes_before_the_panels_token(host): ...            # platform team: access set, panel_access False
def test_a_waiting_key_isnt_used(host): ...
def test_a_key_that_cant_be_read_fails_the_deploy_in_plain_words(host): ...
def test_the_log_shows_no_key(host): ...
def test_removing_the_last_app_removes_the_key(host): ...
def test_a_second_app_of_the_repository_keeps_it(host): ...
def test_a_key_nobody_used_for_seven_days_goes(host): ...           # 6 days: stays; 8 days: gone; in use by an app: stays
```

- [ ] **Step 2: Run** `pytest tests/test_private_deploys.py -q`. Expected: FAIL (no `access`).
- [ ] **Step 3: Implement.** `remove_app_data` notes the app's repositories before it deletes their rows, then drops those keys that no other app of the team uses.
- [ ] **Step 4: Run** `pytest tests/test_private_deploys.py tests/test_kept_data.py tests/test_scheduler.py -q` and every test file that uses `deploy_fakes`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: deploys, pushes and previews read private repositories with the team's key`

### Task 5: The API

**Files:**
- Create: `app/modules/deploys/repositories.py` (router, included by the deploys plugin beside `routes.py`)
- Modify: `app/modules/deploys/plugin.py`, `tests/test_plugin_guards.py`, the OpenAPI snapshot
- Test: `tests/test_repositories_api.py`

**Interfaces:**
- Produces, all with `repository` as typed by the person:

| Route | Who | Answer |
|---|---|---|
| `GET /api/v1/repositories/key?repository=` | team | `RepositoryKeyOut` (fields of `KeyView`) |
| `POST /api/v1/repositories/key` `{repository}` | manager | 201 `RepositoryKeyOut` |
| `DELETE /api/v1/repositories/key?repository=` | manager | 204 |
| `POST /api/v1/repositories/check` `{repository}` | team | `{readable, reason, message, key: RepositoryKeyOut}` |
| `POST /api/v1/repositories/host` `{repository, fingerprint}` | manager | `RepositoryKeyOut` |

- [ ] **Step 1: Write the failing tests**

```python
def test_make_paste_check_deploy(client, host): ...            # the whole way, ends with a deployment whose build got the key
def test_a_member_may_look_and_check_but_not_change(client): ... # 403 for POST key, DELETE, host
def test_no_answer_holds_the_private_half(client): ...           # every answer above; "PRIVATE" and the stored text are in none
def test_a_stopped_team_changes_nothing(client): ...
def test_making_removing_and_accepting_are_in_the_audit_log(client): ... # deploy_key.make / deploy_key.remove / deploy_key.host, with the repository and nothing else
def test_a_login_in_the_address_is_refused(client): ...          # clean_repository's text, 422
def test_nothing_is_asked_while_provider_actions_are_off(client): ... # check -> 403
```

- [ ] **Step 2: Run** `pytest tests/test_repositories_api.py -q`. Expected: 404s.
- [ ] **Step 3: Implement**, sort the routes in `tests/test_plugin_guards.py`, run `UPDATE_SNAPSHOTS=1 pytest tests/test_openapi_snapshot.py` and read its diff: only these five routes.
- [ ] **Step 4: Run** `pytest tests/test_repositories_api.py tests/test_plugin_guards.py tests/test_openapi_snapshot.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(api): deploy keys of repositories`

### Task 6: CLI and AI tools

**Files:**
- Modify: `tetra_cli/client.py`, `tetra_cli/cli.py`, `tetra_cli/mcp.py`
- Test: `tests/test_cli.py`, `tests/test_mcp.py`

**Interfaces:**
- Produces: client `repository_key(repository)`, `make_repository_key(repository)`, `remove_repository_key(repository)`, `check_repository(repository)`, `accept_git_host(repository, fingerprint)`; commands `tetra deploys key show|make|check|rm|accept-host REPOSITORY` (`accept-host` also takes the fingerprint, `rm` needs `--yes`); tools `check_repository` (reads) and `make_deploy_key` (writes, `confirm`).

- [ ] **Step 1: Write the failing tests**

```python
def test_key_make_prints_the_public_half_and_where_it_goes(): ...   # the key on a line of its own, the add_url, "Leave write access off."
def test_key_check_exits_1_when_it_cant_be_read(): ...              # prints the message
def test_key_check_shows_both_fingerprints_when_the_host_changed(): ...
def test_key_rm_needs_yes(): ...
def test_deploys_git_leads_to_the_key_for_a_private_repository(): ... # `tetra deploys git` checks first; unreadable -> exit 1 and "tetra deploys key make <repository>"
def test_ai_apps_check_and_make_but_dont_remove_or_accept(): ...    # tool names; make refused without --allow-writes and without confirm
```

- [ ] **Step 2: Run** `pytest tests/test_cli.py tests/test_mcp.py -q -k "key or repository"`. Expected: FAIL.
- [ ] **Step 3: Implement.** `repository` joins `_FREE_TEXT`, because it goes into a query or a body, never into a path.
- [ ] **Step 4: Run** `pytest tests/test_cli.py tests/test_mcp.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat(cli, mcp): deploy keys`

### Task 7: The console

**Files:**
- Create: `apps/console/src/contract/repositories.ts`, `src/plugins/core/repository-key.tsx`, `src/plugins/core/repository-key.test.tsx`, `src/sample/repositories.ts`
- Modify: `src/plugins/core/new-project-form.tsx`, `git-section.tsx`, `src/sample/backend.ts`, `src/sample/store.ts`, their tests, `e2e/quality.spec.ts` (the Git settings page, if it isn't in the list)

**Interfaces:**
- Consumes: Task 5's answers in camelCase.
- Produces: `<RepositoryKey repository canChange onReadable? />`, used in both places. In the sample, a repository whose name holds `private` can't be read until its key was made and checked twice (the first check answers `no_access`).

What it shows:
- **New app:** Deploy first asks `check`. Readable: goes on as today. `no_access`: the form keeps everything typed and shows "The panel can't read this repository. Check the address, or use a private repository." with **Use a private repository**.
- **The key:** the public half with Copy; for the three hosts "Add deploy key on GitHub" (GitLab, Bitbucket) as a link in a new tab; "Leave 'Allow write access' off. The panel only reads."; **Check access**. After a pass: "The panel can read it." and Deploy.
- **Git settings:** fingerprint and day of the key in use, **Check access**, **Make a new key** ("The old key works until a check passes with the new one."). With a changed host: both fingerprints and **This is the right host**, which asks once more.
- A member sees the public half and Check access, and "Only team owners and admins can change this."

- [ ] **Step 1: Write the failing tests**

```tsx
it("leads from a repository it can't read to a key, and deploys after the check")
it("keeps what was typed when the check fails")
it("deploys a public repository without a word about keys")
it("asks for the SSH address of another host")
it("shows both fingerprints of a changed host and asks before it accepts")
it("lets a member copy and check, not change")
it("says that the old key works until the new one does")
```
and in `src/sample/backend.test.ts`: `it("answers for keys as the backend does")` with the same fields, 403 for a member, 422 texts.

- [ ] **Step 2: Run** `pnpm -s vitest run src/plugins/core src/sample`. Expected: the new ones FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pnpm -s typecheck`, `pnpm -s eslint src e2e`, the same vitest run, and the quality test for the two pages (light, dark, phone). Expected: clean.
- [ ] **Step 5: Look at both pages** in `console-sample`, wide and 375 px.
- [ ] **Step 6: Commit** `feat(console): private repositories`

### Task 8: A real Git server, installation, and the words

**Files:**
- Create: `tests/test_real_git_ssh.py`, `.torsor/architecture/decisions/0031-a-deploy-key-per-team-and-repository.md`
- Modify: `scripts/install.sh` (`openssh-client`), `scripts/check-production.sh`, `.github/workflows/ci.yml`, `docs/OPERATIONS.md` ("The GitHub token"), `CLAUDE.md` (CLI line, model), `apps/console/README.md`

- [ ] **Step 1: Write the test.** It starts `sshd` for itself on a free port of 127.0.0.1 with a host key, a user's `authorized_keys` and a bare repository in a temporary folder, and patches `public_address` to answer 127.0.0.1. Skipped where there is no `sshd`; required in CI (`TETRA_REAL_GIT=1` turns the skip into a failure).

```python
def test_a_private_repository_over_ssh(server): ...
    # check: no_access -> add the public half to authorized_keys -> readable -> clone gets the file and the commit
def test_another_host_key_stops_it(server): ...       # restart sshd with a new host key: host_changed, accept_host, readable
def test_no_key_file_is_left(server): ...             # the keys folder is empty, also after a failed clone
```

- [ ] **Step 2: Run** `pytest tests/test_real_git_ssh.py -q -s`. Expected: pass, not skipped, on a computer with `sshd`.
- [ ] **Step 3: Installation.** `check-production.sh` fails with "ssh isn't installed: private repositories can't be read" when `command -v ssh` finds nothing. Add the test to the CI job `The panel with a real Docker`.
- [ ] **Step 4: Documents.** OPERATIONS says how a customer's private repository works, what is refused, what changing `APP_SECRET` does to keys, and keeps the rule that the service user has no key of its own.
- [ ] **Step 5: Run everything:** `ruff check .`, the whole `pytest` in parts, `pnpm console:check`. Expected: green.
- [ ] **Step 6: Commit** `docs, ci: private repositories`

## After the last task

One fresh review of the whole branch, one pass of fixes, then ask before a pull request is opened.
