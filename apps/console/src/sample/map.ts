import { MOST_PLACES, type CardPlace, type ProjectMapData } from "@/contract/map"
import type { Service } from "@/contract/projects"

import { ok, refuse, type Answer } from "./answer"
import { viewDeployment } from "./deployments"
import type { Store, StoredProject } from "./store"

const FAILED = { code: "Couldn't get the code", build: "Build failed", health: "Didn't start", live: "Couldn't go live" }
const CARD = /^(service|[a-z_]+\.[a-z_]+):.+$/

/** `services` are those that people see in this environment. */
export function projectMap(store: Store, project: StoredProject, env: string, services: Service[], now: Date): Answer {
  const preview = project.environments.find((e) => e.slug === env)?.kind === "preview"
  const shown = new Set(services.map((s) => `service:${s.id}`))
  return ok({
    problems: services.flatMap((s) => {
      const all = project.deployments.filter((d) => d.env === env && d.app === s.name)
      const newest = all.reduce<(typeof all)[number] | null>((a, b) => (a && a.startedAt >= b.startedAt ? a : b), null)
      if (s.kind !== "app" || !newest) return []
      const { id, status, steps } = viewDeployment(newest, all, now)
      const step = steps.find((one) => one.state === "failed")
      return status === "error" ? [{ service: s.id, what: step ? FAILED[step.name] : "Deployment failed", deployment: id }] : []
    }),
    data: services.flatMap((s) => {
      if (s.kind === "database") return [{ service: s.id, names: ["data"] }]
      return project.slug === "field-notes" ? [{ service: s.id, names: ["uploads"] }] : []
    }),
    dataNote: "",
    arrows: preview ? [] : services.filter((s) => s.kind === "app").flatMap((app) =>
      services.filter((s) => s.kind === "database").flatMap((database) => {
        const uses = (project.variables[app.name] ?? []).filter((v) => v.value.includes("${{" + database.name + "."))
        return uses.length ? [{ source: app.id, target: database.id, variables: uses.map((v) => v.key).sort() }] : []
      }),
    ),
    places: [...placesOf(store, project, env)]
      .map(([card, at]) => ({ card, ...at }))
      .filter((p) => !p.card.startsWith("service:") || shown.has(p.card))
      .sort((a, b) => (a.card < b.card ? -1 : 1)),
  } satisfies ProjectMapData)
}

export function savePlaces(store: Store, project: StoredProject, env: string, moved: CardPlace[], others: CardPlace[]): Answer {
  const good = ({ card, x, y }: CardPlace) =>
    CARD.test(card) && card.length <= 200 && [x, y].every((n) => Number.isInteger(n) && Math.abs(n) <= 100_000)
  const places = [...others.filter((o) => !placesOf(store, project, env).has(o.card)), ...moved]
  if (!places.every(good)) return refuse(422, "A place isn't right.")
  const saved = placesOf(store, project, env)
  if (new Set([...saved.keys(), ...places.map((p) => p.card)]).size > MOST_PLACES) {
    return refuse(422, `A map can keep the places of at most ${MOST_PLACES} cards.`)
  }
  for (const { card, x, y } of places) {
    const id = card.startsWith("service:") && card.slice("service:".length)
    if (!id || project.services.some((s) => s.id === id && s.env === env)) saved.set(card, { x, y })
  }
  return ok(null, 204)
}

export function forgetPlaces(store: Store, project: StoredProject, env: string): Answer {
  placesOf(store, project, env).clear()
  return ok(null, 204)
}

function placesOf(store: Store, project: StoredProject, env: string) {
  const key = `${project.slug}/${env}`
  if (!store.places.has(key)) store.places.set(key, new Map())
  return store.places.get(key)!
}
