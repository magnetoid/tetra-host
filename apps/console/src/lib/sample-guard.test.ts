import { expect, it } from "vitest"

import { assertSampleDataAllowed } from "./sample-guard"

const on = { TETRA_SAMPLE_DATA: "1" }

it.each(["phase-production-build", "phase-production-server"])("refuses sample data in %s", (phase) => {
  expect(() => assertSampleDataAllowed(phase, on)).toThrow(/TETRA_SAMPLE_DATA/)
})

it("allows it in development", () => {
  expect(() => assertSampleDataAllowed("phase-development-server", on)).not.toThrow()
})

it("does nothing when it is off", () => {
  expect(() => assertSampleDataAllowed("phase-production-build", {})).not.toThrow()
})
