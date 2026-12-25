import type { Point } from "./map-arrange"

/** Where somebody chose "+ New service" on the ground of a map, until the new card is there. Client-only. */
type Spot = Point & { cards: string[]; at: number }

const LASTS = 30 * 60_000
const keyOf = (map: string) => `tetra-map-spot:${map}`

export function keepSpot(map: string, point: Point, cards: string[]): void {
  sessionStorage.setItem(keyOf(map), JSON.stringify({ ...point, cards, at: Date.now() } satisfies Spot))
}

/** The card that came since, with the spot it was meant for. Only once. */
export function takeSpot(map: string, cards: string[]): { card: string; point: Point } | null {
  const raw = sessionStorage.getItem(keyOf(map))
  if (!raw) return null
  const spot = JSON.parse(raw) as Spot
  const card = cards.find((id) => !spot.cards.includes(id))
  const old = Date.now() - spot.at > LASTS
  if (card || old) sessionStorage.removeItem(keyOf(map))
  return card && !old ? { card, point: { x: spot.x, y: spot.y } } : null
}
