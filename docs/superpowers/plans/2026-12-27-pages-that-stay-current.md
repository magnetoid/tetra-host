# Pages that stay current: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Projects, a project's Overview, Deployments and the first page of an app or database show what is true now,
without a reload.

**Architecture:** One client hook, `useStaysCurrent(busy)`, on top of today's `useRefresh`, and one component,
`<StaysCurrent busy>`, for pages made on the server. No new endpoint. Two things that a page read every 30 seconds would
otherwise make worse are put right: the error page tries again by itself, and the project's mail comes from the panel's
30-second memory instead of asking the mail server each time.

**Tech stack:** Next.js 16, React 19, Vitest (`apps/console`); FastAPI, pytest (`app`).

**Spec:** `docs/superpowers/specs/2026-12-27-site-pictures-design.md`, Part 1. Part 2 (pictures) gets its own plan after
the trial on the server.

## Global constraints

- Every 30 seconds; every 3 while something is being deployed; not at all while the window is hidden; at once when it is
  shown again.
- Settings and forms don't refresh. What a person has typed, opened or scrolled to stays as it is.
- A service's page that is open beside the map leaves the slow reading to the map.
- No file outside `src/plugins/` imports a plugin. Interface text: plain words, sentence case, no em dashes.
- Branch `site-pictures`, from `origin/main`. Its own pull request.

## Review focus

1. A push starts a deployment while somebody reads the log of the newest one: they stay at the one they read (Task 2).
2. The panel restarts while pages are open: they come back by themselves (Task 3).
3. An app's page beside the map: one slow reading, not two; a running backup there still reads every 3 seconds (Task 1).
4. The mail server is slow or silent while Overview stands open: at most one question in 30 seconds (Task 3).
5. A name half typed into "Find a project", or into a confirmation: still there after a reading (Task 2).

---

### Task 1: the hook

**Files:**
- Modify: `apps/console/src/components/project/use-refresh-while.ts`
- Modify: `apps/console/src/plugins/core/project-map.tsx` (its own `QUICK`, `SLOW` and `useRefresh` go)
- Test: `apps/console/src/components/project/use-refresh.test.tsx`

**Interfaces:**
- Consumes: `useRefresh(every: number | null)`, `BesideMap` (`./beside-map`, true for what is open beside the map).
- Produces: `useStaysCurrent(busy: boolean): void`; `StaysCurrent({ busy = false }: { busy?: boolean }): null`.
  `useRefreshWhile` and `KeepRefreshing` stay for the backup screens of the server and of mail.

- [ ] **Step 1: failing tests**

```tsx
it("reads the page every half minute, and every three seconds while something is on its way", () => {
  const { rerender } = renderHook(({ busy }) => useStaysCurrent(busy), { initialProps: { busy: false } })
  pass(29_000)
  expect(router.refresh).not.toHaveBeenCalled()
  pass(1000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
  rerender({ busy: true })
  pass(6000)
  expect(router.refresh).toHaveBeenCalledTimes(3)
})

it("leaves the slow reading to the map when it is beside it", () => {
  const wrapper = ({ children }: { children: ReactNode }) => <BesideMap value={true}>{children}</BesideMap>
  const { rerender } = renderHook(({ busy }) => useStaysCurrent(busy), { wrapper, initialProps: { busy: false } })
  pass(60_000)
  expect(router.refresh).not.toHaveBeenCalled()
  rerender({ busy: true })
  pass(3000)
  expect(router.refresh).toHaveBeenCalledTimes(1)
})
```

- [ ] **Step 2:** `pnpm -s vitest run src/components/project/use-refresh.test.tsx` → FAIL, `useStaysCurrent` isn't exported.
- [ ] **Step 3:** implement both: `busy` → 3000, else beside the map → `null`, else 30 000. The map calls
  `useStaysCurrent(map.cards.some((c) => c.service?.deploying))`; it stands outside its own `BesideMap`.
- [ ] **Step 4:** the same command, and `src/plugins/core/map-screen.test.tsx` → PASS.
- [ ] **Step 5:** commit `feat(console): one way for pages to stay current`.

### Task 2: the pages

**Files:**
- Modify: `src/plugins/core/project-list.tsx`, `overview-screen.tsx`, `app-overview-screen.tsx`, `deployment-list.tsx`,
  `src/plugins/databases/database-page.tsx` (all under `apps/console/`)
- Test: `projects-screen.test.tsx`, `overview-screen.test.tsx`, `app-overview-screen.test.tsx`,
  `deployments-screen.test.tsx`, `database-page.test.tsx` beside them

**Interfaces:**
- Consumes: Task 1's `useStaysCurrent` and `StaysCurrent`.
- What is busy: Projects, any project with a running deployment; Overview as a list, any service that is `deploying`; an
  app, a running deployment; Deployments, one that runs and isn't the chosen one (that one reports for itself); a
  database, a running backup or restore.

- [ ] **Step 1: failing tests.** In `projects-screen.test.tsx` "keeps up while something is on its way, and only then"
  becomes:

```tsx
it("stays current, and keeps up while something is on its way", () => {
  vi.useFakeTimers()
  vi.clearAllMocks()
  const { unmount } = open()
  act(() => vi.advanceTimersByTime(29_000))
  expect(router.refresh).not.toHaveBeenCalled()
  act(() => vi.advanceTimersByTime(1000))
  expect(router.refresh).toHaveBeenCalledTimes(1)
  unmount()
  projects[0].deployments.unshift({ ...projects[0].deployments[0], id: "new", status: "building", liveAt: null })
  open()
  act(() => vi.advanceTimersByTime(3000))
  expect(router.refresh).toHaveBeenCalledTimes(2)
})

it("keeps what is typed when the page is read again", async () => {
  const { rerender } = open()
  const find = screen.getByRole("searchbox", { name: "Find a project" })
  await userEvent.type(find, "harb")
  rerender(<ProjectList projects={structuredClone(projects)} newItems={[]} now={now.toISOString()} />)
  expect(find).toHaveValue("harb")
  expect(screen.getAllByRole("listitem")).toHaveLength(1)
})
```

  For the four other pages one test each, "stays current": opened with nothing running and fake timers, `router.refresh`
  is called once after 30 seconds. For Deployments also:

```tsx
it("stays at the deployment that is read when a newer one starts", async () => {
  history.replaceState(null, "", "/projects/harbor-cafe/apps/web/deployments")
  const [read] = await backend<Deployment[]>("/console/projects/harbor-cafe/deployments?env=production&app=web")
  await open("harbor-cafe")
  expect(new URL(location.href).searchParams.get("id")).toBe(read.id)
})
```

- [ ] **Step 2:** run the five files → the new tests FAIL.
- [ ] **Step 3:** put the hook or the component in each page, in place of `useRefreshWhile` and of `KeepRefreshing` with
  its condition. In `DeploymentList`, when the chosen one's id isn't the address's `id`, set it there with
  `history.replaceState` in an effect on `current.id`; the rest of the address stays. Next reads the new address at the next
  refresh, also beside the map, where `id` is passed on as it is.
- [ ] **Step 4:** the five files → PASS. In the sample console (`TETRA_SAMPLE_DATA=1 pnpm console:dev`): open Deployments
  without `id`, start another deployment in a second tab, wait for one reading → the chosen one hasn't changed, the new one
  is on top of the list. If Next doesn't take the new address over, use `router.replace(address, { scroll: false })`.
- [ ] **Step 5:** commit `feat(console): projects, services and deployments stay current`.

### Task 3: when something doesn't answer

**Files:**
- Modify: `apps/console/src/components/shell/load-error.tsx`; Create: `load-error.test.tsx` beside it
- Modify: `app/modules/mail/project_api.py` (`_all`, `listing`); Test: `tests/test_console_mail.py`

**Interfaces:**
- Produces: `ProjectMailService._all(*, now: bool = True)`; `listing` asks with `now=False`, which reads
  `list_domains()` from the 30-second memory. Writes empty that memory already (`mailcow.py`, `_CACHE_KEYS`).

- [ ] **Step 1: failing tests**

```tsx
it("tries again by itself, but not while nobody looks", () => {
  vi.useFakeTimers()
  const retry = vi.fn()
  render(<LoadError error={new Error("down")} unstable_retry={retry} />)
  expect(screen.getByText(/It tries again by itself\./)).toBeInTheDocument()
  act(() => vi.advanceTimersByTime(10_000))
  expect(retry).toHaveBeenCalledTimes(1)
  vi.spyOn(document, "hidden", "get").mockReturnValue(true)
  act(() => void document.dispatchEvent(new Event("visibilitychange")))
  act(() => vi.advanceTimersByTime(60_000))
  expect(retry).toHaveBeenCalledTimes(1)
})
```

  In Python, with the fake mail server of that file: two `GET`s of the project's mail within 30 seconds ask it for its
  domains once; after a domain is added through the panel, the next `GET` has it; moving a domain into a project still asks
  the mail server itself.

- [ ] **Step 2:** `pnpm -s vitest run src/components/shell/load-error.test.tsx` and
  `pytest tests/test_console_mail.py` → FAIL.
- [ ] **Step 3:** give `useRefresh` its body as `useEvery(every: number | null, act: () => void)` in the same file, used by both;
  `LoadError` calls it with 10 000 and `unstable_retry`. The sentence: "The server didn't answer as expected. Nothing was
  changed. It tries again by itself." Change `_all` and `listing`.
- [ ] **Step 4:** both, and `use-refresh.test.tsx` → PASS.
- [ ] **Step 5:** one line in `apps/console/README.md` for people who write a page: "A page whose content changes by itself
  uses `StaysCurrent`". Commit `fix: an open page comes back by itself and doesn't tire the mail server`.

### At the end

- [ ] `pnpm console:check`, the whole `pytest`, `ruff check .`; the browser suites run on GitHub.
- [ ] In the sample console: Projects, Overview, an app, Deployments and a database, on a computer's and a phone's width:
  a reading moves nothing, closes no menu or dialog and keeps the scroll.
- [ ] One independent review of the whole branch, by the Review focus above.
