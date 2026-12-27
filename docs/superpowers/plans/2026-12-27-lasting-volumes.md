# Lasting Volumes Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An app deployed from Git keeps the files of the folders its owner names, through every deploy, rollback and restart of the panel.

**Architecture:** The table `app_volumes` says which folders an app keeps. `app/services/app_volumes.py` owns those rows; `app/services/volume_filling.py` gets the Docker volumes ready before a version starts (make, give to the image's user, bring files along). `DeploysService` calls both, checks an app with volumes again after the swap, and puts the last working version back when it doesn't answer. Console, CLI and AI tools use `/api/v1/apps/{project}/volumes`.

**Tech Stack:** FastAPI, SQLAlchemy 2 async, Alembic, Docker Compose, Next.js console, argparse CLI.

**Spec:** `docs/superpowers/specs/2026-12-27-customers-on-their-own-design.md`, Part 2 and "For all four".

## Global Constraints

- A deploy or a removal never deletes files that the person didn't name.
- At most 10 volumes per app. Name: lowercase letters, digits and dashes, at most 30, starting with a letter or digit. Folder: absolute, at most 200 characters, no `..`, no comma, colon or `$`, not `/`, not `/proc`, `/sys`, `/dev`, `/etc`, `/bin`, `/usr`, `/lib` nor inside them, and neither inside nor around another attached volume's folder.
- Every query is by `tenant_id`. Everybody in the team sees volumes; owners and managers change them (`require_team_manager`).
- Only apps from Git. Installed, imported and preview stacks can't be given volumes.
- Must work on Python 3.11, SQLite 3.26 (no `RETURNING` on update, no `NULLS LAST`, at most 999 values) and Docker 26.
- No new dependency and no new image: helpers run in `import_helper_image`. New table through Alembic, parent `0031_deploy_keys` or the head when Task 1 starts.
- Interface words: "account", "team"; plain sentences, sentence case, no em dashes.
- Exact texts:
  - `Files in this folder stay when you deploy. Everything else starts fresh.`
  - `The change applies at the next deploy.`
  - `Not used by the app`
  - `The new version didn't answer after it took over, so the last working version is back. The files stay as the new version left them.`
  - `The new version didn't answer after it took over. There is no earlier version to go back to, so it stays up.`

## What the plan decides beyond the spec

- **The running version is stopped, not paused, while its files are copied.** A paused container is woken by Docker when Compose replaces it, and gets up to 10 seconds to write into a folder that was already copied. Stopped in the ordinary way it finishes its writing first, and nothing runs until the new version starts. A failure before the swap starts it again. Visitors get an error for as long as the copy takes, once, at the first deploy with the volume.
- **When files come along.** The container that is there now decides, not a flag that a crash could leave wrong. It may run, restart over and over, or be stopped; of several, the one started last counts, and one that never started doesn't.

  | The app's container | The volume | What happens |
  |---|---|---|
  | none at all | any | nothing to bring |
  | has the volume at this folder | any | nothing |
  | has it at another folder | empty | files of the new folder come along |
  | has it at another folder | has files | the volume's files stay; the log says so |
  | doesn't have it | `used`, has files | the volume's files stay; the log says so |
  | doesn't have it | empty or not there | files come along |
  | doesn't have it | not `used`, has files | an interrupted copy: cleared, then files come along |

  `used` only protects files from being cleared. It turns true for every volume that any container of the app has, in whatever state, also for a detached one, and right before the swap for all that are attached. It never turns back.
- **A volume is the app's own only by its Docker label** (`com.docker.compose.project` equals the stack). "blog" with a template's volume `x_db` and "blog_x" with `db` make the same Docker name. Whatever clears, fills, looks into or deletes a volume checks the label first.
- **A new, empty volume starts with what the image has in that folder**, as Docker does it, but the panel does it itself (the mount says `nocopy`). Docker would give the folder back to root each time a container is made.
- **An image that declares the folder with `VOLUME`** makes Compose carry the old mount over by itself. Where a volume was detached or moved away from such a folder, the new version explicitly gets a fresh unnamed volume there.
- **Room.** Before the app is stopped, what will be copied is compared with the free disk, and the free disk is watched during the copy. With less than 2 GB left the deploy fails and says so.
- **The step `live` stays open until the second check, and going back if needed, are done**, so a restart of the panel at any point goes on with it.
- **A first version that fails its second check stays up**, so its place in the plan and its name stay too: its deployment is failed but has `live_at`.
- **A removal always ends last.** It ends the deployment first and waits for it, instead of telling it what to do with the data. Otherwise the name would be free, and another team's app could start under it, while the old deployment still works there.

## Review Focus

- The app writes on after a deploy that failed halfway: the next deploy brings the newest files, not the first copy. (Task 3)
- An app that is stopped or crash-looping when its first volume is added: its files come along, and the deploy that fixes it works. (Task 3)
- An app whose folder doesn't exist yet, or is a file: an empty volume in the first case, a deploy that fails with the running version going on in the second. (Tasks 2, 3)
- Somebody presses Restart, or a backup starts, while files are being copied. (Task 3)
- An app is removed, with its data kept or not, while a deploy of it is copying, starting or checking. (Task 5)

---

### Task 1: What an app keeps

**Files:**
- Create: `app/models/app_volume.py`, `alembic/versions/0032_app_volumes.py`, `app/services/app_volumes.py`
- Modify: `app/models/__init__.py`, `app/services/deployment_history.py` (`remove_app_data` deletes the rows; `forget_app` doesn't)
- Test: `tests/test_app_volumes.py`

**Interfaces:**
- Produces:
  - `AppVolume`: `id` String(36), `tenant_id` String(36), `project` String(255), `name` String(30), `path` String(200), `attached` Boolean, `used` Boolean, `made_at`. Unique `(tenant_id, project, name)`. Unique by path among the attached is checked in the service, because a partial index would differ between SQLite and Postgres.
  - `Volume` (frozen dataclass): `name: str`, `path: str`, `used: bool`, `attached: bool`; method `docker_name(stack: str) -> str` gives `f"{stack}_{name}"`.
  - `class VolumeProblem(Exception)` with `message`, `code`.
  - `clean_name(value: str) -> str`, `clean_path(value: str) -> str` (drops a trailing slash, collapses `//`), both raise `VolumeProblem` 422.
  - `AppVolumes(session)` with
    - `async all(tenant_id, project) -> list[Volume]` by name
    - `async add(tenant_id, project, name, path) -> Volume` (409 when the name exists, 409 for the 11th, 422 for an overlapping folder)
    - `async move(tenant_id, project, name, path) -> Volume`
    - `async attach(tenant_id, project, name) -> Volume`, `async detach(tenant_id, project, name) -> Volume`
    - `async forget(tenant_id, project, name) -> None` (409 while attached)
    - `async mark_used(tenant_id, project, names: Iterable[str]) -> None`

- [ ] **Step 1: Write the failing tests**

```python
@pytest.mark.parametrize("path", ["/", "/etc", "/usr/lib/x", "/app/../etc", "app", "/a,b", "/a:b", "/a$b", "", "/proc/1"])
def test_folders_that_cant_be_kept(path): ...                        # VolumeProblem 422
def test_a_folder_is_written_one_way(): assert clean_path("/app//uploads/") == "/app/uploads"
def test_library_isnt_lib(): assert clean_path("/library") == "/library"
@pytest.mark.parametrize("name", ["", "Up", "a_b", "-a", "a" * 31])
def test_names_that_arent_allowed(name): ...
def test_two_volumes_cant_share_or_nest_folders(): ...                # /app/data against /app/data, /app/data/x and /app
def test_a_detached_volume_doesnt_hold_its_folder(): ...              # add at the same folder works; attaching the first again is 422
def test_the_eleventh_is_refused_and_detached_ones_count(): ...
def test_another_team_sees_and_changes_nothing(): ...
def test_removing_the_app_forgets_them_and_a_new_first_deploy_doesnt(): ...
def test_the_migration_goes_up_down_and_up_again(tmp_path): ...       # as in tests/test_deploy_keys.py
```

- [ ] **Step 2: Run** `pytest tests/test_app_volumes.py -q`. Expected: import errors.
- [ ] **Step 3: Implement.** `add`, `move` and `attach` take the team's write turn first (`QuotaService(session, tenant_id).wait_turn()`), so two at once can't pass the same check.
- [ ] **Step 4: Run** `pytest tests/test_app_volumes.py tests/test_deploy_keys.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: an app from Git can say which folders it keeps`

### Task 2: What Docker is asked for

**Files:**
- Modify: `app/services/docker_engine.py`
- Test: `tests/test_docker_engine.py`

**Interfaces:**
- Produces, on `DockerEngine`; helpers run in `import_helper_image`, without a network, as `f"{FILLER}{stack}-{word}"` with `FILLER = "tetra-fill-"`:
  - `async make_volume(self, stack: str, name: str) -> str`: `docker volume create` with the labels `com.docker.compose.project` and `com.docker.compose.volume`, then reads the label back. `DockerEngineError` 409 when the volume is another stack's or nobody's. All below take only a volume that this gave back.
  - `async owners_of(self, volumes: list[str]) -> dict[str, str]`: the stack label of each that exists.
  - `async is_empty(self, volume: str) -> bool`, `async clear(self, volume: str) -> None`, `async give_to(self, volume: str, owner: tuple[int, int]) -> None` (its top folder only).
  - `async unnamed_volume(self) -> str`: a fresh one, with Docker's random name, which `remove_stack` already knows how to delete.
  - `async image_user(self, image: str) -> tuple[int, int] | None`: `(0, 0)` for root or no user, `None` when it can't tell. A name is looked up in `/etc/passwd` and `/etc/group`, read with `docker create` and `docker cp`, so nothing of the image runs.
  - `async declared_folders(self, image: str) -> set[str]`: its `VOLUME` list.
  - `async bring_files(self, container: str, folder: str, volume: str, *, enough_room: Callable[[], bool]) -> bool`: `docker cp CONTAINER:FOLDER/. -` piped into `docker cp - HELPER:/v`, where the helper has the volume at `/v` and is never started. Owners, modes and files over 8 GB stay right that way. `False` when the folder isn't there. `DockerEngineError` when it is a file, when either half fails, or when `enough_room` says no. It returns only after both processes have ended.
  - `async bring_from_image(self, image: str, folder: str, volume: str) -> bool`: the same from a container that is made and removed (`rm -v`) without being started.
  - `async size_to_bring(self, container: str, folder: str) -> int`: with `size_of_volumes` when the folder is in or above a mounted volume, plus `SizeRw` of `docker inspect --size`.
  - `async newest_container(self, stack: str) -> StackContainer | None`: `id`, `state` (Docker's word), `mounts: dict[str, str]` from folder to volume name; stopped ones too, never one that wasn't started.
  - `remove_stack(volumes=True)` also removes the stack's fillers.

- [ ] **Step 1: Write the failing tests** with the fake runner that the file already has

```python
def test_a_volume_is_made_as_compose_would_make_it(): ...             # both labels, name "shop_uploads"
@pytest.mark.parametrize("label", ["blog", ""])
def test_another_stacks_volume_of_that_name_is_refused(label): ...     # 409
@pytest.mark.parametrize("user, owner", [("", (0, 0)), ("root", (0, 0)), ("1000", (1000, 0)), ("1000:1001", (1000, 1001)), ("node", (1000, 1000)), ("node:www", (1000, 82)), ("nobody-here", None)])
def test_who_the_image_runs_as(user, owner): ...
def test_helpers_are_removed_also_after_an_error_or_a_cancel(): ...
def test_a_folder_that_isnt_there_brings_nothing(): ...                # "Could not find the file" -> False
def test_a_failed_half_fails_the_whole(): ...
def test_a_copy_that_runs_out_of_room_ends_both_processes(): ...
def test_a_folder_in_a_volume_counts_with_the_volumes_size(): ...
def test_of_two_containers_the_one_started_last_counts(): ...
def test_removing_a_stack_with_its_volumes_ends_a_copy_into_them(): ...
```

- [ ] **Step 2: Run** `pytest tests/test_docker_engine.py -q`. Expected: the new ones fail with `AttributeError`.
- [ ] **Step 3: Implement.** The two processes of `bring_files` are joined by an OS pipe, through a third injectable runner `joined: Callable[[list[str], list[str], Callable[[], bool]], Awaitable[tuple[int, str, int, str]]]` beside `runner` and `pipe_runner`.
- [ ] **Step 4: Run** the same. Expected: all pass.
- [ ] **Step 5: Commit** `feat: the engine fills a volume from a container`

### Task 3: Getting volumes ready

**Files:**
- Create: `app/services/volume_filling.py`
- Modify: `app/services/app_turns.py`, `app/modules/backups/runner.py`, `app/modules/apps/service.py` (`control_for_tenant`)
- Test: `tests/test_volume_filling.py`, `tests/test_backup_runner.py`

**Interfaces:**
- Consumes: Tasks 1 and 2.
- Produces:
  - In `app_turns.py`: `standing_still(stack: str)`, an async context manager with one holder per stack. It is apart from `one_at_a_time`, which a restore already holds when it makes its backup, and is always taken after it. `being_filled(stack)` marks a stack, and `refuse_while_filled(stack)` answers 409 `{stack} is being deployed. Try again when that is done.` Start, Stop and Restart call it.
  - In `runner.py`, `_standing_still`, `wake` and `recover` take the turn. What unpauses inside `_standing_still` is an inner function without it.
  - `VolumeFilling(engine, *, free: Callable[[], int])` with
    - `async refuse_strangers(stack: str, volumes: list[Volume]) -> None`: 409 for a volume under a wanted name with another label or none, and for one with this stack's label that `volumes` (attached and detached) doesn't name.
    - `async new_ones(stack: str, image: str, volumes: list[Volume], *, say) -> None`: makes what isn't there, puts in what the image has in that folder, and gives it to the image's user when that is known and isn't root. For a health copy, a preview, and an app without a container.
    - `ready(stack: str, image: str, volumes: list[Volume], *, say, mark_used) -> AsyncContextManager[dict[str, str]]`: does the table above and yields the folders that need a fresh unnamed volume. The body is the swap and what follows it. The app is stopped only when files come along. On an error, if the old container is still there and ran before, it is started again.

- [ ] **Step 1: Write the failing tests** (an engine fake whose volumes and container folders are dicts, so that what is in them can be asserted)

```python
@pytest.mark.parametrize("case", TABLE)                               # the seven rows, by content of the volume afterwards; also "used, but Docker has no such volume"
def test_when_files_come_along(case): ...
@pytest.mark.parametrize("state", ["running", "restarting", "paused", "exited"])
def test_files_come_along_whatever_the_app_is_doing(state): ...        # after a failure one that was stopped stays stopped
def test_the_app_is_stopped_before_the_copy_and_not_started_again_before_the_swap(): ...
def test_an_app_without_files_to_bring_isnt_stopped(): ...
def test_a_failed_copy_starts_the_app_again(): ...
def test_after_a_failed_swap_the_next_try_brings_the_newest_files(): ...
def test_files_are_safe_when_the_swap_fails_after_the_old_container_is_gone(): ...  # then detach, deploy, attach, deploy
def test_a_new_volume_has_the_images_files_and_belongs_to_its_user(): ...
def test_files_that_came_along_keep_their_owners(): ...
def test_an_unknown_user_is_said_in_the_log_and_goes_on(): ...
def test_too_little_room_fails_before_the_app_is_stopped(): ...
def test_a_volume_of_the_same_name_from_another_team_is_never_touched(): ...  # "blog_x" + "db" against "blog" + "x_db"
def test_a_detached_volume_leaves_a_folder_that_the_image_declares(): ...
def test_start_stop_and_restart_are_refused_until_the_swap_is_checked(): ...
def test_a_backup_waits_until_the_swap_is_done_and_the_other_way_round(): ...
def test_waking_a_cut_off_backup_after_a_restart_waits_too(): ...
def test_a_restore_that_backs_up_first_doesnt_wait_for_itself(): ...
```

- [ ] **Step 2: Run** `pytest tests/test_volume_filling.py -q`. Expected: import errors.
- [ ] **Step 3: Implement.** The deploy log says when it waits for a backup. Starting the app again is shielded from cancelling.
- [ ] **Step 4: Run** `pytest tests/test_volume_filling.py tests/test_backup_runner.py tests/test_backup_restore.py tests/test_backup_interrupted.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: the files of an app come along into its new volume`

### Task 4: Deploys keep the volumes

**Files:**
- Modify: `app/modules/deploys/service.py` (`compose_for_image`, `_run_deploy`, `_go_live`, `_replace`, `_stack`, `_go_on`, `_roll_back`, `was_live`), `app/services/health.py`, `app/modules/deploys/recovery.py`
- Test: `tests/test_deploy_volumes.py`, `tests/deploy_fakes.py`

**Interfaces:**
- Consumes: Tasks 1 and 3.
- Produces:
  - `compose_for_image(image, port, env=None, volumes: Sequence[Volume] = ()) -> str`; without volumes the text is what it is today. Mounts are written in the long form with `volume: {nocopy: true}`; `fresh: dict[str, str]` adds the unnamed volumes as external ones.
  - `_stack(..., settings_of: str = "")` loads the volumes of `settings_of or project` and returns them too. For a preview that is its app.
  - `HealthCheck.answers(stack, *, port, path, seconds, host, say) -> None`: `_wait` on a stack that is up. `run` and `answers` take `given_up: Callable[[], bool]` and raise `HealthCheckStopped` within a second once it is true.
  - `async _last_working(self, tenant_id, project, *, but: str) -> Deployment | None`: the newest ready deployment that isn't removed, whose image is there or can be pulled.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_deploy_mounts_the_attached_volumes_only(host): ...
def test_an_app_without_volumes_is_started_as_before(host): ...         # same compose text, one check
def test_the_copy_gets_empty_volumes_of_its_own_and_they_go(host): ...
def test_a_rollback_keeps_todays_volumes(host): ...
def test_going_on_after_a_restart_does_the_step_again(host): ...        # and starts a stopped app again when it fails
@pytest.mark.parametrize("first", [True, False])
def test_a_restart_during_the_second_check_checks_again(host, first): ...  # the app keeps its TenantResource
def test_a_preview_has_its_own_and_brings_no_files(host): ...
def test_a_preview_goes_on_after_its_apps_volume_was_deleted(host): ...
def test_strangers_volumes_stop_it_before_the_build(host): ...          # host.built == []
def test_a_version_that_dies_after_the_swap_is_replaced_by_the_last_one(host): ...  # today's variables and volumes, status error, exact text
def test_without_an_earlier_version_it_stays_up_and_keeps_its_name(host): ...       # exact text, live_at set, TenantResource still there
def test_an_earlier_version_whose_image_is_gone_counts_as_none(host): ...
def test_when_going_back_fails_too_both_reasons_are_in_the_log(host): ...
def test_a_first_deploy_that_fails_leaves_no_volume_behind(host): ...   # never used: deleted. Used: recorded as kept data before the name is free
```

- [ ] **Step 2: Run** `pytest tests/test_deploy_volumes.py -q`. Expected: failures about missing volumes.
- [ ] **Step 3: Implement.** The volumes are read once per deployment, for the copy and the swap alike. The second check runs only for apps with attached volumes, never for previews. `was_live` also counts a deployment with `live_at`. `refuse_strangers` runs before the build, not for previews, whose name was checked when they were made. `steps.finish()` moves out of `_replace`: the step `live` ends after the second check or after going back, in `_go_live` and `_go_on` alike, and `live_at` is saved in the same write. `close_interrupted_deployments` removes leftover fillers before anything goes on. An unnamed volume that a named one replaced is deleted once the second check has passed. After going back, the earlier deployment gets a new `live_at`, so that the console shows what runs.
- [ ] **Step 4: Run** `pytest tests/test_deploy_volumes.py tests/test_deploy_rollback.py tests/test_previews.py tests/test_health_check.py tests/test_deploy_cancel.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: an app from Git keeps its files through a deploy`

### Task 5: Removing an app while it is being deployed

**Files:**
- Modify: `app/modules/deploys/service.py` (`stop_deployments`, `_replace`, `_go_live`, `delete_preview_for_tenant`), `app/modules/apps/service.py` (`remove_for_tenant`), `app/services/kept_data.py`
- Test: `tests/test_service_remove.py`, `tests/test_kept_data.py`, `tests/test_previews.py`

**Interfaces:**
- Produces:
  - `stop_deployments(tenant_id, project) -> None` now returns only when every deployment of the app has ended. One that builds, or waits for a turn, is cancelled; a copy is ended; the health checks give up within a second; a `compose up` is waited for. After 45 seconds it raises `DockerEngineError` 409 `{project} is still being deployed. Try again in a minute.`, and nothing was removed.
  - A deployment that finds its app removed raises `AppRemoved` and takes nothing down: the removal does that, after it.
  - `kept_data.keep` adds to the volumes that an existing row names, and refuses a row of another team.

- [ ] **Step 1: Write the failing tests**

```python
def test_kept_data_survives_a_removal_during_the_swap(host): ...        # fails today: remove_stack(volumes=True)
def test_deleted_data_is_gone_after_a_removal_during_the_swap(host): ...
def test_a_removal_during_the_copy_starts_nothing_and_keeps_the_files(host): ...   # one KeptData row, in the app's environment
def test_a_removal_during_the_second_check_ends_it_and_puts_nothing_back(host): ...
def test_the_name_isnt_free_before_the_deployment_has_ended(host): ...  # another team's install gets "taken"
def test_a_deployment_that_doesnt_end_stops_the_removal(host): ...      # 409, app and data as they were
def test_a_preview_removed_while_it_starts_leaves_nothing(host): ...    # its row goes after the deployment has ended
```

- [ ] **Step 2: Run** `pytest tests/test_service_remove.py -q`. Expected: the first fails because the volumes are gone.
- [ ] **Step 3: Implement.** No session may hold SQLite's write lock while it waits. `_removed` is looked at before the copy, before the swap, after it, and before an earlier version is put back.
- [ ] **Step 4: Run** `pytest tests/test_service_remove.py tests/test_kept_data.py tests/test_deploy_cancel.py tests/test_previews.py -q`. Expected: all pass.
- [ ] **Step 5: Commit** `fix: an app removed while it is deployed keeps the data it should keep`

### Task 6: The API

**Files:**
- Create: `app/modules/deploys/volume_routes.py`
- Modify: `app/modules/deploys/plugin.py`, `app/api/routes.py` (today's `GET` moves out), `app/api/contracts.py`, `app/modules/deploys/service.py` (`volumes_of_app`, `delete_volume`), `tests/test_plugin_guards.py`, the OpenAPI snapshot
- Test: `tests/test_app_volumes_api.py`

**Interfaces:**
- Produces, under `/api/v1`:
  - `GET /apps/{project}/volumes` → today's fields, plus `can_change: bool` and `volumes: [{name, path, attached, in_use, holds_files}]`. `in_use` (the running version has it at this folder) is null when Docker doesn't answer within `LIST_STACKS_SECONDS`, which happens while files are copied. `holds_files`: true when the volume is `used` and Docker has it under this stack's label, false when it isn't there, null when Docker doesn't answer. No container is started to find out.
  - `POST /apps/{project}/volumes` `{name, path}` → 201
  - `PATCH /apps/{project}/volumes/{name}` `{path?, attached?}`
  - `DELETE /apps/{project}/volumes/{name}?confirm=NAME` → 204
- Audit: `app.volume_add`, `app.volume_move`, `app.volume_detach`, `app.volume_attach`, `app.volume_delete`.

- [ ] **Step 1: Write the failing tests**

```python
def test_a_manager_adds_moves_detaches_attaches_and_deletes(): ...
def test_a_member_may_only_look(): ...                                  # 403
def test_another_teams_app_is_refused(): ...                            # 403 on all four, as the GET answers today
def test_installed_imported_and_preview_apps_are_refused(): ...         # 409
def test_deleting_needs_the_name(): ...                                 # 422, nothing deleted
def test_an_attached_volume_cant_be_deleted(): ...                      # 409
def test_one_the_running_version_still_has_cant_be_deleted(): ...       # 409 "The running version still uses it. Deploy first."
def test_it_isnt_deleted_while_the_app_is_deployed_or_restored(): ...   # 409 at once, no waiting
def test_another_teams_volume_of_the_same_name_isnt_deleted_or_shown(): ...
def test_looking_starts_no_container(): ...
def test_its_row_stays_when_docker_couldnt_delete_it(): ...             # 502
def test_nothing_changes_while_provider_actions_are_off(): ...          # deleting: 403
```

- [ ] **Step 2: Run** `pytest tests/test_app_volumes_api.py -q`. Expected: 405 and missing fields.
- [ ] **Step 3: Implement**, sort the routes in `tests/test_plugin_guards.py`, and run `UPDATE_SNAPSHOTS=1 pytest tests/test_openapi_snapshot.py`.
- [ ] **Step 4: Run** `pytest tests/test_app_volumes_api.py tests/test_plugin_guards.py tests/test_openapi_snapshot.py tests/test_console_volumes.py tests/test_apps_api.py -q`. Expected: all pass; the snapshot differs only in these routes.
- [ ] **Step 5: Commit** `feat: volumes of an app over the API`

### Task 7: CLI and AI tools

**Files:**
- Modify: `tetra_cli/client.py`, `tetra_cli/cli.py`, `tetra_cli/mcp.py`
- Test: `tests/test_cli_volumes.py`, the MCP tests

**Interfaces:**
- `tetra apps volumes APP` lists as today, then the app's own volumes with "in use", "from the next deploy" or "Not used by the app".
- `tetra apps volumes APP add NAME PATH | move NAME PATH | detach NAME | attach NAME | delete NAME [--yes]`. `delete` asks for the name; `--yes` skips the question. Changes end with `The change applies at the next deploy. Run: tetra deploys redeploy APP`.
- AI tool `add_app_volume(project, name, path)` with `write: True`; `app_volumes` shows the new fields. No tool detaches, moves or deletes.

- [ ] **Step 1: Write the failing tests:** each command's method, path and body through `httpx.MockTransport`; `delete` with a wrong name sends nothing; the list of tools has `add_app_volume` and none whose name holds `detach` or `delete` with `volume`; with `path="/app/uploads"` and `confirm=true` it sends `POST /api/v1/apps/blog/volumes`, and without `confirm` nothing.
- [ ] **Step 2: Run** them. Expected: failures about unknown arguments.
- [ ] **Step 3: Implement.** `path` goes into `_FREE_TEXT` in `tetra_cli/mcp.py`, because it travels in the body. The old form without an action must go on working in scripts.
- [ ] **Step 4: Run** `pytest tests/test_cli_volumes.py tests/ -k "mcp or cli" -q`. Expected: all pass.
- [ ] **Step 5: Commit** `feat: volumes from the CLI, and an AI app may add one`

### Task 8: The console

**Files:**
- Create: `apps/console/src/plugins/core/volumes-editor.tsx` and its test
- Modify: `apps/console/src/plugins/core/volumes-section.tsx`, `src/contract/volumes.ts`, `src/components/project/remove-service.tsx`, `src/sample/backend.ts`, `app/modules/console/{service,view}.py`, `apps/console/e2e/`
- Test: the component tests beside them, `tests/test_console_volumes.py`

**Interfaces:**
- `GET /console/projects/{slug}/volumes` also answers `project` (the name for `/api/v1/apps/{project}/volumes`), `canChange`, `fromGit` and `volumes`. Changes go to the routes of Task 6.

- [ ] **Step 1: Write the failing tests:** adding shows the volume with "From the next deploy" and offers **Deploy now**; a member sees no buttons; **Detach** says "Its files stay. It isn't backed up any more; its newest backup stays while the app exists."; a detached one shows `Not used by the app` with **Attach again** and **Delete its files**, which stays disabled until the name is typed; an app from Git gets "Also delete its data", off by default, when it is removed; a preview's page says its volumes are empty and go with it; the server's refusals are shown next to the field.
- [ ] **Step 2: Run** `pnpm -s vitest run` on these files. Expected: failures.
- [ ] **Step 3: Implement**, with the sample backend answering the same routes and refusals.
- [ ] **Step 4: Run** `pnpm -s typecheck`, `pnpm -s eslint src e2e`, the vitest files and `pytest tests/test_console_volumes.py -q`. Expected: all pass. Look at the page in the sample console, wide and at 375 px, light and dark.
- [ ] **Step 5: Commit** `feat: the Volumes page adds, moves and detaches`

### Task 9: A real Docker, backups, and the words

**Files:**
- Create: `tests/test_real_volumes.py`, `.torsor/architecture/decisions/0032-volumes-of-apps-from-git.md`
- Modify: `.github/workflows/ci.yml` (a step in "The panel with a real Docker"), `tests/test_backup_items.py`, `docs/OPERATIONS.md`, `CLAUDE.md`, `.torsor/`

- [ ] **Step 1: Write the tests**, run only with `TETRA_REAL_DOCKER=1`

```python
def test_a_file_outlives_a_deploy_a_rollback_and_a_restart(): ...
def test_files_written_before_the_volume_come_along_with_their_owners(): ...
def test_an_app_that_isnt_root_can_write_to_its_new_volume(): ...       # USER by number and by name; folder in the image and not
def test_compose_takes_the_volume_for_its_own(): ...                    # no "not created by Docker Compose", and `down --volumes` deletes it
def test_what_an_app_writes_until_its_end_is_in_the_volume(): ...        # one that appends all the time, one that writes on SIGTERM
def test_a_declared_folder_lets_go_of_a_detached_or_moved_volume(): ...  # VOLUME in the image; its other declared folder keeps its files
def test_a_file_of_more_than_8_gb_comes_along(): ...                     # sparse
def test_a_version_that_dies_after_the_swap_gives_way_to_the_last_one(): ...
def test_removing_the_app_keeps_or_deletes_the_volume_as_asked(): ...
```

  And without Docker, in `tests/test_backup_items.py`: a Git app's volume is an item, a detached one isn't, and after **Attach again** its key is the same, so its old backup can be restored.

- [ ] **Step 2: Implement** what they show to be missing. The assumptions about Docker that only these prove: who owns the files that came along, that `nocopy` leaves the folder's owner alone, and that Compose takes a volume made beforehand.
- [ ] **Step 3: Write** the section "Volumes of apps from Git" in `docs/OPERATIONS.md` (when files come along, how long the app is stopped, the disk it takes twice meanwhile, what going back can't undo), the decision record, and the changed lines of `CLAUDE.md` and `.torsor/`.
- [ ] **Step 4: Run** the whole suite, `ruff check .` and `pnpm console:check`. Expected: all pass. The real Docker tests run in CI.
- [ ] **Step 5: Commit** `test: volumes with a real Docker` and `docs: volumes of apps from Git`
