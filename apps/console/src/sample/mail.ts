import type { DomainMail } from "@/contract/domains"
import type { AppPassword, HeldMessage, MailAlias, Mailbox, MailRecordCheck, MailUsage, ProjectMail, ProjectMailDomain } from "@/contract/mail"

import { ok, refuse, type Answer } from "./answer"
import { mailBackups } from "./mail-backups"
import { reachOf } from "./reach"
import type { Store, StoredProject } from "./store"

/** The sample platform's mail server and the records its domains need, as the backend's settings would say. */
const HOST = "mail.northlight.example"
const SPF = "v=spf1 include:northlight.example -all"
const DMARC = "v=DMARC1; p=quarantine"
const dkim = (domain: string) => `v=DKIM1;k=rsa;p=SAMPLE-${domain}`
/** What a Pro plan allows. */
const PLAN = { mailboxes: 25, storage_mb: 25600 }
const MB = 1024 * 1024

const NOT_FOUND = "Mail domain not found."
const NOT_YOURS = "Add this domain under Domains first."
const TAKEN = "This domain already has mail set up."
const NOT_KEPT_HERE = "This domain's DNS isn't kept here. Add these records where it is."

export type SampleMail = {
  /** `project` is null for one that belongs to the team alone. */
  domains: { name: string; active: boolean; project: string | null }[]
  mailboxes: Mailbox[]
  aliases: MailAlias[]
  held: HeldMessage[]
  appPasswords: Record<string, AppPassword[]>
}

const mailbox = (username: string, name: string, quotaMb: number, usedPercent: number, messages: number): Mailbox => ({
  username, name, domain: username.split("@")[1], quota_bytes: quotaMb * MB,
  quota_used_bytes: Math.round((quotaMb * MB * usedPercent) / 100), percent_used: usedPercent, messages, active: true,
})

export const sampleMail = (now: Date): SampleMail => ({
  domains: [{ name: "harborcafe.example", active: true, project: null }, { name: "northlight.example", active: true, project: null }],
  mailboxes: [
    mailbox("hello@harborcafe.example", "Front desk", 3072, 18, 412),
    mailbox("ops@northlight.example", "Operations", 5120, 41, 2210),
    mailbox("press@northlight.example", "", 1024, 92, 1844),
    mailbox("sam@northlight.example", "Sam Reed", 3072, 23, 760),
  ],
  aliases: [
    { id: 1, address: "orders@harborcafe.example", goto: "hello@harborcafe.example", domain: "harborcafe.example", active: true },
    { id: 2, address: "info@northlight.example", goto: "ops@northlight.example", domain: "northlight.example", active: true },
    { id: 3, address: "team@northlight.example", goto: "ops@northlight.example,sam@northlight.example", domain: "northlight.example", active: true },
  ],
  held: [
    { id: 1, subject: "Your invoice is overdue", sender: "billing@unknown.example", rcpt: "ops@northlight.example", score: 11.2, created: Math.round(now.getTime() / 1000) - 3600 },
    { id: 2, subject: "Partnership offer", sender: "growth@unknown.example", rcpt: "press@northlight.example", score: 6.4, created: Math.round(now.getTime() / 1000) - 86400 },
  ],
  appPasswords: { "sam@northlight.example": [{ id: 1, name: "Phone", active: true }] },
})

/** What `/domains/overview` says about the mail of each domain. */
export const mailSummaries = (mail: SampleMail): DomainMail[] =>
  mail.domains.map(({ name, active }) => ({
    domain_name: name, active,
    mailboxes: mail.mailboxes.filter((m) => m.domain === name).length,
    aliases: mail.aliases.filter((a) => a.domain === name).length,
  }))

function usage(mail: SampleMail): MailUsage {
  return {
    mailboxes_used: mail.mailboxes.length, mailboxes_limit: PLAN.mailboxes,
    storage_mb_used: Math.round(mail.mailboxes.reduce((sum, m) => sum + m.quota_bytes, 0) / MB),
    storage_mb_limit: PLAN.storage_mb, unlimited: false,
  }
}

const gb = (mb: number) => `${Number((mb / 1024).toFixed(1))} GB`

/** A 402 when adding `mailboxes` and `storageMb` would go past the plan, as the backend refuses it. */
function overPlan(mail: SampleMail, mailboxes: number, storageMb: number): Answer | null {
  const now = usage(mail)
  if (mailboxes > 0 && now.mailboxes_used + mailboxes > now.mailboxes_limit) {
    return refuse(402, `Your plan allows ${now.mailboxes_limit} mailboxes and you have ${now.mailboxes_used}. Remove one, or ask for a larger plan.`)
  }
  if (storageMb > 0 && now.storage_mb_used + storageMb > now.storage_mb_limit) {
    return refuse(402, `Your plan allows ${gb(now.storage_mb_limit)} of mail and ${gb(now.storage_mb_used)} is given to mailboxes. Choose a smaller size, or ask for a larger plan.`)
  }
  return null
}

/** The domain that a project has through an address of its app: www.shop.example brings shop.example,
 *  and portal.shop.example only itself. */
export const brings = (hostname: string) => hostname.replace(/^www\./, "")

const zoneOf = (store: Store, domain: string) =>
  store.zones.filter((z) => domain === z.name || domain.endsWith(`.${z.name}`)).sort((a, b) => b.name.length - a.name.length)[0]

function wanted(domain: string): [string, string, string][] {
  return [["MX", domain, HOST], ["TXT", domain, SPF], ["TXT", `dkim._domainkey.${domain}`, dkim(domain)], ["TXT", `_dmarc.${domain}`, DMARC]]
}

function records(store: Store, domain: string): MailRecordCheck[] {
  const zone = zoneOf(store, domain)
  return wanted(domain).map(([type, name, value]) => {
    const tag = value.split(/[;\s]/)[0].toLowerCase()
    const found = (zone?.records ?? [])
      .filter((r) => r.type === type && r.name === name && (type === "MX" || r.content.toLowerCase().startsWith(tag)))
      .map((r) => r.content)
    // A second TXT record of its kind breaks both, as two SPF records do.
    const state = found.length === 0 ? "missing" : found.includes(value) && (type === "MX" || found.length === 1) ? "ok" : "different"
    return { type, name, wanted: value, found, state, unknown: false }
  })
}

const isTeams = (store: Store, domain: string) =>
  !!zoneOf(store, domain) || store.addresses.some((a) => a.hostname === domain && a.step !== "waiting")

export function mail(store: Store, method: string, parts: string[], query: (name: string) => string | null, data: Record<string, never>, now: Date): Answer {
  const m = store.mail
  const makePassword = () => `smpl-${(++store.counter).toString().padStart(4, "0")}-made-once`
  const backedUp = mailBackups(store, method, parts, data, now, ({ address, quota_bytes, bytes }) => {
    const { storage_mb_limit, storage_mb_used } = usage(m)
    const needs = Math.ceil((bytes * 1.1) / MB)
    const left = Math.max(storage_mb_limit - storage_mb_used, 0)
    if (m.aliases.some((a) => a.address === address)) {
      return refuse(409, "This address is an alias now. Delete the alias first, then bring the mailbox back.")
    }
    if (left < needs) {
      return refuse(409, `This mailbox needs ${needs} MB, and your plan has ${left} MB of mail left. Make room, or ask for a larger plan.`)
    }
    const quota = Math.min(Math.max(quota_bytes / MB, needs), left)
    const over = overPlan(m, 1, quota)
    if (over) return over
    m.mailboxes.push(mailbox(address, "", quota, 0, 0))
    const wished = Math.max(quota_bytes / MB, needs)
    const note = quota < wished ? `Its size is ${gb(quota)} now instead of ${gb(wished)}, as your plan has no more left.` : ""
    return { password: makePassword(), note }
  })
  if (backedUp) return backedUp
  const at = (pattern: string) => {
    const want = `${method} ${parts.join("/")}`.split("/")
    const given = pattern.split("/")
    return want.length === given.length && given.every((g, i) => g === "*" || g === want[i])
  }
  const hasDomain = (name: string) => m.domains.some((d) => d.name === name)
  const box = (username: string) => m.mailboxes.find((b) => b.username === username)

  if (at("GET mail")) {
    return ok({
      providers: [{ name: "Mailcow", status: "connected", detail: `${m.domains.length} domains` }],
      domains: mailSummaries(m).map((d) => ({ ...d, quota_bytes: 0 })),
      mailboxes: m.mailboxes,
    })
  }
  if (at("GET mail/usage")) return ok(usage(m))
  if (at("GET mail/domains/*/setup")) {
    const name = parts[2].toLowerCase()
    const reason = !isTeams(store, name) ? NOT_YOURS : hasDomain(name) ? TAKEN : ""
    return ok({ allowed: !reason, reason })
  }
  if (at("POST mail/domains")) {
    const name = String(data.domain ?? "").trim().toLowerCase()
    if (!isTeams(store, name)) return refuse(403, NOT_YOURS)
    if (hasDomain(name)) return refuse(409, TAKEN)
    const project = String(data.project ?? "") || null
    if (project && !store.projects.some((p) => p.slug === project)) return refuse(404, "Project not found.")
    m.domains.push({ name, active: true, project })
    return ok({ domain: name, dkim_name: `dkim._domainkey.${name}`, dkim_txt: dkim(name), relay_assigned: false, ...addMissing(store, name) })
  }
  if (at("GET mail/domains/*")) {
    const name = parts[2].toLowerCase()
    if (!hasDomain(name)) return refuse(404, NOT_FOUND)
    return ok({
      domain: name, active: true,
      mailboxes: m.mailboxes.filter((b) => b.domain === name),
      aliases: m.aliases.filter((a) => a.domain === name),
      records: records(store, name), usage: reachOf(store).everything ? usage(m) : null, webmail_url: "https://webmail.example",
      client_settings: { imap_host: HOST, imap_port: 993, smtp_host: HOST, smtp_ports: [465, 587] },
      last_backup_at: store.backups.mail.made.find((b) => b.held.some((h) => h.address.endsWith(`@${name}`)))?.created_at ?? null,
    })
  }
  if (at("DELETE mail/domains/*")) {
    const name = parts[2].toLowerCase()
    if (!hasDomain(name)) return refuse(404, NOT_FOUND)
    const left = m.mailboxes.filter((b) => b.domain === name).length
    if (left) {
      return refuse(409, `${name} still has ${left === 1 ? "1 mailbox. Delete it" : `${left} mailboxes. Delete them`} first, then stop its mail.`)
    }
    m.domains = m.domains.filter((d) => d.name !== name)
    m.aliases = m.aliases.filter((a) => a.domain !== name)
    return ok({ ok: true, message: `Mail domain ${name} deleted.` })
  }
  if (at("POST mail/domains/*/records")) {
    const name = parts[2].toLowerCase()
    if (!hasDomain(name)) return refuse(404, NOT_FOUND)
    if (!zoneOf(store, name)) return refuse(409, NOT_KEPT_HERE)
    return ok(addMissing(store, name))
  }
  if (at("POST mail/mailboxes")) {
    const domain = String(data.domain ?? "").toLowerCase()
    const username = `${String(data.local_part ?? "").trim().toLowerCase()}@${domain}`
    if (!hasDomain(domain)) return refuse(404, NOT_FOUND)
    if (box(username)) return refuse(409, "This address is taken.")
    const quota = Number(data.quota_mb ?? 3072)
    const over = overPlan(m, 1, quota)
    if (over) return over
    m.mailboxes.push(mailbox(username, String(data.name ?? ""), quota, 0, 0))
    const password = data.password ? "" : makePassword()
    return ok({ message: `Mailbox ${username} created.`, username, password })
  }
  if (at("PATCH mail/mailboxes/*")) {
    const found = box(parts[2])
    if (!found) return refuse(404, "Mailbox not found.")
    if (typeof data.password === "string" && data.password !== "" && (data.password as string).length < 8) return refuse(422, "Use at least 8 characters.")
    if (data.quota_mb !== undefined) {
      const over = overPlan(m, 0, Number(data.quota_mb) - found.quota_bytes / MB)
      if (over) return over
      found.quota_bytes = Number(data.quota_mb) * MB
      found.percent_used = Math.min(100, Math.round((found.quota_used_bytes / found.quota_bytes) * 100))
    }
    if (data.name !== undefined) found.name = data.name
    if (data.active !== undefined) found.active = data.active
    const password = data.password === "" ? makePassword() : ""
    return ok({ message: `Mailbox ${found.username} updated.`, username: found.username, password })
  }
  if (at("DELETE mail/mailboxes/*")) {
    if (!box(parts[2])) return refuse(404, "Mailbox not found.")
    m.mailboxes = m.mailboxes.filter((b) => b.username !== parts[2])
    return ok({ ok: true, message: `Mailbox ${parts[2]} deleted.` })
  }
  if (at("GET mail/mailboxes/*/app-passwords")) return box(parts[2]) ? ok(m.appPasswords[parts[2]] ?? []) : refuse(404, "Mailbox not found.")
  if (at("POST mail/mailboxes/*/app-passwords")) {
    if (!box(parts[2])) return refuse(404, "Mailbox not found.")
    const name = String(data.app_name ?? "App")
    ;(m.appPasswords[parts[2]] ??= []).push({ id: ++store.counter, name, active: true })
    return ok({ app_name: name, password: `smpl-${store.counter.toString().padStart(4, "0")}-app-once` })
  }
  if (at("DELETE mail/mailboxes/*/app-passwords/*")) {
    m.appPasswords[parts[2]] = (m.appPasswords[parts[2]] ?? []).filter((a) => a.id !== Number(parts[4]))
    return ok({ ok: true, message: "App password deleted." })
  }
  if (at("GET mail/aliases")) return ok(m.aliases)
  if (at("POST mail/aliases")) {
    const address = String(data.address ?? "").toLowerCase()
    const domain = address.split("@")[1] ?? ""
    if (!hasDomain(domain)) return refuse(404, NOT_FOUND)
    m.aliases.push({ id: ++store.counter, address, goto: String(data.goto ?? ""), domain, active: true })
    return ok({ ok: true, message: `Alias ${address} created.` })
  }
  if (at("DELETE mail/aliases/*")) {
    m.aliases = m.aliases.filter((a) => a.id !== Number(parts[2]))
    return ok({ ok: true, message: "Alias deleted." })
  }
  if (at("GET mail/quarantine")) {
    const domain = query("domain")
    return ok(m.held.filter((h) => !domain || h.rcpt.endsWith(`@${domain}`)))
  }
  if (at("POST mail/quarantine/actions") || at("POST mail/quarantine/delete")) {
    const ids = (data.ids ?? []) as number[]
    m.held = m.held.filter((h) => !ids.includes(h.id))
    return ok({ ok: true, message: `${ids.length} held.` })
  }
  return refuse(404, "Not found.")
}

/** `console/projects/{slug}/mail…`, or null for any other address. `rest` is what comes after `mail`. */
export function projectMail(store: Store, project: StoredProject, method: string, rest: string[]): Answer | null {
  const [name, action] = rest
  const { domains } = store.mail
  // All mail on the domains that the project's addresses bring is the project's by itself.
  const openingOf = (its: boolean) => [...new Set(store.addresses
    .filter((a) => (a.project === project.slug) === its && a.step !== "waiting")
    .map((a) => brings(a.hostname)))]
  const [opening, elsewhere] = [openingOf(true), openingOf(false)]
  const isOn = (domain: string, names: string[]) => names.some((n) => `.${domain}`.endsWith(`.${n}`))
  const opens = (domain: string) => isOn(domain, opening)
  const isAnothers = (d: SampleMail["domains"][number]) =>
    d.project ? d.project !== project.slug : isOn(d.name, elsewhere) && !opens(d.name)
  const view = (d: SampleMail["domains"][number], byHand: boolean): ProjectMailDomain => {
    const { mailboxes, aliases } = mailSummaries(store.mail).find((s) => s.domain_name === d.name)!
    return { name: d.name, active: d.active, mailboxes, aliases, keptHere: !!zoneOf(store, d.name), byHand }
  }
  if (method === "GET" && !name) {
    if (!reachOf(store).everything) {
      return ok({ domains: domains.filter((d) => d.project === project.slug).map((d) => view(d, false)), unlinked: [], canSetUp: [] } satisfies ProjectMail)
    }
    const here = (d: SampleMail["domains"][number]) => d.project === project.slug || (!d.project && opens(d.name))
    return ok({
      domains: domains.filter(here).map((d) => view(d, !opens(d.name))),
      unlinked: domains.filter((d) => !here(d) && !isAnothers(d)).map((d) => view(d, false)),
      canSetUp: opening.filter((n) => (zoneOf(store, n) || store.addresses.some((a) => a.hostname === n)) && !domains.some((d) => d.name === n)).sort(),
    } satisfies ProjectMail)
  }
  const domain = domains.find((d) => d.name === name?.toLowerCase())
  if (method === "POST" && action === "move") {
    if (!domain) return refuse(404, NOT_FOUND)
    if (isAnothers(domain)) return refuse(409, "This domain's mail belongs to another project.")
    domain.project = project.slug
    return ok(view(domain, true))
  }
  if (method === "DELETE" && name && !action) {
    if (domain?.project !== project.slug) return refuse(404, NOT_FOUND)
    domain.project = null
    return { status: 204, body: null }
  }
  return null
}

/** Adds the domain's missing mail records to its zone, as the backend does: a different one is left. */
function addMissing(store: Store, domain: string) {
  const zone = zoneOf(store, domain)
  if (!zone) {
    return { dns_zone: "", dns_records: wanted(domain).map(([type, name]) => ({ name, record_type: type, status: "skipped", detail: "No matching Cloudflare zone." })) }
  }
  const checks = records(store, domain)
  const elsewhere = checks.some((c) => c.type === "MX" && c.state === "different")
  const report = checks.map((check) => {
    if (check.state !== "missing") {
      return { name: check.name, record_type: check.type, status: "skipped", detail: check.state === "ok" ? "Already there." : "A different record is there. Change it where you keep this domain's DNS." }
    }
    if (elsewhere && !check.wanted.startsWith("v=DKIM1")) {
      return { name: check.name, record_type: check.type, status: "skipped", detail: "This domain's mail goes to another server, so this wasn't added." }
    }
    zone.records.push({
      id: `r${++store.counter + 100}`, type: check.type, name: check.name, content: check.wanted, ttl: 1, proxied: null,
      priority: check.type === "MX" ? 10 : null,
    })
    return { name: check.name, record_type: check.type, status: "created", detail: "" }
  })
  return { dns_zone: zone.name, dns_records: report }
}
