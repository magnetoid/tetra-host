import { beforeEach, describe, expect, it, vi } from "vitest"

import type { Address, DnsAnswer, DomainsOverview, ProjectAddresses } from "@/contract/domains"
import type { ProjectMapData } from "@/contract/map"
import type { MailBackups, MailboxBackups, MailboxChanged, MailboxRestoreStarted, MailDomainDetail, MailSetup } from "@/contract/mail"
import type { Capabilities, PluginState } from "@/contract/plugins"
import type { AuditPage, PlatformOverview, PlatformTeam } from "@/contract/platform"
import type { AppDetail, Deployment, ProjectDetail, ProjectSummary, Variables } from "@/contract/projects"
import type { MarketplaceApp, MarketplaceList } from "@/contract/templates"
import type { MeasuredUse, Plan, PlanInput, TeamCredit, UseCard } from "@/contract/usage"

import { handle } from "./backend"
import { addHardCase } from "./hard-case"
import { createStore, type Store } from "./store"

// Shop needs Stock.
vi.mock("./manifests", async (original) => {
  const real = await original<typeof import("./manifests")>()
  const { PAIR } = await import("./pair")
  return { ...real, MANIFESTS: [...real.MANIFESTS, ...PAIR] }
})

const start = new Date("2026-12-15T12:00:00Z")
const at = (seconds: number) => new Date(start.getTime() + seconds * 1000)

let store: Store
beforeEach(() => {
  store = createStore(start)
})

const call = (method: string, path: string, body?: unknown, now = start) => handle(store, method, path, body, now)
const project = (slug: string, now = start, query = "") =>
  call("GET", `/console/projects/${slug}${query}`, undefined, now).body as ProjectDetail
const list = (slug: string, app: string, now = start) =>
  call("GET", `/console/projects/${slug}/deployments?env=production&app=${app}`, undefined, now).body as Deployment[]
const read = (slug: string, id: string, now: Date) =>
  call("GET", `/console/projects/${slug}/deployments/${id}`, undefined, now).body as Deployment
const deploy = (slug: string, app: string, now = start) =>
  call("POST", `/console/projects/${slug}/deploy`, { env: "production", app }, now)
const liveId = (slug: string, app: string, now = start) =>
  list(slug, app, now).filter((d) => d.liveAt).sort((a, b) => b.liveAt!.localeCompare(a.liveAt!))[0].id

describe("a domain that opens another project's app", () => {
  it("isn't offered, and can't be moved", () => {
    const name = "harborcafe.example"
    for (const area of ["mail", "dns"]) {
      const at = `/console/projects/atlas-docs/${area}`
      expect(JSON.stringify((call("GET", at).body as { unlinked: unknown }).unlinked)).not.toContain(name)
      expect(call("POST", `${at}/${name}/move`).status).toBe(409)
      expect(JSON.stringify(call("GET", `/console/projects/harbor-cafe/${area}`).body)).toContain(name)
    }
  })
})

describe("the map", () => {
  const map = (slug: string, query = "") => call("GET", `/console/projects/${slug}/map${query}`).body as ProjectMapData
  const put = (places: unknown[], query = "") => call("PUT", `/console/projects/atlas-docs/map/places${query}`, { places })

  it("has an arrow from an app to the database it refers to", () => {
    expect(map("harbor-cafe").arrows).toEqual([{ source: "web", target: "db-harbor", variables: ["DATABASE_URL"] }])
    expect(map("harbor-cafe", "?env=new-menu").arrows).toEqual([])
  })

  it("says what failed and names data", () => {
    const [failed] = list("field-notes", "web")
    expect(map("field-notes")).toMatchObject({
      problems: [{ service: "web", what: "Build failed", deployment: failed.id }], data: [{ service: "web", names: ["uploads"] }],
    })
    expect(map("atlas-docs").problems).toEqual([])
  })

  it("says the same of a failure in the list, on the map and in Projects", () => {
    const [failed, before] = list("field-notes", "web")
    const problem = { what: "Build failed", at: failed.createdAt, deployment: failed.id, still: before.createdAt }
    expect(project("field-notes").services[0]).toMatchObject({ busy: null, problems: [problem] })
    const all = call("GET", "/console/projects").body as ProjectSummary[]
    expect(all.find((p) => p.slug === "field-notes")).toMatchObject({
      state: "live", busy: null, mainApp: "web", problems: [{ ...problem, service: "web", kind: "app", ref: "web", main: true }],
    })
    deploy("field-notes", "web")
    expect(project("field-notes", at(1)).services[0]).toMatchObject({ busy: "deploying", problems: [] })
    expect(project("field-notes", at(60)).services[0]).toMatchObject({ busy: null, problems: [] })
  })

  it("keeps places apart for each environment, and the ones that didn't move", () => {
    const [web, api] = [{ card: "service:web", x: 40, y: 60 }, { card: "service:api", x: 400, y: 0 }]
    expect(put([web, api]).status).toBe(204)
    expect(put([{ ...api, x: 420 }]).status).toBe(204)
    expect(map("atlas-docs").places).toEqual([{ ...api, x: 420 }, web])
    expect(map("atlas-docs", "?env=staging").places).toEqual([])
    expect(call("DELETE", "/console/projects/atlas-docs/map/places").status).toBe(204)
    expect(map("atlas-docs").places).toEqual([])
  })

  it.each([[{ card: "anything", x: 0, y: 0 }], [{ card: "mail.mail:a", x: 100_001, y: 0 }], [{ card: "mail.mail:a", x: 0.5, y: 0 }]])(
    "refuses %j", (place) => expect(put([place]).status).toBe(422),
  )

  it("shows nothing of a database whose plugin is off", () => {
    store.off.add("databases")
    expect(map("harbor-cafe")).toMatchObject({ arrows: [], data: [] })
  })

  it("has a project with more than a hundred services", () => {
    addHardCase(store, start)
    expect(project("hard-case").services).toHaveLength(102)
    expect(map("hard-case").problems).toHaveLength(1)
    expect(map("hard-case").arrows.length).toBeGreaterThan(5)
  })
})

describe("deployments", () => {
  it("runs a deployment to live and replaces the old version", () => {
    const started = deploy("harbor-cafe", "web", at(0)).body as Deployment
    expect(read("harbor-cafe", started.id, at(3)).steps.map((s) => s.state)).toEqual([
      "done", "running", "waiting", "waiting",
    ])
    expect(project("harbor-cafe", at(3)).live?.id).not.toBe(started.id)
    expect(read("harbor-cafe", started.id, at(11))).toMatchObject({ status: "ready", seconds: 10 })
    expect(project("harbor-cafe", at(11)).live?.id).toBe(started.id)
  })

  it("keeps the old version live when the health check fails", () => {
    const before = liveId("atlas-docs", "api")
    const started = deploy("atlas-docs", "api", at(0)).body as Deployment
    const after = read("atlas-docs", started.id, at(11))
    expect(after).toMatchObject({
      status: "error",
      liveAt: null,
      failure: { title: "The new version didn't answer its health check." },
    })
    expect(after.steps.map((s) => s.state)).toEqual(["done", "done", "failed", "waiting"])
    expect(liveId("atlas-docs", "api", at(11))).toBe(before)
  })

  it("starts only one deployment at a time for an app", () => {
    expect(deploy("harbor-cafe", "web", at(0)).status).toBe(201)
    expect(deploy("harbor-cafe", "web", at(1))).toMatchObject({
      status: 409,
      body: { detail: "A deployment is already running." },
    })
    expect(deploy("harbor-cafe", "web", at(11)).status).toBe(201)
  })

  it("refuses to deploy an imported app", () => {
    expect(deploy("old-journal", "web").status).toBe(409)
  })

  it("recovers field-notes when it is tried again", () => {
    expect(list("field-notes", "web")[0]).toMatchObject({ status: "error", liveAt: null })
    const started = deploy("field-notes", "web", at(0)).body as Deployment
    expect(read("field-notes", started.id, at(11)).status).toBe("ready")
  })

  it("rolls back to a kept version and refuses one that isn't kept", () => {
    const versions = list("harbor-cafe", "web").filter((d) => d.liveAt)
    const kept = versions.find((d) => d.canRollBack)!
    const gone = versions.at(-1)!
    expect(gone.canRollBack).toBe(false)
    expect(call("POST", `/console/projects/harbor-cafe/deployments/${gone.id}/rollback`).status).toBe(409)
    const back = call("POST", `/console/projects/harbor-cafe/deployments/${kept.id}/rollback`, undefined, at(0))
    expect(back).toMatchObject({ status: 201, body: { kind: "rollback", commit: kept.commit } })
    expect(project("harbor-cafe", at(11)).live?.commit).toBe(kept.commit)
  })

  it("cancels while building and not after the build", () => {
    const first = deploy("harbor-cafe", "web", at(0)).body as Deployment
    const path = (id: string) => `/console/projects/harbor-cafe/deployments/${id}/cancel`
    expect(call("POST", path(first.id), undefined, at(3))).toMatchObject({ status: 200, body: { status: "cancelled" } })
    const second = deploy("harbor-cafe", "web", at(20)).body as Deployment
    expect(call("POST", path(second.id), undefined, at(29)).status).toBe(409)
  })

  it("makes a preview live as a production deployment", () => {
    const preview = project("harbor-cafe", start, "?env=new-menu")
    expect(preview.environment.kind).toBe("preview")
    const made = call("POST", "/console/projects/harbor-cafe/make-live", { env: "new-menu" }, at(0))
    expect(made).toMatchObject({ status: 201, body: { kind: "made_live", commit: preview.live!.commit } })
    expect(project("harbor-cafe", at(11)).live?.commit).toBe(preview.live!.commit)
  })
})

describe("projects", () => {
  it("lists every project with its state", () => {
    const all = call("GET", "/console/projects").body as ProjectSummary[]
    expect(all.map((p) => [p.slug, p.state])).toEqual([
      ["harbor-cafe", "live"], ["atlas-docs", "live"], ["field-notes", "live"],
      ["old-journal", "live"], ["spring-campaign", "empty"],
    ])
  })

  it("says that nothing is live, and not that it is empty, when only a database is left", () => {
    call("DELETE", "/console/projects/old-journal/services/web?confirm=web&data=true")
    const all = call("GET", "/console/projects").body as ProjectSummary[]
    expect(all.find((p) => p.slug === "old-journal")).toMatchObject({ state: "stopped", mainApp: null })
  })

  it("has nothing live in a new project until its first version is", () => {
    const made = call("POST", "/console/projects", { name: "New Shop", repository: "github.com/acme/shop", branch: "main" })
    const { deploymentId } = made.body as { deploymentId: string }
    const app = (now: Date) => project("new-shop", now).services[0]
    expect(app(at(1))).toMatchObject({ state: "stopped", busy: "deploying", everRan: true })
    call("POST", `/console/projects/new-shop/deployments/${deploymentId}/cancel`, undefined, at(1))
    expect(app(at(2))).toMatchObject({ state: "stopped", busy: null, everRan: false, address: null, problems: [] })
    deploy("new-shop", "new-shop", at(3))
    expect(app(at(60))).toMatchObject({ state: "running", busy: null, everRan: true })
  })

  it("deletes a project whose only app never ran", () => {
    const made = call("POST", "/console/projects", { name: "New Shop", repository: "github.com/acme/shop", branch: "main" })
    const { deploymentId } = made.body as { deploymentId: string }
    expect(call("DELETE", "/console/projects/new-shop", undefined, at(1))).toMatchObject({ status: 409, body: { left: ["new-shop"] } })
    call("POST", `/console/projects/new-shop/deployments/${deploymentId}/cancel`, undefined, at(1))
    expect(call("DELETE", "/console/projects/new-shop", undefined, at(2)).status).toBe(204)
  })

  it("uses only invented addresses", () => {
    const all = call("GET", "/console/projects").body as ProjectSummary[]
    expect(all.filter((p) => p.address && !p.address.endsWith(".example"))).toEqual([])
  })

  it("won't delete a project that has services", () => {
    expect(call("DELETE", "/console/projects/harbor-cafe")).toMatchObject({
      status: 409, body: { left: ["web", "database"] },
    })
    expect(call("DELETE", "/console/projects/spring-campaign").status).toBe(204)
    expect(call("GET", "/console/projects/spring-campaign").status).toBe(404)
  })

  it("answers 404 with a reason", () => {
    expect(call("GET", "/console/projects/nope")).toEqual({ status: 404, body: { detail: "Project not found." } })
    expect(call("GET", "/console/projects/harbor-cafe?env=gone")).toEqual({
      status: 404, body: { detail: "This environment no longer exists." },
    })
  })

  it("saves a changed setting for one app only", () => {
    const path = "/console/projects/atlas-docs/settings/build"
    call("PATCH", `${path}?app=api`, { folder: "/api" })
    expect(call("GET", `${path}?app=api`).body).toMatchObject({ folder: "/api" })
    expect(call("GET", `${path}?app=web`).body).toMatchObject({ folder: "/" })
  })

  it("renames a project", () => {
    call("PATCH", "/console/projects/harbor-cafe/settings/general", { name: "Harbour" })
    expect(project("harbor-cafe").name).toBe("Harbour")
  })

  it.each([
    ["general", { name: " " }],
    ["health-check", { path: "health" }],
    ["health-check", { seconds: "0" }],
    ["health-check", { seconds: "601" }],
    ["health-check", { seconds: "1.5" }],
  ])("refuses a bad value in %s", (section, body) => {
    const answer = call("PATCH", `/console/projects/harbor-cafe/settings/${section}`, body)
    expect(answer.status).toBe(422)
    expect((answer.body as { detail: string }).detail).toMatch(/\.$/)
  })
})

describe("plugins", () => {
  const off = (key: string, body: object = {}) => call("PUT", `/plugins/${key}`, { enabled: false, ...body })
  const enabled = (key: string) => (call("GET", "/plugins").body as PluginState[]).find((p) => p.key === key)!.enabled

  it("needs the dependents named before switching a plugin off", () => {
    expect(off("stock").status).toBe(409)
    expect(enabled("stock")).toBe(true)
    expect(off("stock", { with: ["shop"] }).status).toBe(200)
    expect([enabled("stock"), enabled("shop")]).toEqual([false, false])
  })

  it("won't switch a plugin on while one it needs is off", () => {
    off("stock", { with: ["shop"] })
    expect(call("PUT", "/plugins/shop", { enabled: true }).status).toBe(409)
    call("PUT", "/plugins/stock", { enabled: true })
    expect(call("PUT", "/plugins/shop", { enabled: true }).status).toBe(200)
  })

  it("names what is on, as the real backend does", () => {
    const on = () => (call("GET", "/meta/capabilities").body as Capabilities).plugins
    expect(on()).toContain("shop")
    expect(on()).not.toContain("core")
    off("shop")
    expect(on()).not.toContain("shop")
    expect((call("GET", "/plugins").body as PluginState[]).every((p) => p.locked === false)).toBe(true)
  })

  it("hides a plugin from teams when the platform switched it off", () => {
    const everywhere = () => call("GET", "/admin/plugins").body as PluginState[]
    expect(call("PUT", "/admin/plugins/stock", { enabled: false }).status).toBe(409)
    expect(call("PUT", "/admin/plugins/stock", { enabled: false, with: ["shop"] }).status).toBe(200)
    expect(everywhere().filter((p) => ["stock", "shop"].includes(p.key)).map((p) => p.enabled)).toEqual([false, false])
    expect((call("GET", "/plugins").body as PluginState[]).map((p) => p.key)).not.toContain("stock")
    expect(call("PUT", "/plugins/stock", { enabled: true })).toMatchObject({ status: 404, body: { detail: "Plugin not found." } })
    call("PUT", "/admin/plugins/stock", { enabled: true })
    expect(enabled("stock")).toBe(true)
  })

  it("keeps the platform's plugins apart from what a team switched off", () => {
    off("analytics")
    const everywhere = call("GET", "/admin/plugins").body as PluginState[]
    expect(everywhere.find((p) => p.key === "analytics")!.enabled).toBe(true)
  })

  it("never switches core off", () => {
    for (const key of ["core", "domains", "mail"]) expect(off(key).status).toBe(409)
  })

  it("leaves databases out of services when the plugin is off", () => {
    expect(project("harbor-cafe").services.map((s) => s.name)).toEqual(["web", "database"])
    off("databases")
    expect(project("harbor-cafe").services.map((s) => s.name)).toEqual(["web"])
    // Hidden isn't gone: the project still can't be deleted.
    expect(call("DELETE", "/console/projects/harbor-cafe")).toMatchObject({ status: 409, body: { left: ["web", "database"] } })
  })

  it("answers 404 for a switched-off plugin's card", () => {
    expect(call("GET", "/console/projects/harbor-cafe/cards/visitors").status).toBe(200)
    off("analytics")
    expect(call("GET", "/console/projects/harbor-cafe/cards/visitors")).toMatchObject({
      status: 404, body: { detail: "plugin_disabled" },
    })
  })
})

describe("domains", () => {
  const own = (slug: string, query = "env=production") => call("GET", `/console/projects/${slug}/domains?${query}`).body as ProjectAddresses
  const claim = (hostname: string, slug = "harbor-cafe", app = "web", env = "production") =>
    call("POST", `/console/projects/${slug}/domains?env=${env}`, { app, hostname })
  const zone = "/dns/zones/z-harborcafe"
  const records = (id = "z-harborcafe") => call("GET", `/dns?zone=${id}`).body as DnsAnswer

  it("joins zones, mail and addresses under one domain", () => {
    const { domains } = call("GET", "/domains/overview").body as DomainsOverview
    expect(domains.map((d) => [d.name, d.zone?.id ?? null, d.mail[0]?.mailboxes ?? 0, d.hostnames[0]?.service?.project_slug ?? null])).toEqual([
      ["harborcafe.example", "z-harborcafe", 1, "harbor-cafe"],
      ["northlight.example", "z-northlight", 3, null],
      ["oldshop.example", null, 0, "field-notes"],
    ])
  })

  it("takes an address from claimed to live, then gives it up", () => {
    const { id, state } = claim("Shop.harborcafe.example").body as Address
    expect(state).toBe("waiting")
    expect(own("harbor-cafe").addresses.map((a) => a.hostname)).toEqual(["shop.harborcafe.example", "www.harborcafe.example"])
    const check = () => call("POST", `/domains/${id}/verify`)
    expect(check().status).toBe(409)
    expect(check().body).toMatchObject({ state: "connecting", status: "verified", certificate: "waiting" })
    expect(check().body).toMatchObject({ state: "live", certificate: "active", reason: "" })
    expect(call("DELETE", `/domains/${id}`).status).toBe(200)
    expect(own("harbor-cafe").addresses).toHaveLength(1)
    expect(check().status).toBe(404)
  })

  it.each([
    ["not a domain", "harbor-cafe", "web", "production", 422],
    ["oldshop.example", "harbor-cafe", "web", "production", 409],
    ["new.example", "harbor-cafe", "nothing", "production", 404],
    ["new.example", "harbor-cafe", "web", "new-menu", 409],
  ])("refuses %s for %s %s %s with %i", (hostname, slug, app, env, status) => {
    expect(claim(hostname, slug, app, env).status).toBe(status)
    expect(store.addresses).toHaveLength(2)
  })

  it("gives only the addresses under one domain", () => {
    claim("notharborcafe.example")
    const under = call("GET", "/domains?under=harborcafe.example").body as Address[]
    expect(under.map((a) => a.hostname)).toEqual(["www.harborcafe.example"])
  })

  it("adds, changes and deletes records", () => {
    const change = { type: "A", name: "shop.harborcafe.example", content: "192.0.2.30", ttl: 1, proxied: true, priority: null }
    expect(call("POST", `${zone}/records`, { ...change, content: "here" }).status).toBe(400)
    call("POST", `${zone}/records`, change)
    const added = records().records.at(-1)!
    expect(added).toMatchObject(change)
    expect(call("POST", `${zone}/records`, change).body).toEqual({ detail: "An identical record already exists." })
    call("PUT", `${zone}/records/${added.id}`, { ...change, content: "192.0.2.31" })
    expect(records().records.at(-1)).toMatchObject({ id: added.id, content: "192.0.2.31" })
    const stale = call("PUT", `${zone}/records/${added.id}`, { ...change, was: change })
    expect(stale).toMatchObject({ status: 409, body: { detail: expect.stringContaining("Somebody changed this record meanwhile.") } })
    expect(call("PUT", `${zone}/records/${added.id}`, { ...change, was: { ...change, content: "192.0.2.31" } }).status).toBe(200)
    call("DELETE", `${zone}/records/${added.id}`)
    expect(records().records).toHaveLength(8)
    expect(call("DELETE", `${zone}/records/${added.id}`).status).toBe(404)
  })

  it("has a domain with 250 records and one that can't be read", () => {
    addHardCase(store, start)
    const named = (name: string) => records(store.zones.find((z) => z.name === name)!.id)
    expect(named("many-records.example").records).toHaveLength(250)
    expect(named("unreadable.example")).toMatchObject({ records: [], providers: [{ status: "degraded" }] })
  })

  it("says what each record is for", () => {
    const { records } = call("GET", "/dns?zone=z-harborcafe").body as DnsAnswer
    const uses = Object.fromEntries(records.map((r) => [`${r.type} ${r.name}`, r.use?.kind]))
    expect(uses).toMatchObject({
      "CNAME www.harborcafe.example": "app", "MX harborcafe.example": "mail", "TXT _dmarc.harborcafe.example": "mail",
    })
    expect(uses["SRV _sip._tcp.harborcafe.example"]).toBeUndefined()
  })
})

describe("databases and templates", () => {
  it("offers the four engines", () => {
    const engines = call("GET", "/databases/engines").body as { key: string }[]
    expect(engines.map((e) => e.key)).toEqual(["postgres", "mysql", "mariadb", "redis"])
  })

  it("has one database of each engine, a failed backup and a running one", () => {
    const all = call("GET", "/databases").body as { id: string; engine: string }[]
    expect(new Set(all.map((d) => d.engine))).toEqual(new Set(["postgres", "mysql", "mariadb", "redis"]))
    const last = (id: string) => (call("GET", `/databases/${id}/backups`).body as { status: string }[])[0].status
    expect([last("db-atlas"), last("db-comments")]).toEqual(["error", "running"])
  })

  it("stops and starts a database everywhere it is shown", () => {
    const seen = () => project("harbor-cafe").services.find((s) => s.id === "db-harbor")!.state
    for (const [action, state] of [["stop", "stopped"], ["start", "running"], ["stop", "stopped"], ["restart", "running"]]) {
      expect(call("POST", `/databases/db-harbor/${action}`).status).toBe(200)
      expect(seen()).toBe(state)
    }
  })

  it("refuses a second backup or a restore while one runs", () => {
    expect(call("POST", "/databases/db-comments/backups").status).toBe(409)
    call("POST", "/databases/db-harbor/backups")
    expect(call("POST", "/databases/db-harbor/backups/b-harbor-3/restore").status).toBe(202)
  })

  it("backs a database up before it restores one", () => {
    call("POST", "/databases/db-harbor/backups/b-harbor-3/restore")
    const [before] = call("GET", "/databases/db-harbor/backups").body as { trigger: string; status: string }[]
    expect(before).toMatchObject({ trigger: "before_restore", status: "ok" })
  })

  it("keeps the connection details out of the database's own answer", () => {
    expect(JSON.stringify(call("GET", "/databases/db-harbor").body)).not.toContain("sample-harbor-password")
    expect((call("GET", "/databases/db-harbor/connection").body as { password: string }).password).toBe("sample-harbor-password")
  })

  it("sets one schedule for an environment's databases that can be backed up", () => {
    call("PATCH", "/databases/schedule?environment_id=atlas-docs:production", { time: "04:30" })
    const schedule = call("GET", "/databases/schedule?environment_id=atlas-docs:production").body as {
      time: string; days: number; databases: { name: string; supports_backup: boolean }[]
    }
    expect([schedule.time, schedule.days]).toEqual(["04:30", 14])
    expect(schedule.databases.map((d) => [d.name, d.supports_backup])).toEqual([
      ["cache", false], ["comments", true], ["database", true],
    ])
  })

  it("refuses a schedule where there is nothing to back up", () => {
    expect(call("PATCH", "/databases/schedule?environment_id=field-notes:production", { time: "04:30" })).toMatchObject({
      status: 409, body: { detail: "There is no database here to back up yet." },
    })
  })

  it("gives a database added or moved in the environment's schedule", () => {
    call("PATCH", "/databases/schedule?environment_id=atlas-docs:production", { time: "01:30", days: 30 })
    const made = call("POST", "/databases", { name: "orders", engine: "postgres", environment_id: "atlas-docs:production" })
    expect(call("POST", "/console/projects/old-journal/services/db-archive/move", { environment: "atlas-docs:production" }).status).toBe(200)
    for (const id of [(made.body as { id: string }).id, "db-archive"]) {
      const db = call("GET", `/databases/${id}`).body as { backup_cron: string; backup_keep: number }
      expect([db.backup_cron, db.backup_keep]).toEqual(["30 1 * * *", 30])
    }
  })

  it("puts a new database into the environment, and takes it out with its service", () => {
    const made = call("POST", "/databases", { name: "orders", engine: "postgres", environment_id: "atlas-docs:staging" })
    expect(made.status).toBe(201)
    const id = (made.body as { id: string }).id
    expect(project("atlas-docs", start, "?env=staging").services.map((s) => s.name)).toContain("orders")
    expect(call("POST", "/databases", { name: "orders", engine: "postgres", environment_id: "atlas-docs:staging" }).status).toBe(409)
    expect(call("POST", "/databases", { name: "x", engine: "postgres", environment_id: "atlas-docs:staging" }).status).toBe(422)
    expect(call("DELETE", `/console/projects/atlas-docs/services/${id}?confirm=orders&env=staging`).status).toBe(204)
    expect(call("GET", `/databases/${id}`).status).toBe(404)
  })

  it("asks for the name before removing a service", () => {
    expect(call("DELETE", "/console/projects/harbor-cafe/services/db-harbor?confirm=data").status).toBe(422)
    expect(call("DELETE", "/console/projects/harbor-cafe/services/db-harbor?confirm=database").status).toBe(204)
  })

  it("refuses to move a service a variable ties to its environment, and names the variable", () => {
    const refused = call("POST", "/console/projects/harbor-cafe/services/db-harbor/move", { environment: "atlas-docs:production" })
    expect(refused.status).toBe(409)
    expect((refused.body as { variables: string[] }).variables).toEqual(["web DATABASE_URL"])
    expect(call("POST", "/console/projects/atlas-docs/services/db-cache/move", { environment: "atlas-docs:new-menu" }).status).toBe(404)
    expect(call("POST", "/console/projects/harbor-cafe/services/db-harbor/move", { environment: "harbor-cafe:new-menu" }).status).toBe(422)
  })

  it("lists twelve apps in four categories, tells about one and installs it", () => {
    const { apps, categories } = call("GET", "/marketplace").body as MarketplaceList
    expect([apps.length, [...new Set(apps.map((a) => a.category))].sort()]).toEqual([12, [...categories].sort()])
    expect((call("GET", "/marketplace/wordpress").body as MarketplaceApp).kinds.map((k) => k.recommended)).toEqual([true, false, false])
    expect(call("GET", "/marketplace/nothing")).toMatchObject({ status: 404, body: { detail: "This app isn't in the marketplace." } })
    const installed = call("POST", "/apps/install", { slug: "ghost", name: "Docs Blog", environment_id: "atlas-docs:production" })
    expect(installed.body).toMatchObject({ project: "docs-blog" })
    expect(project("atlas-docs").services.find((s) => s.name === "docs-blog")?.origin).toBe("template")
    expect(call("POST", "/apps/install", { slug: "ghost", name: "fresh", new_project: "Atlas Docs" }).body)
      .toEqual({ detail: "A project named 'atlas-docs' already exists." })
    expect(call("POST", "/apps/install", { slug: "ghost", name: "shared", new_project: "Fresh" }).status).toBe(409)
    expect((call("GET", "/console/projects").body as { slug: string }[]).some((p) => p.slug === "fresh")).toBe(false)
    expect(call("POST", "/apps/install", { slug: "ghost", name: "shared", environment_id: "atlas-docs:production" }).body)
      .toEqual({ detail: "The name 'shared' is taken. Choose another name." })
  })

  it("answers neither while its plugin is off", () => {
    call("PUT", "/plugins/templates", { enabled: false })
    call("PUT", "/plugins/databases", { enabled: false })
    expect([call("GET", "/marketplace").status, call("GET", "/databases").status]).toEqual([404, 404])
  })

  it("says where each service of the team is", () => {
    const apps = call("GET", "/teams/northlight/apps").body as { name: string; database_id: string | null; environment: { slug: string } }[]
    expect(apps.find((a) => a.database_id === "db-cache")).toMatchObject({ name: "cache", environment: { slug: "production" } })
  })
})

describe("mail", () => {
  const detail = (domain: string) => call("GET", `/mail/domains/${domain}`).body as MailDomainDetail
  const states = (domain: string) => detail(domain).records.map((r) => `${r.name} ${r.type} ${r.state}`)

  it("has mailboxes on two domains, one nearly full, within a Pro plan", () => {
    expect(detail("northlight.example").mailboxes.map((m) => [m.username, m.percent_used])).toEqual([
      ["ops@northlight.example", 41], ["press@northlight.example", 92], ["sam@northlight.example", 23],
    ])
    expect(detail("harborcafe.example").aliases.map((a) => a.address)).toEqual(["orders@harborcafe.example"])
    expect(call("GET", "/mail/usage").body).toEqual({
      mailboxes_used: 4, mailboxes_limit: 25, storage_mb_used: 12288, storage_mb_limit: 25600, unlimited: false,
    })
    expect(detail("northlight.example").webmail_url).toBe("https://webmail.example")
  })

  it("checks the records, and adds the missing ones to the zone", () => {
    expect(states("northlight.example").every((s) => s.endsWith(" ok"))).toBe(true)
    expect(states("harborcafe.example").filter((s) => !s.endsWith(" ok"))).toEqual(["dkim._domainkey.harborcafe.example TXT missing"])
    const added = call("POST", "/mail/domains/harborcafe.example/records").body as { dns_records: { status: string }[] }
    expect(added.dns_records.map((r) => r.status)).toEqual(["skipped", "skipped", "created", "skipped"])
    expect(states("harborcafe.example").every((s) => s.endsWith(" ok"))).toBe(true)
  })

  it("sets up mail only on the team's own domain", () => {
    expect(call("GET", "/mail/domains/oldshop.example/setup").body).toEqual({ allowed: false, reason: "Add this domain under Domains first." } satisfies MailSetup)
    expect(call("GET", "/mail/domains/harborcafe.example/setup").body).toEqual({ allowed: false, reason: "This domain already has mail set up." })
    expect(call("POST", "/mail/domains", { domain: "oldshop.example" }).status).toBe(403)
    expect(call("DELETE", "/mail/domains/harborcafe.example").body)
      .toEqual({ detail: "harborcafe.example still has 1 mailbox. Delete it first, then stop its mail." })
    expect(call("DELETE", "/mail/mailboxes/hello@harborcafe.example").status).toBe(200)
    expect(call("DELETE", "/mail/domains/harborcafe.example").status).toBe(200)
    expect(call("POST", "/mail/domains", { domain: "harborcafe.example" }).status).toBe(200)
    expect(detail("harborcafe.example").mailboxes).toEqual([])
  })

  it("shows a password it made once, and refuses what the plan doesn't allow", () => {
    const made = call("POST", "/mail/mailboxes", { local_part: "bob", domain: "northlight.example", quota_mb: 1024, password: "" }).body as MailboxChanged
    expect(made.password).toMatch(/^smpl-/)
    expect(JSON.stringify(detail("northlight.example"))).not.toContain(made.password)
    const typed = call("POST", "/mail/mailboxes", { local_part: "eve", domain: "northlight.example", quota_mb: 1024, password: "typed-password" })
    expect((typed.body as MailboxChanged).password).toBe("")
    const big = call("POST", "/mail/mailboxes", { local_part: "big", domain: "northlight.example", quota_mb: 20480, password: "" })
    expect(big.status).toBe(402)
    expect((big.body as { detail: string }).detail).toBe(
      "Your plan allows 25 GB of mail and 14 GB is given to mailboxes. Choose a smaller size, or ask for a larger plan.",
    )
  })

  it("holds messages per domain, and lets them go", () => {
    expect((call("GET", "/mail/quarantine?domain=northlight.example").body as unknown[]).length).toBe(2)
    expect((call("GET", "/mail/quarantine?domain=harborcafe.example").body as unknown[]).length).toBe(0)
    call("POST", "/mail/quarantine/actions", { ids: [1], action: "release" })
    expect((call("GET", "/mail/quarantine").body as unknown[]).length).toBe(1)
  })
})

describe("backups of mail", () => {
  const seen = (address: string) => call("GET", `/mail/mailboxes/${address}/backups`).body as MailboxBackups
  const deleted = () => (call("GET", "/mail/domains/northlight.example/backups").body as MailBackups).deleted.map((d) => d.address)

  it("brings a mailbox back step by step, each time into a folder of its own", () => {
    const restore = () => call("POST", "/mail/mailboxes/sam@northlight.example/restore", { backup_id: "bk-mail-2" })
    const first = restore()
    expect(first).toMatchObject({ status: 202, body: { password: "", restore: { status: "waiting", messages: null } } })
    expect(restore().status).toBe(409)
    expect(["waiting", "running", "ok"].map(() => seen("sam@northlight.example").restores[0].status)).toEqual(["waiting", "running", "ok"])
    expect(seen("sam@northlight.example").restores[0].messages).toBe(760)
    // Which name is free is only known once mail goes into it.
    expect((first.body as MailboxRestoreStarted).restore.folder).toBe("")
    const { folder } = seen("sam@northlight.example").restores[0]
    expect(folder).toMatch(/^Restored \d+ \w+$/)
    expect((restore().body as MailboxRestoreStarted).restore.folder).toBe("")
    seen("sam@northlight.example")
    expect(seen("sam@northlight.example").restores[0].folder).toBe(`${folder} 2`)
  })

  it("refuses to make a mailbox again when the plan has no room for its mail, or its address is an alias", () => {
    const again = () => call("POST", "/mail/mailboxes/lena@northlight.example/restore", { backup_id: "bk-mail-1" })
    const held = store.backups.mail.made.flatMap((b) => b.held.filter((h) => h.address === "lena@northlight.example"))
    const { bytes } = held[0]
    held.forEach((h) => { h.bytes = 900 * 1024 ** 3 })
    expect(again()).toMatchObject({ status: 409, body: { detail: expect.stringContaining("your plan has") } })
    held.forEach((h) => { h.bytes = bytes })
    store.mail.aliases[0].address = "lena@northlight.example"
    expect(again()).toMatchObject({ status: 409, body: { detail: expect.stringContaining("is an alias now") } })
    expect(store.mail.mailboxes.some((m) => m.username === "lena@northlight.example")).toBe(false)
  })

  it("lists a deleted mailbox until it is made again", () => {
    expect(deleted()).toEqual(["lena@northlight.example"])
    call("DELETE", "/mail/mailboxes/sam@northlight.example")
    expect(deleted()).toEqual(["lena@northlight.example", "sam@northlight.example"])
    const made = call("POST", "/mail/mailboxes/lena@northlight.example/restore", { backup_id: "bk-mail-1" }).body as MailboxRestoreStarted
    expect(made.password).toMatch(/^smpl-/)
    expect(deleted()).toEqual(["sam@northlight.example"])
    expect(call("GET", "/mail/mailboxes/ann@elsewhere.example/backups").status).toBe(404)
  })

  it("backs up all mail, as often as was chosen", () => {
    expect(call("PUT", "/admin/backups/mail", { every_hours: 5 }).status).toBe(422)
    expect(call("PUT", "/admin/backups/mail", { every_hours: 24 }).body).toMatchObject({ found: true, every_hours: 24 })
    expect(call("POST", "/admin/backups/mail")).toMatchObject({ status: 202, body: { kind: "mail" } })
    expect(seen("sam@northlight.example").backups).toHaveLength(4)
  })
})

describe("the platform", () => {
  it("moves a team through its states, and refuses a step that doesn't fit", () => {
    const teams = () => call("GET", "/tenants").body as PlatformTeam[]
    expect(teams().map((t) => t.status)).toEqual(["active", "active", "pending", "pending", "suspended", "rejected"])
    expect(call("POST", "/tenants/field-notes/approve")).toMatchObject({ status: 200, body: { status: "active" } })
    expect(call("POST", "/tenants/field-notes/approve").status).toBe(409)
    expect(call("POST", "/tenants/tin-drum/reactivate").status).toBe(409)
    expect(call("POST", "/tenants/old-mill/reactivate").status).toBe(200)
    expect(call("POST", "/tenants/no-such/approve").status).toBe(404)
    expect((call("GET", "/admin/overview").body as PlatformOverview).tenant_status).toMatchObject({ active: 4, pending: 1 })
    expect((call("GET", "/audit?action=tenant.approve").body as AuditPage).events[0]).toMatchObject({ target: "field-notes", team: "" })
  })

  it("keeps plans: new, changed, archived", () => {
    const plan: PlanInput = {
      key: "team", name: "Team", description: "", price_cents: 4900, currency: "usd", max_apps: 5, max_domains: 5,
      max_mailboxes: 5, mail_storage_mb: 1024, cpu_millicores: 4000, mem_mb: 4096, disk_mb: 10240, sort_order: 40,
    }
    const made = call("POST", "/plans", plan)
    expect(made).toMatchObject({ status: 200, body: { key: "team", is_archived: false } })
    expect(call("POST", "/plans", plan).status).toBe(422)
    const { id } = made.body as Plan
    expect(call("PATCH", `/plans/${id}`, { max_apps: 7 }).body).toMatchObject({ max_apps: 7, name: "Team" })
    expect(call("PATCH", `/plans/${id}`, { max_apps: 9 }).status).toBe(422)
    expect((call("GET", "/plans").body as Plan[]).at(-1)).toMatchObject({ max_apps: 7 })
    call("POST", `/plans/${id}/archive`)
    const keys = (query: string) => (call("GET", `/plans${query}`).body as Plan[]).map((p) => p.key)
    expect(keys("")).toEqual(["starter", "pro"])
    expect(keys("?include_archived=true")).toEqual(["starter", "pro", "legacy", "team"])
  })

  it("puts a team on another plan", () => {
    const put = (slug: string, plan_key: string, even_if_over = false) => call("PUT", `/tenants/${slug}/plan`, { plan_key, even_if_over })
    expect(put("harbor-cafe", "pro")).toMatchObject({ status: 200, body: { slug: "harbor-cafe", plan_key: "pro" } })
    expect((call("GET", "/audit?action=tenant.plan").body as AuditPage).events[0]).toMatchObject({ target: "harbor-cafe", details: "starter to pro" })
    expect(put("harbor-cafe", "nope")).toMatchObject({ status: 422, body: { detail: "There is no plan with the key nope." } })
    expect(put("harbor-cafe", "legacy")).toMatchObject({ status: 422, body: { detail: "Legacy is archived. Choose another plan." } })
    expect(put("tin-drum", "pro").status).toBe(422)
    expect(put("no-such", "pro").status).toBe(404)
  })

  it("asks before a plan smaller than what the team has", () => {
    const { id } = (call("GET", "/plans").body as Plan[])[0]
    call("PATCH", `/plans/${id}`, { max_apps: 1 })
    const put = (even_if_over: boolean) => call("PUT", "/tenants/northlight/plan", { plan_key: "starter", even_if_over })
    expect(put(false).status).toBe(409)
    expect(call("GET", "/usage").body).toMatchObject({ plan_key: "pro", apps_limit: 10 })
    expect(put(true).status).toBe(200)
    expect(call("GET", "/usage").body).toMatchObject({ plan_key: "starter", plan_name: "Starter", apps_limit: 1 })
  })

  it("adds credit to a team", () => {
    const harbor = () => (call("GET", "/billing/credits/overview").body as TeamCredit[]).find((r) => r.tenant_name === "Harbor Cafe")!
    const add = (amount_usd: number) => call("POST", "/billing/credits", { tenant_id: harbor().tenant_id, amount_usd })
    expect(add(10)).toMatchObject({ status: 200, body: { balance_usd: 10 } })
    expect(harbor().balance_usd).toBe(10)
    expect(add(0).status).toBe(422)
  })

  it("pages and filters the audit log", () => {
    const all = (call("GET", "/audit?limit=200").body as AuditPage).events
    expect(call("GET", "/audit?limit=2&offset=2").body).toMatchObject({ total: 50, limit: 2, offset: 2, events: [all[2], all[3]] })
    const adas = (call("GET", "/audit?actor=ada").body as AuditPage).events
    expect(adas.length).toBeGreaterThan(0)
    expect(adas.every((e) => e.actor_email === "ada@northlight.example")).toBe(true)
  })

  it("has no plans or credit when Usage is off for everyone", () => {
    call("PUT", "/admin/plugins/usage", { enabled: false })
    expect(call("GET", "/plans").status).toBe(404)
    expect(call("PUT", "/tenants/harbor-cafe/plan", { plan_key: "pro" }).status).toBe(404)
    expect(call("GET", "/billing/credits/overview").status).toBe(404)
    expect(call("GET", "/tenants").status).toBe(200)
  })
})

it("lists the data that a removed app leaves, until it is deleted", () => {
  const service = project("old-journal").services.find((s) => s.origin === "imported")!
  expect(call("DELETE", `/console/projects/old-journal/services/${service.id}?confirm=${service.name}`).status).toBe(204)
  const [kept] = project("old-journal").keptData
  expect(kept).toMatchObject({ name: service.name, removedAt: start.toISOString() })
  const place = `/console/projects/old-journal/kept-data/${kept.id}`
  expect(call("DELETE", `${place}?confirm=no`).status).toBe(422)
  expect(call("DELETE", `${place}?confirm=${kept.name}`).status).toBe(204)
  expect(project("old-journal").keptData).toEqual([])
  expect(call("DELETE", `${place}?confirm=${kept.name}`).status).toBe(404)
})

describe("what a project uses", () => {
  const used = (query = "") => call("GET", `/console/projects/harbor-cafe/cards/usage${query}`).body as UseCard
  const off = (key: string) => call("PUT", `/plugins/${key}`, { enabled: false })

  it("is told of the services that it lists", () => {
    expect(used().services.map((s) => s.name)).toEqual(["web", "database"])
    off("databases")
    expect(used().services.map((s) => s.name)).toEqual(["web"])
    expect(used().total).toBeNull()
  })

  it("is told of one app, also beside a database of the same name", () => {
    call("POST", "/databases", { name: "web", engine: "postgres", environment_id: "harbor-cafe:production" })
    expect(used("?app=web")).toMatchObject({ services: [{ name: "web", kind: "app" }], total: null })
    expect(new Set(used().services.map((s) => s.ref)).size).toBe(3)
  })

  it("has no traffic while Analytics is off, which counts it", () => {
    const team = () => call("GET", "/console/usage?period=24h").body as MeasuredUse
    const another = () => call("GET", "/admin/usage/harbor-cafe?period=24h").body as MeasuredUse
    expect(used().total!.traffic).toBeGreaterThan(0)
    expect(team().traffic.total).toBeGreaterThan(0)
    off("analytics")
    expect([...used().services, used().total!].map((s) => s.traffic)).toEqual([null, null, null])
    expect(used().total!.memory).toBeGreaterThan(0)
    expect(team().traffic).toEqual({ total: null, by: Array(24).fill(null) })
    expect(team().projects.map((p) => p.traffic)).toEqual([null, null, null, null])
    // Another account has switched nothing off.
    expect(another().traffic.total).toBeGreaterThan(0)
    call("PUT", "/admin/plugins/analytics", { enabled: false })
    expect(another().traffic.total).toBeNull()
  })
})

describe("one app of a project", () => {
  const app = (slug: string, name: string, query = "", now = start) => call("GET", `/console/projects/${slug}/apps/${name}${query}`, undefined, now)

  it("says what is live of it and what it is made of", () => {
    const seen = app("old-journal", "web").body as AppDetail
    expect(seen.service).toEqual(project("old-journal").services[0])
    expect(seen.live).toMatchObject({ app: "web", status: "ready" })
    expect(seen.service.liveSince).toBe(seen.live?.liveAt)
    expect(seen.parts.map((p) => [p.name, p.state])).toEqual([["app", "running"], ["db", "running"], ["migrate", "finished"]])
  })

  it("is deploying alone, while the version before stays live", () => {
    const before = (app("atlas-docs", "api").body as AppDetail).live
    deploy("atlas-docs", "api")
    const services = project("atlas-docs", at(1)).services.filter((s) => s.kind === "app")
    expect(services.map((s) => [s.name, s.deploying])).toEqual([["web", false], ["api", true]])
    expect((app("atlas-docs", "api", "", at(1)).body as AppDetail).live).toEqual(before)
  })

  it("can't be stopped while it is deployed, and says which deployment that is", () => {
    const { id } = deploy("harbor-cafe", "web").body as Deployment
    const web = (now: Date) => project("harbor-cafe", now).services.find((s) => s.name === "web")!
    expect(web(at(1)).coming).toEqual({ deployment: id, canCancel: true })
    const refused = call("POST", "/apps/web/stop", undefined, at(1))
    expect(refused.status).toBe(409)
    expect(refused.body).toEqual({ detail: "web is being deployed. Try again when that is done." })
    expect(web(at(600)).coming).toBeNull()
    expect(call("POST", "/apps/web/stop", undefined, at(600)).status).toBe(200)
  })

  it("is started by the next version that goes live", () => {
    const web = (now: Date) => project("harbor-cafe", now).services.find((s) => s.name === "web")!
    web(start)
    call("POST", "/apps/web/stop")
    expect(web(at(1)).state).toBe("stopped")
    deploy("harbor-cafe", "web", at(2))
    expect(web(at(3)).state).toBe("stopped")
    expect(web(at(600)).state).toBe("running")
  })

  it("takes its versions along when it is moved, and still runs while the next one is built", () => {
    const { id, commit } = (app("atlas-docs", "api").body as AppDetail).live!
    expect(call("POST", "/console/projects/atlas-docs/services/api/move", { environment: "field-notes:production" }).status).toBe(200)
    expect((app("field-notes", "api").body as AppDetail).live).toMatchObject({ id, commit })
    expect(list("atlas-docs", "api")).toEqual([])
    deploy("field-notes", "api", at(1))
    expect(app("field-notes", "api", "", at(2)).body).toMatchObject({ live: { id }, service: { state: "running", busy: "deploying" } })
  })

  it("leaves the versions of an app of the same name where they are", () => {
    const versions = (project: string) => list(project, "web").map((d) => d.id)
    const there = versions("atlas-docs")
    // It refers to the database of its project.
    expect(call("DELETE", "/console/projects/harbor-cafe/variables/DATABASE_URL?env=production&app=web").status).toBe(200)
    expect(call("POST", "/console/projects/harbor-cafe/services/web/move", { environment: "atlas-docs:production" }).status).toBe(200)
    expect(versions("atlas-docs")).toEqual(there)
  })

  it("takes its versions with it when it is removed, and those of its previews", () => {
    expect(list("harbor-cafe", "web").length).toBeGreaterThan(0)
    expect(call("DELETE", "/console/projects/harbor-cafe/services/web?confirm=web").status).toBe(204)
    const left = store.projects.find((p) => p.slug === "harbor-cafe")!.deployments
    expect(left.filter((d) => d.app === "web")).toEqual([])
  })

  it("isn't found in another project or environment", () => {
    for (const [slug, name, query] of [["harbor-cafe", "api", ""], ["harbor-cafe", "database", ""], ["atlas-docs", "web", "?env=gone"]]) {
      expect(app(slug, name, query).status).toBe(404)
    }
  })

  it("has crashes of its own", () => {
    const errors = (slug: string, query: string) => call("GET", `/console/projects/${slug}/cards/errors${query}`)
    expect(errors("atlas-docs", "?env=production&app=api").body).toMatchObject({ app: "api", count: 0 })
    expect(errors("atlas-docs", "?env=production&app=nope").status).toBe(404)
  })
})

describe("variables that wait", () => {
  const path = (slug: string, env = "production") => `/console/projects/${slug}/variables?env=${env}&app=web`
  const variables = (slug: string, now = start, env?: string) => call("GET", path(slug, env), undefined, now).body as Variables
  const save = (value: string, now = start) =>
    call("PUT", path("harbor-cafe"), { variables: [{ key: "SITE_NAME", value, secret: false }] }, now)
  const live = (now = start) => project("harbor-cafe", now).live!

  it("wait until a version gets them, and applying builds the commit that is live", () => {
    expect(variables("harbor-cafe")).toMatchObject({ waiting: false, applies: "" })
    save("Cafe")
    expect(variables("harbor-cafe")).toMatchObject({ waiting: true, applies: live().commit })
    call("POST", "/console/projects/harbor-cafe/deploy", { env: "production", app: "web", commit: live().commit }, at(1))
    expect(variables("harbor-cafe", at(2)).waiting).toBe(true)
    expect(variables("harbor-cafe", at(600))).toMatchObject({ waiting: false, applies: "" })
    expect(live(at(600)).commit).toBe(live().commit)
  })

  it("don't when they were taken back, and a restart doesn't bring them", () => {
    save("Cafe")
    call("POST", "/apps/web/restart")
    expect(variables("harbor-cafe").waiting).toBe(true)
    save("Harbor Cafe")
    expect(variables("harbor-cafe").waiting).toBe(false)
  })

  it("aren't known for an app that isn't from Git, and can't be applied in a preview", () => {
    expect(variables("old-journal")).toMatchObject({ waiting: null, applies: "", unreadable: [] })
    save("Cafe")
    expect(variables("harbor-cafe", start, "new-menu")).toMatchObject({ waiting: true, applies: "" })
  })

  it("can't be applied to a version from another repository", () => {
    const repository = (address: string) => call("PATCH", "/console/projects/harbor-cafe/settings/git?app=web", { repository: address })
    save("Cafe")
    repository("https://github.com/Northlight/harbor-cafe.git")
    expect(variables("harbor-cafe")).toMatchObject({ waiting: true, applies: live().commit })
    repository("github.com/acme/other")
    expect(variables("harbor-cafe")).toMatchObject({ waiting: true, applies: "", unreadable: [] })
    const [, before] = list("harbor-cafe", "web").filter((d) => d.liveAt)
    deploy("harbor-cafe", "web", at(1))
    save("Harbor", at(20))
    expect(variables("harbor-cafe", at(20))).toMatchObject({ waiting: true, applies: live(at(20)).commit })
    call("POST", `/console/projects/harbor-cafe/deployments/${before.id}/rollback`, undefined, at(21))
    save("Cafe", at(40))
    expect(live(at(40)).commit).toBe(before.commit)
    expect(variables("harbor-cafe", at(40))).toMatchObject({ waiting: true, applies: "" })
  })

  it("name the ones that refer to a database that is gone", () => {
    save("Cafe")
    expect(variables("harbor-cafe", start, "new-menu").unreadable).toEqual([])
    call("DELETE", "/console/projects/harbor-cafe/services/db-harbor?confirm=database")
    for (const env of ["production", "new-menu"]) {
      expect(variables("harbor-cafe", start, env)).toMatchObject({ waiting: null, applies: "", unreadable: ["DATABASE_URL"] })
    }
  })

  it("name the ones that can't be read", () => {
    addHardCase(store, start)
    const { slug } = store.projects.at(-1)!
    expect(variables(slug)).toMatchObject({ waiting: null, applies: "", unreadable: ["WRITTEN_WITH_ANOTHER_SECRET"] })
  })
})
