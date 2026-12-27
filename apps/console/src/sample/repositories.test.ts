import { expect, it } from "vitest"

import type { RepositoryCheck, RepositoryKey } from "@/contract/repositories"

import { handle } from "./backend"
import { createStore } from "./store"

const now = new Date("2026-12-27T12:00:00Z")

it("answers for keys as the backend does", () => {
  const store = createStore(now)
  const call = (method: string, path: string, body?: unknown) => handle(store, method, path, body, now)
  const made = call("POST", "/repositories/key", { repository: "https://github.com/Acme/Private.git" })
  expect(made.status).toBe(201)
  // The fields of RepositoryKeyOut in app/modules/deploys/repositories.py.
  expect(Object.keys(made.body as RepositoryKey).sort()).toEqual([
    "add_url", "address", "host_fingerprint", "in_use", "offered_host_fingerprint", "repository", "waiting",
  ])
  expect(made.body).toMatchObject({ repository: "github.com/acme/private", address: "git@github.com:acme/private.git", in_use: null })
  expect(call("GET", "/repositories/key?repository=git%40github.com%3Aacme%2Fprivate.git").body).toEqual(made.body)
  const check = call("POST", "/repositories/check", { repository: "github.com/acme/private" }).body as RepositoryCheck
  expect(check).toMatchObject({ readable: false, reason: "no_access", message: "This repository doesn't know the panel's key." })
  expect(call("POST", "/repositories/key", { repository: "https://git.example.com/a/b" })).toMatchObject({ status: 422 })
  expect(call("POST", "/repositories/key", { repository: "nothing" })).toMatchObject({ status: 422 })
  expect(call("POST", "/repositories/host", { repository: "github.com/acme/private", fingerprint: "SHA256:x" })).toMatchObject({ status: 409 })
  expect(call("DELETE", "/repositories/key?repository=github.com/acme/private").status).toBe(204)
  expect(call("GET", "/repositories/key?repository=github.com/acme/private").body).toMatchObject({ waiting: null })
})
