import type { Store, StoredDeployment } from "./store"

/** A project that is hard to show, for the browser tests: long names, and a busy first hour. */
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
  })
  store.projects.push({
    ...structuredClone(model),
    slug: "hard-case",
    name: "northlight_spring_campaign_2027_landing_page",
    services: ["web", long].map((name) => ({ ...model.services[0], id: name, name })),
    mainApp: long,
    deployments: [
      ...[50, 35, 20].map((m) => minutesAgo(m)),
      ...[16, 13, 10, 7, 4].map((m) => minutesAgo(m, "build_error")),
    ],
    next: {},
  })
}
