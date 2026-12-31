# Marketplace, step 0: the check of Compose files. Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `why_refused` judges a Compose file by what Compose makes of it, so that outside files can go through it later.

**Architecture:** Three rules are added to `app/services/compose_guard.py`; nothing else in the panel changes. Variables may stand only where they can't change what an app reaches. What is mounted has to be a volume's name or one of the harmless files. Another service may be named only if it is in the same file.

**Tech Stack:** Python 3.11, PyYAML, pytest.

**Spec:** `docs/superpowers/specs/2026-12-31-marketplace-design.md`, step 0.

## Global Constraints

- Branch `compose-check` from fresh `origin/main`; a pull request of its own. Merging and deploying each need the owner's yes.
- The set of refused templates in `tests/test_compose_guard.py` (`NEEDS_THE_SERVER | BRINGS_A_FILE`) stays as it is.
- Messages are plain words that continue "NAME can't be installed on a shared server: …".
- What isn't known is refused.
- No template of the catalogue uses a variable outside `environment`, `healthcheck`, `command`, `image`, `entrypoint`, `ports`, `pids_limit` and `mem_limit` (counted on 2026-12-31).
- Not here: names of containers, published ports, shared limits, registries. They belong to "Add from a link" (step 4).

## Review Focus

- `$NAME` without braces, and a variable in the *name* of an option or label: refused like `${NAME}`. (Task 1)
- `$$`, which Compose turns into a plain dollar sign: allowed. (Task 1)
- A mount whose `type` is `bind` with a bare name, or a type nobody knows: refused. (Task 2)
- Apps that are installed already: never asked again, so nothing that runs stops. (Task 3 looks at who asks.)
- `volumes_from: ["db:ro"]` with `db` in the same file: allowed, as one template needs it. (Task 2)

---

### Task 1: Variables only where they are harmless

**Files:**
- Modify: `app/services/compose_guard.py`
- Test: `tests/test_compose_guard.py`

**Interfaces:**
- Produces: `_WITH_VARIABLES: frozenset[str]`; `_has_variable(value: Any) -> bool`, which looks through lists and through the keys and values of mappings.

- [ ] **Step 1: Write the failing tests**

Added to the parameters of `test_an_app_that_could_reach_the_server_is_refused`:

```python
({"labels": ["${X:-tetra}=http://bank.example"]}, "variable"),
({"labels": {"$X": "http://bank.example"}}, "variable"),
({"volumes_from": ["${X:-container:other-db-1}"]}, "variable"),
({"network_mode": "service:${X:-db}"}, "variable"),
({"volumes": [{"type": "${T:-bind}", "source": "data", "target": "/x"}]}, "variable"),
```

Added to `test_an_ordinary_app_may_run`:

```python
{"image": "nginx:${TAG:-1}", "environment": {"A": "${A:-1}"}, "ports": ["${P:-22}:22"], "mem_limit": "${M:-1g}"},
{"labels": {"price": "5$$"}},
```

And for the top of the file, in `test_nothing_of_others_is_joined`: `{"volumes": {"${X:-data}": {}}}`.

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_compose_guard.py -q`
Expected: the six refusals FAIL (they answer `None`); the two ordinary ones pass.

- [ ] **Step 3: Implement**

`_WITH_VARIABLES` holds the eight options of the Global Constraints. `_has_variable` removes `$$` and then looks for `$`. In `_refuse_service`, after the options that aren't known: every option outside `_WITH_VARIABLES` that has one is refused with `it uses a variable where none is allowed (OPTION)`. The existing tests for variables in `volumes` and `privileged` expect "folder of the server" and "full access", so the new rule comes last in `_refuse_service`. In `why_refused`, the names of `services`, `volumes` and `networks` are looked at in the same way.

- [ ] **Step 4: Run them to see them pass**

Run: `pytest tests/test_compose_guard.py -q`
Expected: PASS, the list of refused templates included.

- [ ] **Step 5: Commit**: `fix: a variable in a Compose file can't change what the check has seen`

### Task 2: Only a volume's name, and only services of the same file

**Files:**
- Modify: `app/services/compose_guard.py`, `app/catalog/templates.json` (one template)
- Test: `tests/test_compose_guard.py`

**Interfaces:**
- Consumes: Task 1's order of rules.
- Produces: `_refuse_service(service: dict[str, Any], names: set[str]) -> str | None`, where `names` are the file's services; `_refuse_mount(source: str, kind: str) -> str | None`, where `kind` is the long form's `type`, or `""`.

- [ ] **Step 1: Write the failing tests**

Refused:

```python
({"volumes": [{"type": "bind", "source": "data", "target": "/x"}]}, "folder of the server"),
({"volumes": ["da/ta:/x"]}, "folder of the server"),
({"volumes": [{"type": "npipe", "source": "data", "target": "/x"}]}, "folder of the server"),
({"volumes_from": ["other-db-1"]}, "another app"),
({"network_mode": "service:other"}, "network"),
```

Ordinary: `{"volumes": [{"type": "volume", "source": "data", "target": "/x"}]}`, `{"volumes": [{"type": "bind", "source": "/etc/localtime", "target": "/etc/localtime"}]}`. The ordinary `{"network_mode": "service:db"}` moves to a test of its own, whose file has a service `db`, together with `{"volumes_from": ["db:ro"]}`.

- [ ] **Step 2: Run them to see them fail**

Run: `pytest tests/test_compose_guard.py -q`
Expected: the five refusals FAIL.

- [ ] **Step 3: Implement**

A source passes when it is empty, one of `_HARMLESS_FILES`, or matches `[A-Za-z0-9][A-Za-z0-9_.-]*` with `kind` in `("", "volume")`. The Docker socket keeps its own message. `volumes_from` and `network_mode: service:` pass only for a name in `names`; `:ro` and `:rw` are cut off first.

- [ ] **Step 4: One template writes its volume with a slash at the end**

`memos` has `memos/:/var/opt/memos`. In `templates.json` it becomes `memos:/var/opt/memos`, with a line in `app/catalog/NOTICE.md` that says our copy differs. Test:

```python
def test_every_template_that_is_offered_names_its_volumes_properly():
    assert "memos" not in refused_templates()
```

- [ ] **Step 5: Run them to see them pass**

Run: `pytest tests/test_compose_guard.py tests/test_app_catalog.py -q` (and whichever files `grep -l templates.json tests/*` names)
Expected: PASS.

- [ ] **Step 6: Commit**: `fix: an app may only mount volumes of its own`

### Task 3: The check and Compose agree

**Files:**
- Create: `tests/test_compose_guard_real.py`
- Modify: `docs/OPERATIONS.md` (what a template may ask), the design's status line

**Interfaces:**
- Consumes: `why_refused`, `normalize_compose_for_engine`, `load_catalog`.

- [ ] **Step 1: Write the test that asks Compose itself**

It starts nothing: `docker compose -p check -f - --env-file /dev/null config --format json`. Skipped where `docker compose version` fails. For every offered template whose text Compose accepts, the answer must have: no mount of type `bind` except of `_HARMLESS_FILES`; no `volumes_from` that begins with `container:`; no label that begins with `tetra`. Up to eight run at a time, so that it ends within about a minute. A second test hands the same reader the three texts of the design and expects it to find each of them: it proves that the reader sees something.

- [ ] **Step 2: Run it**

Run: `pytest tests/test_compose_guard_real.py -q`
Expected: PASS, and the number of templates that Compose accepted is above 250.

- [ ] **Step 3: See who asks the check**

Run: `grep -rn "why_refused(\|refused_templates(" app --include='*.py'`
Expected: only the installation and the catalogue's list. Apps that run aren't asked, so no app stops.

- [ ] **Step 4: The whole suite and ruff**

Run: `ruff check .` and `pytest`
Expected: clean and green, on SQLite and on PostgreSQL if the panel's move has been merged by then.

- [ ] **Step 5: Commit**: `test: the check of Compose files is compared with Compose itself`

Then one independent review of the branch, its findings mended, and the pull request.
