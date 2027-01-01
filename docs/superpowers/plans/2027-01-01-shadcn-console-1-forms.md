# shadcn/ui in the console, step 1: forms and notices

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every form, choice, window and notice of the console is made of the same shadcn/ui elements, in our colours.

**Architecture:** The elements get shadcn's shape and names in `apps/console/src/components/ui`. `Field` gives its label, help and
problem to whatever control is in it, through a context, so a form no longer joins ids by hand. Then the forms move over, area by
area, without a change in words, order or what is sent. A test keeps hand-made ones from coming back.

**Tech Stack:** Next.js 16, React 19, Tailwind 4, Radix (`react-dialog`, there already), lucide. One new package: `input-otp`.

**Spec:** `docs/superpowers/specs/2027-01-01-shadcn-console-design.md` (step 1 of 4)

## Global Constraints

- Work in `apps/console`. Read `node_modules/next/dist/docs/` before writing Next code.
- Colours only from the tokens of `globals.css`; no `dark:` classes and no new colours. Text in the interface doesn't change unless a task says so.
- We stay on Radix; no Base UI, no `cn` package (ours is `@/lib/cn`), nothing pasted by the shadcn CLI over our files.
- Forms of `components/auth` must work before the script has loaded: named controls, `method="post"`.
- No file outside `src/plugins/` imports a plugin. No HTML entities in JSX (lint).
- Every accessible name stays what it was: existing tests by label and role pass without being changed, except where a task says so.

## Review Focus

1. A password manager or the phone fills a field before the script has loaded: what was filled is what is sent.
2. Somebody signs in with a backup code, which isn't six digits: there is a way to type it.
3. A code pasted as "123 456": its six digits are taken, and it is sent once.
4. A refusal comes back long, in one unbroken word, on a phone of 375 px: nothing runs out of the page.
5. A window taller than the phone with the keyboard open: its buttons can be reached.

## Files

| File in `src/components/ui` | Holds |
|---|---|
| `field.tsx` (new) | `Field`, `FieldSet`, `useField` |
| `input.tsx`, `select.tsx`, `textarea.tsx` | the controls, which take their id and description from a `Field` |
| `choice.tsx` (new) | `Checkbox`, `RadioGroup`, `Radio` |
| `input-group.tsx` (new) | `InputGroup`, `InputAddon` |
| `alert.tsx` (new) | `Alert`, `Problem` |
| `dialog.tsx` (new) | `Dialog`; `confirm-dialog.tsx`, `shown-once.tsx` use it |
| `code-input.tsx` (new) | `CodeInput` |
| `made-of-ours.test.ts` (new) | nothing hand-made is left |

---

### Task 1: The elements of a form

**Files:** create `field.tsx`, `choice.tsx`, `input-group.tsx` with a `.test.tsx` each; change `input.tsx`, `select.tsx`, `textarea.tsx`.

**Interfaces, produced:**
- `Field({ label: ReactNode, optional?: boolean, help?: ReactNode, problem?: ReactNode, hideLabel?: boolean, id?: string, className?: string, children })`
- `useField(own: { id?: string; "aria-describedby"?: string; "aria-invalid"?: … }): { id?, "aria-describedby"?, "aria-invalid"? }`; what a control has itself goes first, descriptions are joined. Outside a `Field` it gives back `own`.
- `FieldSet({ legend: string, help?: ReactNode, className?, children })`
- `Checkbox(props: ComponentProps<"input"> & { label: ReactNode; about?: ReactNode })`
- `RadioGroup<T extends string>({ legend: string, value: T, onChange: (value: T) => void, name?: string, children })`, `Radio({ value: string, label: ReactNode, about?: ReactNode })`
- `InputGroup({ className?, children })`, `InputAddon({ at?: "start" | "end", children })`

- [ ] **Step 1: Take pictures of today**, to compare at the end: a throwaway Playwright file (never committed) on the sample, 1280 px light and dark and 375 px light, of sign-in, new project, an app's variables and settings, new mailbox, new record, members, notifications, two-step sign-in, backup storage, Platform admin's Email and new account. Save in the scratchpad.

- [ ] **Step 2: Write the failing tests**

```tsx
// field.test.tsx
it("joins a control with its label, help and problem", () => {
  render(<Field label="Email" help="Only for notices." problem="Not an address."><Input /></Field>)
  const input = screen.getByLabelText("Email")
  expect(input).toHaveAccessibleDescription("Only for notices. Not an address.")
  expect(input).toBeInvalid()
  expect(screen.getByRole("alert")).toHaveTextContent("Not an address.")
})
it("says that it is optional, and not in the name", () => {
  render(<Field label="Name" optional><Input /></Field>)
  expect(screen.getByLabelText("Name")).toHaveAccessibleName("Name")
  expect(screen.getByText("(optional)")).toBeInTheDocument()
})
it.each([["select", <Select key="s"><option>a</option></Select>], ["textarea", <Textarea key="t" />]])(
  "works for a %s", (_, control) => { render(<Field label="What">{control}</Field>); expect(screen.getByLabelText("What")).toBeInTheDocument() })
it("keeps the id that a control had", () => {
  render(<Field label="Email" id="email"><Input name="email" /></Field>)
  expect(screen.getByLabelText("Email")).toHaveAttribute("id", "email")
})
// choice.test.tsx
it("is sent with a form, as the browser's own", () => {
  const { container } = render(<form><Checkbox name="read" value="1" label="Read only" defaultChecked /></form>)
  expect(new FormData(container.querySelector("form")!).get("read")).toBe("1")
})
it("says what a choice means, and takes it", async () => {
  const onChange = vi.fn()
  render(<RadioGroup legend="It may" value="look" onChange={onChange}><Radio value="look" label="Look" /><Radio value="change" label="Change" about="Asks you first." /></RadioGroup>)
  expect(screen.getByRole("group", { name: "It may" })).toBeInTheDocument()
  expect(screen.getByRole("radio", { name: "Change" })).toHaveAccessibleDescription("Asks you first.")
  await userEvent.click(screen.getByRole("radio", { name: "Change" }))
  expect(onChange).toHaveBeenCalledWith("change")
})
// input-group.test.tsx
it("says what stands beside the field", () => {
  render(<Field label="Address"><InputGroup><Input /><InputAddon at="end">@shop.example</InputAddon></InputGroup></Field>)
  expect(screen.getByLabelText("Address")).toHaveAccessibleDescription("@shop.example")
})
```

If "(optional)" is part of a name in today's tests, those tests change to the name alone.

- [ ] **Step 3: Run them:** `pnpm -s vitest run src/components/ui` → the new files fail: modules not found.

- [ ] **Step 4: Build.** `Checkbox` and `Radio` are the browser's own inputs with `appearance-none` and shadcn's look (16 px, `border-input`, `bg-primary` when chosen, the tick and dot drawn with a mask in `globals.css`), not Radix's: they are sent before the script has loaded, and need no package. In forced colours they stay `appearance-auto`. `Select` is shadcn's Native Select: no own arrow of the browser, `ChevronDown` from lucide, the wrapper takes `className`; its effect for a choice made early stays. All controls: `h-9`, `border-input`, the same focus ring, `aria-invalid:border-status-err`. `InputGroup` has the one border and ring; the input in it has none.

- [ ] **Step 5: Run** the same command, `pnpm -s typecheck`, `pnpm -s eslint .` → all pass.
- [ ] **Step 6: Commit** `feat(console): fields, choices and groups after shadcn/ui`

### Task 2: Notices and windows

**Files:** create `alert.tsx`, `dialog.tsx` with tests; change `confirm-dialog.tsx`, `shown-once.tsx`, `plugins/core/{push-deploys,log-line-dialog}.tsx`, `plugins/mail/{mailbox-backups,app-passwords,shown-once}.tsx`, `plugins/templates/app-dialog.tsx`, and the coloured notices: `plugins/domains/{domains-page,dns-tab,routing-notice}.tsx`, `plugins/core/{deployment-detail,apply-changes,repository-key}.tsx`.

**Interfaces, produced:**
- `Alert({ tone: "info" | "warn" | "error", title?: ReactNode, action?: ReactNode, live?: "status" | "alert", className?, children? })`; an icon by tone (`Info`, `TriangleAlert`, `CircleAlert`), hidden from screen readers.
- `Problem({ className?, id?, children })`: `role="alert"`, `wrap-anywhere text-status-err`; nothing at all when children are empty.
- `Dialog({ open, title, text?, onClose, size?: "small" | "wide", role?: "dialog" | "alertdialog", footer?: ReactNode, children? })`: the overlay, the motion, `useGoBack`, `max-h-[calc(100dvh-32px)]`, the middle scrolls and the footer stays.

- [ ] **Step 1: Write the failing tests:** `an empty problem is no alert at all`; `a notice with an action has both, and its icon is silent`; `the keyboard goes back to what opened the window` (as in today's `confirm-dialog.test.tsx`); `Escape closes it`; `a window without a text has no empty description`. In `e2e/quality.spec.ts`, on a phone of 375 by 420 px (the keyboard open):
  `the buttons of a tall window can be reached`, with a new API key's window, and `a refusal in one long word stays in the page`, where
  the sample refuses a repository address of 300 letters.
- [ ] **Step 2: Run** `pnpm -s vitest run src/components/ui` → fail, modules not found.
- [ ] **Step 3: Build both, then move the fourteen files over.** `app-dialog.tsx` keeps its own size, header and way of loading; only the wrapper changes.
- [ ] **Step 4: Run** `pnpm -s vitest run src/components/ui src/plugins/{core,mail,domains,templates}` → pass, tests unchanged.
- [ ] **Step 5: Commit** `feat(console): one window and one notice`

### Task 3: Forms of the shell, the project and core

**Files:** `components/auth/*-form.tsx` (5), `components/project/{settings-form,remove-service,place-picker}.tsx`, `components/connect/{ai-app-may-choice,connect-app}.tsx`, and in `plugins/core` the files with a `<label>` (16) and in `plugins/core/platform` (4). `grep -rl "<label" src --include='*.tsx'` names them.

- [ ] **Step 1: Write the failing test** `src/components/ui/made-of-ours.test.ts`: it reads every `.tsx` outside `components/ui` and tests, and fails with the file and line for `<label`, `<input`, `<select`, `<textarea`, `react-dialog`, or `role="alert"` with `text-status-err`. Exceptions stand in the test with their reason: `photo-picker.tsx` and `zone-file.tsx` (a file is picked by the browser's own). Until Task 4 it has a list `LATER` of the plugins not yet moved.
- [ ] **Step 2: Run** `pnpm -s vitest run made-of-ours` → fails with the files of this task.
- [ ] **Step 3: Move them.** `<div className="grid gap-1.5"><label …>…` becomes `Field`; a line of help under it `help`; the form's own refusal `Problem`; a label around a checkbox `Checkbox`; `fieldset` with radios `RadioGroup`. A search or filter without a visible label gets `Field hideLabel`. Distances between fields: `gap-4` in every form.
- [ ] **Step 4: Run** `pnpm -s vitest run src/components src/plugins/core src/app` → pass.
- [ ] **Step 5: Commit** `refactor(console): the forms of core are made of fields`

### Task 4: Forms of the other plugins

**Files:** those with a `<label>` in `plugins/{databases,domains,mail,usage,addons,mcp,storage,panel-mail,templates,ai,backups,uptime,cron}`, and the refusals in `plugins/errors`.

- [ ] **Step 1: Empty `LATER`** in `made-of-ours.test.ts`; run it → fails with these files.
- [ ] **Step 2: Move them,** as in Task 3. `@domain` of a mailbox and an alias, and "GB" of a size, become an `InputAddon` at the end; the label stays "Size in GB".
- [ ] **Step 3: Run** `pnpm -s vitest run src/plugins` and `made-of-ours` → pass.
- [ ] **Step 4: Commit** `refactor(console): the forms of all plugins are made of fields`

### Task 5: The code of two-step sign-in

**Files:** create `code-input.tsx`, `code-input.test.tsx`; change `components/auth/sign-in-form.tsx`, `plugins/core/two-factor-manager.tsx` and their tests; `package.json`, `pnpm-lock.yaml` (`input-otp`).

**Interfaces, produced:** `CodeInput({ name?: string, value: string, onChange: (code: string) => void, onFull?: () => void, autoFocus? })`: six places in two groups of three, `inputMode="numeric"`, `autoComplete="one-time-code"`, one real input that takes its label from a `Field`.

- [ ] **Step 1: Write the failing tests**
  - `takes the digits of "123 456" when pasted` → value `123456`.
  - sign-in: `sends the code by itself when it is full, and once` → one `POST /api/session` with `{ email, password, code: "123456" }`.
  - sign-in: `a backup code can be typed instead`: button "Use a backup code" shows an ordinary field "Backup code" named `code`; "Use the app's code" goes back.
  - sign-in: `a wrong code empties the places and keeps the keyboard there`.
  - two-step setup: `Turn on` is off until all six are there.
- [ ] **Step 2: Run** `pnpm -s vitest run code-input sign-in two-factor` → fail.
- [ ] **Step 3: Build.** Loaded with `next/dynamic` where it is shown, so the sign-in page stays as light as it is; until then an ordinary `Input` with the same name stands there.
- [ ] **Step 4: Run** the same → pass. Then `TETRA_SAMPLE_DATA=1 pnpm -s exec playwright test e2e/flows.spec`.
- [ ] **Step 5: Commit** `feat(console): the code of two-step sign-in has six places`

### Task 6: Looking, checking, review

- [ ] **Step 1: The same pictures as in Task 1**, side by side. Put right what is worse. Show the owner the pairs before the PR.
- [ ] **Step 2: `apps/console/README.md`**: how a form is made (an example of six lines), and that `made-of-ours.test.ts` watches it.
- [ ] **Step 3: Add to `e2e/quality.spec.ts`** the screens with forms that aren't there: new mailbox, new record, notifications, two-step setup (light, dark, phone).
- [ ] **Step 4: Measure** the script of the sign-in page and of Projects before and after (`pnpm build` output): at most 5 kB more, compressed.
- [ ] **Step 5: Run** `pnpm console:check`, all of `e2e/` and `pnpm --dir apps/console test:real` → pass.
- [ ] **Step 6: Independent review** of the whole branch with Review Focus; one pass of fixes, each with a test.
- [ ] **Step 7: Ask the owner** for the PR, with the pictures.
