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
  // The fields of RepositoryKeyOut in app/modules/deploys/repositories_api.py.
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
  const reason = (repository: string) => (call("POST", "/repositories/check", { repository }).body as RepositoryCheck).reason
  // The second check with it passes, and a newer key fails its first one while the old one still works.
  expect(reason("github.com/acme/private")).toBe("")
  call("POST", "/repositories/key", { repository: "github.com/acme/private" })
  expect(reason("github.com/acme/private")).toBe("old_key")
  expect(call("DELETE", "/repositories/key?repository=github.com/acme/private").status).toBe(204)
  // Without a key: the big hosts give a public repository to anybody, whichever address was typed.
  expect(call("POST", "/repositories/check", { repository: "github.com/acme/private" }).body).toMatchObject({
    reason: "no_access", message: "The panel can't read this repository. Check the address. A private one needs a deploy key.",
  })
  expect(reason("git@github.com:acme/shop.git")).toBe("")
  call("POST", "/repositories/key", { repository: "github.com/acme/shop" })
  expect(reason("github.com/acme/shop")).toBe("public")
  expect(reason("github.com/acme/shop")).toBe("")
  expect(reason("git@git.example.com:acme/shop.git")).toBe("no_access")
  expect(reason("https://git.example.com/acme/shop")).toBe("")
  expect(reason("https://git.example.com/acme/private-shop")).toBe("no_access")
  expect(call("POST", "/repositories/key", { repository: "ssh://git@git.example.com:2222/acme/shop" }).body).toMatchObject({
    repository: "ssh://git@git.example.com:2222/acme/shop",
  })
  // Another user of the same host has other repositories.
  expect(call("GET", "/repositories/key?repository=ssh://bob@git.example.com:2222/acme/shop").body).toMatchObject({
    repository: "ssh://bob@git.example.com:2222/acme/shop", waiting: null,
  })
  expect(call("GET", "/repositories/key?repository=github.com/acme/private").body).toMatchObject({ waiting: null })
})
