import { readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { expect, it } from "vitest"

const SRC = join(process.cwd(), "src")

/** The usual marks of a form, a window or a notice made by hand outside `components/ui`, and what to use instead. */
const INSTEAD: [RegExp, string][] = [
  [/<label\b/, "Field"],
  [/<input\b/, "Input, Checkbox or Radio"],
  [/<select\b/, "Select"],
  [/<textarea\b/, "Textarea"],
  [/<fieldset\b/, "FieldSet or RadioGroup"],
  [/@radix-ui\/react-dialog/, "Dialog"],
  [/role="alert"[^>]*text-status-err|text-status-err[^>]*role="alert"/, "Problem"],
  [/rounded[^"]*bg-status-(warn|err|live)-soft|bg-status-(warn|err|live)-soft[^"]*rounded/, "Alert"],
]

/** The browser's own way to pick a file, which a button of ours opens. */
const ALLOWED = ["plugins/core/photo-picker.tsx: Input, Checkbox or Radio"]

function screens(): string[] {
  return readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((file) => file.endsWith(".tsx") && !file.includes(".test.") && !file.startsWith(join("components", "ui")))
}

it("has none of the usual marks of a hand-made form, window or notice", () => {
  const files = screens()
  expect(files.length).toBeGreaterThan(200)
  const found = files.flatMap((file) => {
    const text = readFileSync(join(SRC, file), "utf8")
    return INSTEAD.flatMap(([pattern, use]) => {
      const at = pattern.exec(text)?.index
      return at === undefined ? [] : [{ what: `${file}: ${use}`, line: text.slice(0, at).split("\n").length }]
    })
  })
  expect(found.filter(({ what }) => !ALLOWED.includes(what))).toEqual([])
})
