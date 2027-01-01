import { readdirSync, readFileSync } from "node:fs"
import { join, relative } from "node:path"
import { expect, it } from "vitest"

const SRC = join(process.cwd(), "src")

/** What a form, a window or a notice isn't made of outside `components/ui`, and what it is made of instead. */
const INSTEAD: [RegExp, string][] = [
  [/<label\b/, "Field"],
  [/<input\b/, "Input, Checkbox or Radio"],
  [/<select\b/, "Select"],
  [/<textarea\b/, "Textarea"],
  [/<fieldset\b/, "FieldSet or RadioGroup"],
  [/@radix-ui\/react-dialog/, "Dialog"],
  [/role="alert"[^>]*text-status-err|text-status-err[^>]*role="alert"/, "Problem"],
  [/rounded[^"]*bg-status-(warn|err)-soft|bg-status-(warn|err)-soft[^"]*rounded/, "Alert"],
]

/** The browser's own way to pick a file, which a button of ours opens. */
const ALLOWED = ["plugins/core/photo-picker.tsx: Input, Checkbox or Radio"]

function screens(): string[] {
  return readdirSync(SRC, { recursive: true, encoding: "utf8" })
    .filter((file) => file.endsWith(".tsx") && !file.includes(".test.") && !file.startsWith(join("components", "ui")))
}

it("makes every form, window and notice of the elements in components/ui", () => {
  const files = screens()
  expect(files.length).toBeGreaterThan(200)
  const found = files.flatMap((file) => {
    const text = readFileSync(join(SRC, file), "utf8")
    return INSTEAD.filter(([pattern]) => pattern.test(text)).map(([, use]) => `${relative(".", file)}: ${use}`)
  })
  expect(found.filter((line) => !ALLOWED.includes(line))).toEqual([])
})
