import { afterEach, expect, it, vi } from "vitest"

import { api } from "./api-server"
import { ApiError, NotConnectedError } from "./errors"

afterEach(() => vi.unstubAllEnvs())

it("throws NotConnectedError when sample data is off", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "")
  await expect(api("/plugins")).rejects.toThrow(NotConnectedError)
})

it("turns an error answer into ApiError with the reason", async () => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  const error = await api("/console/projects/nope").catch((e: unknown) => e)
  expect(error).toBeInstanceOf(ApiError)
  expect(error).toMatchObject({ status: 404, message: "Project not found." })
})
