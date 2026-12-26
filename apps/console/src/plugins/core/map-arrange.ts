/** Where the cards of a project's map go. Without React, so that it can be tried with any number of them. */

export type Point = { x: number; y: number }
export type Box = Point & { id: string; width: number; height: number }
type Card = { id: string; height: number }
type Arrow = { source: string; target: string }

export const WIDTH = 260
export const GRID = 20
/** The least room between two cards. */
export const GAP = 40
const COLUMN = 380
const IN_COLUMN = 8

const up = (n: number) => Math.ceil(n / GRID) * GRID

/** What uses something is left of what it uses. For a map that nobody has arranged. */
export function arrange(cards: Card[], arrows: Arrow[]): Map<string, Point> {
  const ids = new Set(cards.map((c) => c.id))
  const known = arrows.filter((a) => a.source !== a.target && ids.has(a.source) && ids.has(a.target))
  const step = new Map(cards.map((c) => [c.id, 0]))
  // Each round moves cards on by one, so services that use each other can't keep this going.
  for (let round = 1; round < cards.length; round++) {
    let moved = false
    for (const { source, target } of known) {
      const next = step.get(source)! + 1
      if (next <= step.get(target)! || next >= cards.length) continue
      step.set(target, next)
      moved = true
    }
    if (!moved) break
  }
  const places = new Map<string, Point>()
  let column = 0
  for (const at of [...new Set(step.values())].sort((a, b) => a - b)) {
    const here = cards.filter((c) => step.get(c.id) === at)
    for (let first = 0; first < here.length; first += IN_COLUMN, column++) {
      let y = 0
      for (const { id, height } of here.slice(first, first + IN_COLUMN)) {
        places.set(id, { x: column * COLUMN, y })
        y = up(y + height + GAP)
      }
    }
  }
  return places
}

/** All cards in the order of reading. Saved ones stay, and a new one gets the nearest free spot by what it belongs to. */
export function place(cards: Card[], arrows: Arrow[], saved: Map<string, Point>): Box[] {
  const known = cards.filter((c) => saved.has(c.id))
  const box = ({ id, height }: Card, at: Point): Box => ({ id, x: at.x, y: at.y, width: WIDTH, height })
  if (known.length === 0) {
    const own = arrange(cards, arrows)
    return inOrder(cards.map((c) => box(c, own.get(c.id)!)))
  }
  const boxes = known.map((c) => box(c, saved.get(c.id)!))
  for (const card of cards.filter((c) => !saved.has(c.id))) {
    const others = new Set(arrows.flatMap((a) => (a.source === card.id ? [a.target] : a.target === card.id ? [a.source] : [])))
    const beside = boxes.find((b) => others.has(b.id)) ?? boxes.reduce((low, b) => (b.y + b.height > low.y + low.height ? b : low))
    boxes.push(box(card, freeSpot(boxes, card.height, { x: beside.x, y: beside.y + beside.height + GAP })))
  }
  return inOrder(boxes)
}

/** The free spot on the grid that is nearest to `wanted`, not above it. */
export function freeSpot(boxes: Box[], height: number, wanted: Point): Point {
  const start = { x: Math.round(wanted.x / GRID) * GRID, y: up(wanted.y) }
  const byX = [...boxes].sort((a, b) => a.x - b.x)
  // The nearest spot is as high as wanted, or right below the room around some card.
  const heights = [start.y, ...boxes.map((b) => up(b.y + b.height + GAP)).filter((y) => y > start.y)].sort((a, b) => a - b)
  let best = { x: start.x, y: heights[heights.length - 1] }
  for (const y of heights) {
    if (y >= best.y) break
    // Going right from there past every card in the way, and left.
    let [right, left] = [start.x, start.x]
    const near = byX.filter((b) => y < b.y + b.height + GAP && b.y < y + height + GAP)
    for (const b of near) if (right < b.x + b.width + GAP && b.x < right + WIDTH + GAP) right = up(b.x + b.width + GAP)
    for (const b of near.reverse()) if (left < b.x + b.width + GAP && b.x < left + WIDTH + GAP) left = Math.floor((b.x - GAP - WIDTH) / GRID) * GRID
    const x = right - start.x <= start.x - left ? right : left
    if (Math.abs(x - start.x) + y < Math.abs(best.x - start.x) + best.y) best = { x, y }
  }
  return best
}

/** The card an arrow key leads to. Straight ahead counts for more than near but aside. */
export function nearest(from: Box, boxes: Box[], way: "left" | "right" | "up" | "down"): Box | null {
  const level = way === "left" || way === "right"
  const sign = way === "right" || way === "down" ? 1 : -1
  let best: { box: Box; far: number } | null = null
  for (const box of boxes) {
    const [dx, dy] = [box.x + box.width / 2 - from.x - from.width / 2, box.y + box.height / 2 - from.y - from.height / 2]
    const [ahead, aside] = level ? [dx * sign, Math.abs(dy)] : [dy * sign, Math.abs(dx)]
    if (box.id === from.id || ahead <= 0 || (level ? ahead < GRID : aside > ahead * 4)) continue
    const far = ahead + aside * 2
    if (!best || far < best.far) best = { box, far }
  }
  return best?.box ?? null
}

type View = Point & { zoom: number }
const EDGE = 20

/** The nearest view that shows a whole card. Null when this one does. */
export function inSight(box: Box, view: View, size: { width: number; height: number }): View | null {
  const along = (at: number, long: number, moved: number, room: number) => {
    const [first, last] = [at * view.zoom + moved, (at + long) * view.zoom + moved]
    if (first < EDGE) return moved + EDGE - first
    return last > room - EDGE ? moved + Math.max(room - EDGE - last, EDGE - first) : moved
  }
  const [x, y] = [along(box.x, box.width, view.x, size.width), along(box.y, box.height, view.y, size.height)]
  return x === view.x && y === view.y ? null : { x, y, zoom: view.zoom }
}

const inOrder = (boxes: Box[]) => [...boxes].sort((a, b) => a.y - b.y || a.x - b.x)
