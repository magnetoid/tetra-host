import { describe, expect, it } from "vitest"

import type { LogLine, Step } from "@/contract/projects"

import { appRows, asFile, buildRows, filterRows, firstError, laidOut, piecesOf } from "./log-lines"

const line = (text: string, more: Partial<LogLine> = {}): LogLine =>
  ({ time: "2026-12-23T10:00:01.120000Z", container: "", level: "info", text, follows: false, ...more })

describe("an app's lines", () => {
  it("keep their key when older lines come or go", () => {
    const lines = [line("a"), line("b", { time: "2026-12-23T10:00:02Z" }), line("c", { time: "2026-12-23T10:00:02Z" })]
    const keys = appRows(lines).map((r) => r.key)
    expect(new Set(keys).size).toBe(3)
    expect(appRows(lines.slice(1)).map((r) => r.key)).toEqual(keys.slice(1))
  })

  it("are grouped by day, and Docker's own stay where they are", () => {
    const rows = appRows([line("a", { time: "2026-12-22T23:59:59Z" }), line("lost", { time: null }), line("b")])
    expect(rows.map((r) => r.group)).toEqual(["22 December, times in UTC", "22 December, times in UTC", "23 December, times in UTC"])
    expect(rows.map((r) => r.mark)).toEqual(["23:59:59", "", "10:00:01"])
  })

  it("can be filtered", () => {
    const rows = appRows([
      line("GET /a.b"), line("slow", { level: "warning", container: "worker-1" }), line("Down", { level: "error" }),
    ])
    const find = (more: object) => filterRows(rows, { wanted: "", level: "all", ...more }).map((r) => r.text)
    expect(find({ level: "error" })).toEqual(["Down"])
    expect(find({ level: "warning" })).toEqual(["slow", "Down"])
    expect(find({ container: "worker-1" })).toEqual(["slow"])
    expect(find({ wanted: "A.B" })).toEqual(["GET /a.b"])
    expect(find({ wanted: "a.*b" })).toEqual([])
    expect(asFile(rows)).toContain("2026-12-23T10:00:01.120000Z worker-1 slow\n")
  })
})

describe("a build log", () => {
  const step = (name: Step["name"], state: Step["state"], at?: number | null): Step => ({ name, state, seconds: 3, line: at })
  const log = "→ rolling\nget\nbuild\nnpm warn deprecated x\nnpm ERR! Error: no module\n✗ stopped"

  it("is split at the line where each step began", () => {
    const steps = [step("code", "done", 1), step("build", "failed", 2), step("health", "waiting", null)]
    const rows = buildRows({ log, steps })
    expect(rows.map((r) => r.group)).toEqual(["Get code, 3 seconds", "Get code, 3 seconds", "Build", "Build", "Build", "Build"])
    expect(rows.map((r) => r.level)).toEqual(["info", "info", "info", "warning", "error", "error"])
    expect(firstError({ status: "error", steps }, rows)).toBe("4")
    expect(firstError({ status: "ready", steps }, rows)).toBeUndefined()
  })

  it("isn't split when that was never kept", () => {
    const steps = [step("code", "done"), step("build", "failed")]
    const rows = buildRows({ log, steps })
    expect(rows.every((r) => r.group === undefined)).toBe(true)
    expect(firstError({ status: "error", steps }, rows)).toBe("4")
    expect(buildRows({ log: "", steps })).toEqual([])
  })
})

it("marks every match", () => {
  expect(piecesOf("GET /get", "get")).toEqual(["", "GET", " /", "get", ""])
  expect(piecesOf("a", "")).toEqual(["a"])
  expect(piecesOf("a(b", "(")).toEqual(["a", "(", "b"])
})

it("lays JSON out", () => {
  expect(laidOut('{"a":1}')).toBe('{\n  "a": 1\n}')
  expect(laidOut('saved {"a":1}')).toBe('saved\n{\n  "a": 1\n}')
  for (const plain of ["GET /", "[error] gone", "{}", "{half", "7"]) expect(laidOut(plain)).toBeNull()
})
