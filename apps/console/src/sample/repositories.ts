import type { KeyHalf, RepositoryCheck, RepositoryKey } from "@/contract/repositories"

import { ok, refuse, type Answer } from "./answer"

/** A repository with "private" in its name is read only with a key, and one with "moved" has a host that changed. */
export type SampleDeployKey = {
  inUse: KeyHalf | null
  waiting: KeyHalf | null
  /** A person needs a moment to paste a key: the first check with a new one fails. */
  checks: number
  host: string
  offered: string
}

const KNOWN: Record<string, (path: string) => string> = {
  "github.com": (path) => `https://github.com/${path}/settings/keys/new`,
  "gitlab.com": (path) => `https://gitlab.com/${path}/-/settings/repository#js-deploy-keys-settings`,
  "bitbucket.org": (path) => `https://bitbucket.org/${path}/admin/access-keys/`,
}
const WAS = "SHA256:Zk3uPq1nV8sXw0aYc5bD7eF9gH2iJ4kL6mN8oP0qR2s"
const NOW = "SHA256:Qw9eRt7yUi5oPa3sDf1gHj8kLz6xCv4bNm2QwErTy0u"
const MESSAGES: Record<RepositoryCheck["reason"], string> = {
  "": "The panel can read it.",
  no_access: "This repository doesn't know the panel's key.",
  host_changed: "The Git host isn't the one it was. Check its fingerprint before you go on.",
  not_public: "This Git host isn't reachable from the internet, so the panel doesn't connect to it.",
  moved: "The Git host sends this address on to a page that isn't a repository. Check the address.",
  no_answer: "The Git host didn't answer. Try again in a moment.",
  key_lost: "The key can't be read any more. Make a new one.",
  old_key: "The panel can read it with the old key. The Git host doesn't know the new one yet.",
  public: "The panel can read it, as anybody can. The Git host doesn't know the new key yet.",
}
const NO_KEY = "The panel can't read this repository. Check the address. A private one needs a deploy key."

type Parsed = { key: string; address: string; addUrl: string }

function parse(typed: string): Parsed | null {
  const scp = /^([\w.-]+)@([\w.-]+):([\w./~-]+)$/.exec(typed)
  const ssh = /^ssh:\/\/(?:([\w.-]+)@)?([\w.-]+(?::\d+)?)\/([\w./~-]+)$/.exec(typed)
  const web = /^(?:https?:\/\/)?(?:www\.)?([\w.-]+)\/([\w./~-]+)$/.exec(typed)
  const over = scp ?? ssh
  const host = (over?.[2] ?? web?.[1] ?? "").toLowerCase()
  if (!over && !(host in KNOWN)) return null
  const path = (over?.[3] ?? web?.[2] ?? "").replace(/^\/+|\/+$/g, "")
  if (host in KNOWN) {
    const lower = path.toLowerCase().replace(/\.git$/, "")
    return { key: `${host}/${lower}`, address: `git@${host}:${lower}.git`, addUrl: KNOWN[host](lower) }
  }
  // Another user, or a path from the top of the server and not from that user's home, may be another repository.
  const user = over?.[1] ?? "git"
  const address = scp && !scp[3].startsWith("/") ? `${user}@${host}:${path}` : `ssh://${user}@${host}/${path}`
  return { key: address.replace(/\.git$/, ""), address, addUrl: "" }
}

/** Whether two addresses mean the same one, however they are written. */
export function sameRepository(one: string, other: string): boolean {
  const [a, b] = [parse(one), parse(other)]
  return one === other || (a !== null && a.key === b?.key)
}

function half(key: string, n: number, now: Date): KeyHalf {
  const letters = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
  const text = (seed: number, length: number) =>
    Array.from({ length }, (_, i) => letters[(seed * 31 + i * 17 + key.charCodeAt(i % key.length)) % 64]).join("")
  return {
    public_key: `ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI${text(n, 43)} tetra ${key}`,
    fingerprint: `SHA256:${text(n + 7, 43)}`,
    made_at: now.toISOString(),
    checked_at: null,
  }
}

const view = (parsed: Parsed | null, stored?: SampleDeployKey): RepositoryKey => ({
  repository: parsed?.key ?? "",
  address: parsed?.address ?? "",
  add_url: parsed?.addUrl ?? "",
  in_use: stored?.inUse ?? null,
  waiting: stored?.waiting ?? null,
  host_fingerprint: stored?.host ?? "",
  offered_host_fingerprint: stored?.offered ?? "",
})

function check(typed: string, parsed: Parsed | null, stored: SampleDeployKey | undefined, now: Date): RepositoryCheck["reason"] {
  // Over SSH a host asks everybody for a key. For the big ones the panel takes the web address then.
  const open = parsed?.addUrl || !/^ssh:|^[^/]+@/.test(typed)
  const anybody = open && !/private|moved/.test(typed.toLowerCase())
  if (!parsed || !stored) return anybody ? "" : "no_access"
  if (parsed.key.includes("moved") && stored.host !== NOW) {
    stored.offered = NOW
    return "host_changed"
  }
  if (stored.waiting && ++stored.checks >= 2) {
    stored.inUse = { ...stored.waiting, checked_at: now.toISOString() }
    stored.waiting = null
    return ""
  }
  if (!stored.inUse) return anybody ? "public" : "no_access"
  stored.inUse.checked_at = now.toISOString()
  return stored.waiting ? "old_key" : ""
}

/** `/repositories/*`, or null for another address. */
export function repositories(
  keys: Map<string, SampleDeployKey>, method: string, parts: string[], asked: string | null,
  data: Record<string, string>, now: Date, next: () => number,
): Answer | null {
  if (parts[0] !== "repositories" || parts.length !== 2) return null
  const typed = (method === "POST" ? data.repository ?? "" : asked ?? "").trim()
  if (!/^[^\s/]+\.[^\s/]+[/:]\S+$|^\w+:\/\/\S+$/.test(typed)) {
    return refuse(422, "Enter the address of the repository, such as github.com/acme/shop.")
  }
  const parsed = parse(typed)
  const stored = parsed ? keys.get(parsed.key) : undefined
  const route = `${method} ${parts[1]}`
  if (route === "GET key") return ok(view(parsed, stored))
  if (route === "DELETE key") {
    if (parsed) keys.delete(parsed.key)
    return { status: 204, body: null }
  }
  if (route === "POST key") {
    if (!parsed) {
      return refuse(422, "For this Git host, enter the SSH address of the repository, such as git@git.example.com:acme/shop.git.")
    }
    const made: SampleDeployKey = { inUse: null, host: parsed.key.includes("moved") ? WAS : "", offered: "", ...stored, waiting: half(parsed.key, next(), now), checks: 0 }
    keys.set(parsed.key, made)
    return ok(view(parsed, made), 201)
  }
  if (route === "POST check") {
    const reason = check(typed, parsed, stored, now)
    const message = reason === "no_access" && !stored ? NO_KEY : MESSAGES[reason]
    return ok({ readable: ["", "old_key", "public"].includes(reason), reason, message, key: view(parsed, stored) } satisfies RepositoryCheck)
  }
  if (route === "POST host") {
    if (!stored?.offered || data.fingerprint !== stored.offered) {
      return refuse(409, "That isn't the fingerprint the Git host shows now. Check access again.")
    }
    Object.assign(stored, { host: stored.offered, offered: "" })
    return ok(view(parsed, stored))
  }
  return null
}
