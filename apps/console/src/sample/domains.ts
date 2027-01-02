import type {
  Address, DnsAnswer, DnsRecord, DnsUse, DomainEntry, DomainsOverview, ProjectAddresses, ProjectDns, Provider, Routing, ZoneSettings, ZoneTraffic,
} from "@/contract/domains"

import { ok, refuse, type Answer } from "./answer"
import { brings, mailSummaries } from "./mail"
import type { Store, StoredAddress, StoredProject, StoredZone } from "./store"

const TARGET = "edge.tetra.example"
const PREVIEW = "A preview only has its automatic address."
const IMPORTED = "This app was imported. Its addresses are still set up on the server."
const HOSTNAME = /^([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+([a-z]{2,}|xn--[a-z0-9-]*[a-z0-9])$/

const record = (id: number, type: string, name: string, content: string, more: Partial<DnsRecord> = {}): DnsRecord => ({
  id: `r${id}`, type, name, content, ttl: 1, proxied: ["A", "AAAA", "CNAME"].includes(type) ? false : null, priority: null, ...more,
})

const SETTINGS: ZoneSettings = {
  ssl: "full", always_use_https: "on", development_mode: "off", security_level: "medium", dnssec: "disabled",
}

export const sampleDomains = (): Pick<Store, "zones" | "addresses"> => ({
  zones: [
    {
      id: "z-harborcafe", name: "harborcafe.example", status: "active", broken: false, settings: { ...SETTINGS },
      records: [
        record(1, "A", "harborcafe.example", "192.0.2.10", { proxied: true }),
        record(2, "AAAA", "harborcafe.example", "2001:db8::10", { proxied: true }),
        record(3, "CNAME", "www.harborcafe.example", TARGET),
        record(4, "MX", "harborcafe.example", "mail.northlight.example", { priority: 10 }),
        record(5, "TXT", "harborcafe.example", "v=spf1 include:northlight.example -all"),
        record(6, "TXT", "_dmarc.harborcafe.example", "v=DMARC1; p=quarantine"),
        record(7, "SRV", "_sip._tcp.harborcafe.example", "5 5060 sip.harborcafe.example", { priority: 10 }),
        record(8, "CAA", "harborcafe.example", '0 issue "letsencrypt.org"'),
      ],
    },
    {
      id: "z-northlight", name: "northlight.example", status: "active", broken: false, settings: { ...SETTINGS, dnssec: "active" },
      records: [
        record(9, "A", "mail.northlight.example", "192.0.2.20"),
        record(10, "MX", "northlight.example", "mail.northlight.example", { priority: 10 }),
        record(11, "TXT", "northlight.example", "v=spf1 include:northlight.example -all"),
        record(12, "TXT", "dkim._domainkey.northlight.example", "v=DKIM1;k=rsa;p=SAMPLE-northlight.example"),
        record(13, "TXT", "_dmarc.northlight.example", "v=DMARC1; p=quarantine"),
      ],
    },
  ],
  addresses: [
    { id: "a1", hostname: "www.harborcafe.example", project: "harbor-cafe", env: "production", app: "web", step: "live", tries: 0 },
    { id: "a2", hostname: "oldshop.example", project: "field-notes", env: "production", app: "web", step: "waiting", tries: 0 },
  ],
})

function viewAddress(a: StoredAddress): Address {
  const proven = a.step !== "waiting"
  return {
    id: a.id, project: a.app, hostname: a.hostname, status: proven ? "verified" : "pending",
    txt_name: `_tetra-challenge.${a.hostname}`, txt_value: `sample-${a.id}`, cname_target: TARGET,
    state: a.step, points_here: proven,
    certificate: a.step === "live" ? "active" : "waiting",
    reason: {
      waiting: "Add the TXT record that proves this address is yours, then check again.",
      connecting: "The certificate is being made. This can take a few minutes.",
      live: "",
    }[a.step],
  }
}

/** The first look finds no record yet, the second proves it, and the third finds it live. */
function check(a: StoredAddress): Answer {
  if (a.step === "waiting" && a.tries++ === 0) {
    return refuse(409, `TXT record not found yet. Add ${viewAddress(a).txt_name}, wait a few minutes and check again.`)
  }
  a.step = a.step === "waiting" ? "connecting" : "live"
  return ok(viewAddress(a))
}

function claim(store: Store, project: StoredProject, env: string, body: { app?: string; hostname?: string }): Answer {
  const app = project.services.find((s) => s.kind === "app" && s.env === env && s.name === body.app)
  if (!app) return refuse(404, "App not found.")
  const note = whyNot(project, env, app.name)
  if (note) return refuse(409, note)
  const typed = (body.hostname ?? "").trim().toLowerCase().replace(/\.$/, "")
  // кафић.срб is kept in the form DNS uses, xn--….xn--90a3ac.
  const hostname = [...typed].some((c) => c > "\x7f") && URL.canParse(`http://${typed}`) ? new URL(`http://${typed}`).hostname : typed
  if (!HOSTNAME.test(hostname)) return refuse(422, "Enter a valid domain name, e.g. www.example.com.")
  if (store.addresses.some((a) => a.hostname === hostname)) return refuse(409, "This domain is already claimed.")
  const address: StoredAddress = {
    id: `a${++store.counter}`, hostname, project: project.slug, env, app: app.name, step: "waiting", tries: 0,
  }
  store.addresses.unshift(address)
  return ok(viewAddress(address), 201)
}

function whyNot(project: StoredProject, env: string, app: string | null): string {
  if (!app) return "Add an app first. A domain opens an app."
  if (project.environments.find((e) => e.slug === env)?.kind === "preview") return PREVIEW
  return project.services.some((s) => s.name === app && s.env === env && s.origin === "imported") ? IMPORTED : ""
}

/** `console/projects/{slug}/domains` */
export function projectDomains(
  store: Store, project: StoredProject, method: string, env: string, name: string | null, body: object,
): Answer {
  const environment = project.environments.find((e) => e.slug === env)
  if (!environment) return refuse(404, "This environment no longer exists.")
  if (method === "POST") return claim(store, project, env, body)
  const apps = project.services.filter((s) => s.kind === "app" && s.env === env)
  if (name && !apps.some((s) => s.name === name)) return refuse(404, "App not found.")
  const app = name ?? (apps.length ? project.mainApp : null)
  const note = whyNot(project, env, app)
  return ok({
    app,
    addresses: store.addresses.filter((a) => a.project === project.slug && a.env === env && a.app === app).map(viewAddress),
    automatic: app === project.mainApp ? environment.address : null,
    canAdd: !note && store.account.role !== "member",
    note,
  } satisfies ProjectAddresses)
}

const NAME_SERVERS = ["ada.ns.cloudflare.example", "bob.ns.cloudflare.example"]

const covers = (domain: string, name: string) => name === domain || name.endsWith(`.${domain}`)

const CLOUDFLARE: Provider = { name: "Cloudflare", status: "connected", detail: "" }

function overview(store: Store): DomainsOverview {
  const entries = new Map<string, DomainEntry>()
  const entry = (name: string) => {
    const known = [...entries.keys()].find((domain) => covers(domain, name)) ?? name.split(".").slice(-2).join(".")
    if (!entries.has(known)) entries.set(known, { name: known, zone: null, mail: [], hostnames: [] })
    return entries.get(known)!
  }
  for (const { id, name, status } of store.zones) entry(name).zone = { id, status, paused: false }
  for (const mail of mailSummaries(store.mail)) entry(mail.domain_name).mail.push(mail)
  for (const a of store.addresses) {
    const project = store.projects.find((p) => p.slug === a.project)
    entry(a.hostname).hostnames.push({
      id: a.id, hostname: a.hostname, status: a.step === "waiting" ? "pending" : "verified", stack: a.app,
      service: project
        ? { name: a.app, kind: "app", project_slug: project.slug, project_name: project.name, environment_slug: a.env }
        : null,
    })
  }
  return {
    providers: [CLOUDFLARE, { name: "Mailcow", status: "connected", detail: "" }],
    domains: [...entries.values()].sort((a, b) => (a.name < b.name ? -1 : 1)),
  }
}

type RecordChange = { type?: string; name?: string; content?: string; ttl?: number; proxied?: boolean; priority?: number | null; was?: Partial<DnsRecord> }

/** What Cloudflare would say about it. */
function problemWith(zone: StoredZone, change: RecordChange, id?: string): string | null {
  const { type = "", name = "", content = "" } = change
  if (type === "A" && !/^(\d{1,3}\.){3}\d{1,3}$/.test(content)) return "Content for A record must be a valid IPv4 address."
  if (type === "AAAA" && !/^[0-9a-f:]*:[0-9a-f:.]*$/i.test(content)) return "Content for AAAA record must be a valid IPv6 address."
  const same = (r: DnsRecord) => r.id !== id && r.type === type && r.name === name && r.content === content
  return zone.records.some(same) ? "An identical record already exists." : null
}

function zoneCall(store: Store, zone: StoredZone, method: string, parts: string[], data: object, now: Date): Answer {
  const [what, id] = parts
  const unreadable = refuse(502, "Cloudflare request failed.")
  if (what === "records") {
    const change = data as RecordChange
    const at = zone.records.findIndex((r) => r.id === id)
    if (id && at < 0) return refuse(404, "Record does not exist.")
    if (method === "DELETE") {
      zone.records.splice(at, 1)
      return ok({ ok: true, message: "DNS record deleted." })
    }
    const was = change.was
    if (was && (Object.keys(was) as (keyof DnsRecord)[]).some((key) => was[key] !== zone.records[at][key])) {
      return refuse(409, "Somebody changed this record meanwhile. The list shows it as it is now.")
    }
    const problem = problemWith(zone, change, id)
    if (problem) return refuse(400, problem)
    const next: DnsRecord = {
      ...record(0, change.type ?? "", change.name ?? "", change.content ?? "", { ttl: change.ttl ?? 1, priority: change.priority ?? null }),
      id: id ?? `r${100 + ++store.counter}`,
    }
    if (next.proxied !== null) next.proxied = change.proxied ?? false
    if (id) zone.records[at] = next
    else zone.records.push(next)
    return ok({ ok: true, message: id ? "DNS record updated." : "DNS record created." })
  }
  if (what === "settings") {
    if (method === "PATCH") {
      const { setting, value } = data as { setting: keyof ZoneSettings; value: string }
      zone.settings[setting] = value
      return ok({ ok: true, message: `${setting} updated.` })
    }
    const unknown: ZoneSettings = { ssl: "", always_use_https: "", development_mode: "", security_level: "", dnssec: "" }
    return ok(zone.broken ? unknown : zone.settings)
  }
  if (what === "dnssec") {
    zone.settings.dnssec = (data as { status: string }).status === "active" ? "pending" : "disabled"
    return ok({ ok: true, message: "DNSSEC updated." })
  }
  if (what === "purge") return ok({ ok: true, message: "Cache purge requested." })
  if (zone.broken) return unreadable
  if (what === "analytics") {
    const points = [640, 702, 688, 810, 795, 1204, 1120].map((requests, i) => ({
      date: new Date(now.getTime() - (6 - i) * 86_400_000).toISOString().slice(0, 10), requests, uniques: Math.round(requests / 9),
    }))
    const requests = points.reduce((sum, p) => sum + p.requests, 0)
    return ok({ points, totals: { requests, cached_requests: Math.round(requests * 0.6), threats: 3 } } satisfies ZoneTraffic)
  }
  if (what === "export") {
    const bind = zone.records.map((r) => `${r.name}.\t${r.ttl}\tIN\t${r.type}\t${r.priority ?? ""}${r.priority === null ? "" : " "}${r.content}`)
    return ok({ zone_id: zone.id, bind: `;; Domain: ${zone.name}.\n${bind.join("\n")}\n`, record_count: bind.length })
  }
  if (what === "import") {
    const lines = (data as { bind: string }).bind.split("\n").map((l) => /^(\S+)\s+(\d+)\s+IN\s+(\w+)\s+(.+)$/.exec(l.trim())).filter((l) => l !== null)
    if (!lines.length) return refuse(400, "No records were found in this file.")
    for (const [, name, ttl, type, content] of lines) {
      zone.records.push({ ...record(0, type, name.replace(/\.$/, ""), content, { ttl: Number(ttl) }), id: `r${100 + ++store.counter}` })
    }
    return ok({ ok: true, message: `Imported ${lines.length} records.` })
  }
  return refuse(404, "Not found.")
}

/** What each record is for, as the backend works it out. */
function useOf(store: Store, zone: StoredZone, r: DnsRecord): DnsUse | null {
  const address = (hostname: string) => store.addresses.find((a) => a.hostname === hostname)
  const path = (a: StoredAddress) => `/projects/${a.project}/apps/${a.app}/domains${a.env === "production" ? "" : `?env=${a.env}`}`
  const opens = ["A", "AAAA", "CNAME"].includes(r.type) && address(r.name)
  if (opens) {
    const project = store.projects.find((p) => p.slug === opens.project)
    return { kind: "app", label: `Opens ${opens.app} in ${project?.name ?? ""}`, path: path(opens) }
  }
  if (r.name.startsWith("_tetra-challenge.")) {
    const of = address(r.name.slice("_tetra-challenge.".length))
    return { kind: "proof", label: "Proves that the address is yours", path: of ? path(of) : "" }
  }
  const mail = store.mail.domains.find((d) => covers(d.name, r.name))
  if (!mail) return null
  const slug = mail.project ?? store.addresses.find((a) => covers(zone.name, a.hostname))?.project
  const page = `${slug ? `/projects/${slug}` : `/domains/${zone.name}`}/mail?mail=${mail.name}`
  const label = r.type === "MX" && r.name === mail.name ? `Brings mail to ${mail.name}`
    : r.type !== "TXT" ? null
    : r.name === mail.name && r.content.startsWith("v=spf1") ? `Says who may send mail as ${mail.name}`
    : r.name.endsWith("._domainkey." + mail.name) ? `Signs mail from ${mail.name}`
    : r.name === `_dmarc.${mail.name}` ? `Mail settings of ${mail.name}` : null
  return label ? { kind: "mail", label, path: page } : null
}

/** `console/projects/{slug}/dns…`, or null for any other address. `rest` is what comes after `dns`. */
export function projectDns(store: Store, project: StoredProject, method: string, rest: string[], wanted: string | null): Answer | null {
  const [name, action] = rest
  const zoneNamed = (domain: string) => store.zones.find((z) => z.name === domain)
  const entries = overview(store).domains
  const users = (d: DomainEntry) => [
    ...d.hostnames.filter((h) => !d.zone || brings(h.hostname) === d.name).map((h) => h.service?.project_slug),
    ...d.mail.filter((m) => !d.zone || m.domain_name === d.name).map((m) => store.mail.domains.find((s) => s.name === m.domain_name)?.project),
  ].filter(Boolean)
  if (method === "GET" && !name) {
    const kept = (d: DomainEntry) => (d.zone ? "cloudflare" as const : "elsewhere" as const)
    const here = entries.filter((d) => users(d).includes(project.slug) || zoneNamed(d.name)?.project === project.slug)
    const open = here.find((d) => d.name === wanted) ?? here[0]
    const zone = open && zoneNamed(open.name)
    return ok({
      domains: here.map((d) => ({ name: d.name, kept: kept(d), byHand: !users(d).includes(project.slug) })),
      unlinked: entries.filter((d) => d.zone && !users(d).length && !zoneNamed(d.name)?.project).map((d) => d.name),
      open: open ? {
        name: open.name, kept: kept(open), active: zone?.status === "active",
        nameServers: zone ? NAME_SERVERS : [],
        nameServersNow: zone?.status === "active" ? NAME_SERVERS : ["ns1.registrar.example", "ns2.registrar.example"],
      } : null,
    } satisfies ProjectDns)
  }
  const zone = name ? zoneNamed(name.toLowerCase()) : undefined
  if (method === "POST" && action === "move") {
    if (!zone) return refuse(404, "Domain not found.")
    const its = entries.filter((d) => d.name === zone.name).flatMap(users)
    if (zone.project ? zone.project !== project.slug : its.length > 0 && !its.includes(project.slug)) return refuse(409, "This domain belongs to another project.")
    zone.project = project.slug
    return { status: 204, body: null }
  }
  if (method === "DELETE" && name && !action) {
    if (zone?.project !== project.slug) return refuse(404, "Domain not found.")
    delete zone.project
    return { status: 204, body: null }
  }
  return null
}

/** `/domains` and `/dns`. `parts` is the address, cut at the slashes. */
export function domains(
  store: Store, method: string, parts: string[], query: (name: string) => string | null, data: object, now: Date,
): Answer {
  const [area, id, action] = parts
  if (area === "dns") {
    if (id === "zones") {
      const zone = store.zones.find((z) => z.id === action)
      return zone ? zoneCall(store, zone, method, parts.slice(3), data, now) : refuse(403, "Your team doesn't have this zone.")
    }
    const zone = store.zones.find((z) => z.id === query("zone"))
    return ok({
      providers: [zone?.broken ? { ...CLOUDFLARE, status: "degraded", detail: "Cloudflare request failed." } : CLOUDFLARE],
      selected_zone: zone?.id ?? "",
      zones: zone?.broken ? [] : store.zones.map(({ id, name }) => ({ id, name })),
      records: zone && !zone.broken ? zone.records.map((r) => ({ ...r, use: useOf(store, zone, r) })) : [],
    } satisfies DnsAnswer)
  }
  if (id === "overview") return ok(overview(store))
  if (id === "routing") return ok({ works: true, reason: "" } satisfies Routing)
  if (!id) {
    const under = query("under")
    return ok(store.addresses.filter((a) => !under || covers(under, a.hostname)).map(viewAddress))
  }
  const address = store.addresses.find((a) => a.id === id)
  if (!address) return refuse(404, "Domain not found.")
  if (method === "DELETE") {
    store.addresses = store.addresses.filter((a) => a !== address)
    return ok({ ok: true, message: `${address.hostname} is deleted.` })
  }
  return check(address)
}
