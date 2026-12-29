import { CRASHES } from "./problems"
import type { Store, StoredDeployment, StoredService } from "./store"

/** Each way that a service can be, besides those that its deployments bring. */
const WAYS: Partial<StoredService>[] = [
  { state: "stopped", wrong: CRASHES }, { state: "stopped", wrong: "Stands still since its backup" }, { wrong: "mailer stopped with an error" },
  { busy: "restoring" }, { state: "stopped", everRan: false }, { state: "stopped" }, { state: "unknown" }, {},
]

/** What is hard to show, for the browser tests: long names, a busy first hour, many DNS records, and a domain that fails. */
export function addHardCase(store: Store, now: Date): void {
  const model = store.projects.find((p) => p.slug === "field-notes")!
  const long = "customer-notifications-background-worker"
  const minutesAgo = (minutes: number, outcome: StoredDeployment["outcome"] = "ready"): StoredDeployment => ({
    ...model.deployments[0],
    id: `d${++store.counter}`,
    app: long,
    message: "x".repeat(140),
    author: "a".repeat(140),
    branch: "b".repeat(140),
    commit: `${minutes}`.padStart(9, "0"),
    startedAt: new Date(now.getTime() - minutes * 60_000),
    outcome,
    got: null,
  })
  store.projects.push({
    ...structuredClone(model),
    slug: "hard-case",
    name: "northlight_spring_campaign_2027_landing_page",
    services: [
      ...["web", long].map((name) => ({ ...model.services[0], id: name, name })),
      ...Array.from({ length: 90 }, (_, i) => ({
        ...model.services[0], id: `part-${i}`, name: `part-${i}`, detail: "App from a template", origin: "template" as const,
        ...WAYS[i],
      })),
      ...Array.from({ length: 10 }, (_, i) => ({
        ...model.services[0], id: `store-${i}`, name: `store-${i}`, kind: "database" as const, detail: "Postgres 17", origin: null,
        ...(i === 0 ? { busy: "starting" as const, state: "unknown" as const } : i === 1 && WAYS[0]),
      })),
    ],
    variables: {
      web: [
        ...Array.from({ length: 10 }, (_, i) => ({ key: `STORE_${i}_URL`, value: `\${{store-${i}.url}}`, secret: false })),
        { key: "WRITTEN_WITH_ANOTHER_SECRET", value: "", secret: true, lost: true },
      ],
    },
    mainApp: long,
    deployments: [
      ...[50, 35, 20].map((m) => minutesAgo(m)),
      ...[16, 13, 10, 7, 4].map((m) => minutesAgo(m, "build_error")),
    ],
    next: {},
  })
  const zone = { status: "active", settings: { ssl: "", always_use_https: "", development_mode: "", security_level: "", dnssec: "" } }
  store.zones.push(
    {
      ...zone, id: "z-many", name: "many-records.example", broken: false,
      records: Array.from({ length: 250 }, (_, i) => ({
        id: `many${i}`, type: i % 2 ? "TXT" : "A", name: `${i % 2 ? "t".repeat(60) : "host"}${i}.many-records.example`,
        content: i % 2 ? `${i}${"k".repeat(400)}` : "192.0.2.1", ttl: 1, proxied: i % 2 ? null : false, priority: null,
      })),
    },
    { ...zone, id: "z-broken", name: "unreadable.example", broken: true, records: [] },
  )
}
