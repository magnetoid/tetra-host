/** What the backend answers about domains, DNS and addresses. Field names as it sends them. */

/** Where one part of the answer comes from. "degraded" when it doesn't answer. */
export type Provider = { name: string; status: "connected" | "not_configured" | "degraded"; detail: string }

export type Zone = { id: string; status: string; paused: boolean }

export type DomainMail = { domain_name: string; mailboxes: number; aliases: number; active: boolean }

export type DomainHostname = {
  id: string
  hostname: string
  status: "pending" | "verified"
  stack: string
  service: { name: string; kind: string; project_slug: string; project_name: string; environment_slug: string } | null
}

/** One domain: its DNS zone, its mail and the addresses under it. */
export type DomainEntry = {
  name: string
  /** Null when its DNS is kept elsewhere, or when nobody can tell now. */
  zone: Zone | null
  mail: DomainMail[]
  hostnames: DomainHostname[]
}

/** Answer of `GET /domains/overview`. Mailcow is missing from the providers when Mail is off. */
export type DomainsOverview = { providers: Provider[]; domains: DomainEntry[] }

/** An address of an app. One entry of `GET /domains`. */
export type Address = {
  id: string
  /** The app it opens. */
  project: string
  hostname: string
  /** Only whether it was proven. See `state` for the rest. */
  status: "pending" | "verified"
  txt_name: string
  txt_value: string
  cname_target: string
  state: "waiting" | "connecting" | "live"
  /** Null when nobody can tell. */
  points_here: boolean | null
  certificate: "active" | "waiting" | "none" | "unknown"
  /** What is missing, in one sentence. Empty when nothing is. */
  reason: string
}

/** Answer of `GET /console/projects/{slug}/domains`. */
export type ProjectAddresses = {
  app: string | null
  addresses: Address[]
  /** The one it got from the panel. */
  automatic: string | null
  canAdd: boolean
  /** Why no domain can be added to this app. */
  note: string
}

/** Answer of `GET /domains/routing`. `works` is null when nobody can tell. */
export type Routing = { works: boolean | null; reason: string }

/** What a record is for. `path` is the page of this console that manages it, or "". */
export type DnsUse = { kind: "app" | "mail" | "proof"; label: string; path: string }

export type DnsRecord = {
  id: string
  type: string
  name: string
  content: string
  /** Seconds. 1 leaves it to Cloudflare. */
  ttl: number
  /** Null for types that can't go through Cloudflare. */
  proxied: boolean | null
  priority: number | null
  /** Null, or missing, for a record the panel knows nothing about. */
  use?: DnsUse | null
}

/** Answer of `GET /dns?zone=`. */
export type DnsAnswer = { providers: Provider[]; selected_zone: string; zones: { id: string; name: string }[]; records: DnsRecord[] }

/** Empty where the value couldn't be read. */
export type ZoneSettings = {
  ssl: string
  always_use_https: string
  development_mode: string
  security_level: string
  dnssec: string
}

export type ZoneTraffic = {
  points: { date: string; requests: number; uniques: number }[]
  totals: { requests: number; cached_requests: number; threats: number }
}

/** Where a domain's DNS is kept. `unknown` when nobody can tell now. */
export type DnsKept = "cloudflare" | "elsewhere" | "unknown"

/** Answer of `GET /console/projects/{slug}/dns`. `open` is the domain that was asked for, or the first. */
export type ProjectDns = {
  /** `byHand` when somebody put it into the project, and no app or mail of the project uses it. */
  domains: { name: string; kept: DnsKept; byHand: boolean }[]
  /** Domains whose DNS is kept in the panel and that no project uses. */
  unlinked: string[]
  open: {
    name: string
    kept: DnsKept
    active: boolean
    /** Those to set where the domain was bought. */
    nameServers: string[]
    /** What the internet has. Null when DNS didn't answer. */
    nameServersNow: string[] | null
  } | null
}

/** One of Cloudflare's accounts that the panel's token can see, and that has a domain. */
export type CloudflareAccount = {
  id: string
  name: string
  domains: number
  /** Of those: somebody has it, or an app's address or a mail domain is in it. They stay when it is off.
   * Null: the mail server doesn't answer, so it can't be told. */
  in_use: number | null
  on: boolean
}

/** `GET /admin/cloudflare/accounts`, and what `PUT /admin/cloudflare/accounts/{id}` answers. */
export type CloudflareAccounts = { configured: boolean; accounts: CloudflareAccount[] }
