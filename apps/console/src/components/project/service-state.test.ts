import { describe, expect, it } from "vitest"

import type { Service } from "@/contract/projects"
import { app, buildFailed, database, now } from "@/test/services"

import { toneOf, wordsOf } from "./service-state"

const neverLive = { state: "stopped" as const, everRan: false, liveSince: null }

describe("how a service is", () => {
  it.each<[string, Service, string, string[]]>([
    ["restored", app({ busy: "restoring" }), "live", ["Being restored"]],
    ["deployed", app({ busy: "deploying", deploying: true }), "live", ["Deploying now"]],
    ["made", database({ busy: "starting", state: "unknown" }), "live", ["Starting"]],
    ["crashing", database({ state: "stopped", crashing: true, problems: [now("Keeps crashing")] }), "error", ["Keeps crashing"]],
    ["paused", app({ state: "stopped", problems: [now("Stands still since its backup")] }), "error", ["Stands still since its backup"]],
    ["failed, the old one runs", app({ problems: [buildFailed()] }), "error", ["Build failed 29 Dec, 14:05", "The version from 20 Dec still runs"]],
    ["failed on the day of the old one", app({ problems: [buildFailed({ still: "2026-12-29T09:30:00Z" })] }), "error",
      ["Build failed 29 Dec, 14:05", "The version from 29 Dec, 09:30 still runs"]],
    ["failed after it took over", app({ problems: [buildFailed({ what: "Didn't answer after it went live", still: null })] }), "error",
      ["Didn't answer after it went live 29 Dec, 14:05"]],
    ["failed, never live", app({ ...neverLive, problems: [buildFailed({ still: null })] }), "error", ["Build failed 29 Dec, 14:05", "Nothing is live yet"]],
    // A preview counts as one that ran, also when its first build failed.
    ["a preview that failed, never live", app({ state: "stopped", liveSince: null, problems: [buildFailed({ still: null })] }), "error",
      ["Build failed 29 Dec, 14:05", "Nothing is live yet"]],
    ["a preview whose first build was cancelled", app({ state: "stopped", liveSince: null }), "off", ["Nothing is live yet"]],
    ["stopped, and nobody knows since when it was live", app({ origin: "template", state: "stopped", liveSince: null }), "off", ["Stopped"]],
    ["a part", app({ problems: [now("mailer stopped with an error")] }), "error", ["mailer stopped with an error"]],
    ["live from Git", app(), "ok", ["Live since 24 Dec"]],
    ["from a template", app({ origin: "template" }), "ok", ["Running"]],
    ["a database", database(), "ok", ["Running"]],
    ["never live", app(neverLive), "off", ["Nothing is live yet"]],
    ["stopped", app({ state: "stopped" }), "off", ["Stopped"]],
    ["Docker is silent", database({ state: "unknown" }), "off", ["Can't be checked now"]],
    ["stopped, and the newest failed", app({ state: "stopped", problems: [buildFailed({ still: null })] }), "error", ["Stopped", "Build failed 29 Dec, 14:05"]],
    ["crashing, and the newest failed", app({ state: "stopped", crashing: true, problems: [now("Keeps crashing"), buildFailed({ still: null })] }), "error",
      ["Keeps crashing", "Build failed 29 Dec, 14:05"]],
    ["silent, and the newest failed", app({ state: "unknown", problems: [buildFailed({ still: null })] }), "error",
      ["Can't be checked now", "Build failed 29 Dec, 14:05"]],
  ])("%s", (_, service, tone, words) => {
    expect([toneOf(service), wordsOf(service).map((w) => w.text)]).toEqual([tone, words])
  })
})
