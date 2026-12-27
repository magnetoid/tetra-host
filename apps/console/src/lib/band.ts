import type { Deployment } from "@/contract/projects"

export type BandBlock = { ids: string[]; startPct: number; widthPct: number; live: boolean }
/** Deployments that failed at about the same time. */
export type BandFailure = { ids: string[]; atPct: number }
export type Band = { blocks: BandBlock[]; failures: BandFailure[] }

export const BAND_DAYS = 30
const DAY = 24 * 60 * 60 * 1000
/** Neighbours that are each narrower than this are shown as one. */
const THIN = 1
/** The narrowest block that is drawn, about 8 px on a phone, so that it can be clicked. */
const NARROWEST = 2.5
const MOST_BLOCKS = 100 / NARROWEST

export function bandStart(now: Date, days = BAND_DAYS): Date {
  return new Date(now.getTime() - days * DAY)
}

const join = (a: BandBlock, b: BandBlock): BandBlock => ({
  ...a,
  ids: [...a.ids, ...b.ids],
  widthPct: a.widthPct + b.widthPct,
})

/** Which version was live when. `deployments` are those of one app in one environment, in any order. */
export function buildBand(deployments: Deployment[], now: Date, days = BAND_DAYS): Band {
  const from = bandStart(now, days).getTime()
  const span = now.getTime() - from
  const pct = (time: number) => ((time - from) / span) * 100

  const versions = deployments
    .flatMap((d) => (d.liveAt ? [{ id: d.id, at: new Date(d.liveAt).getTime() }] : []))
    .sort((a, b) => a.at - b.at)
  const blocks = versions
    .map(({ id, at }, i) => {
      const startPct = Math.max(0, pct(at))
      const end = versions[i + 1]?.at ?? now.getTime()
      return { ids: [id], startPct, widthPct: pct(end) - startPct, live: i === versions.length - 1 }
    })
    .filter((b) => b.live || b.widthPct > 0)

  const joined: BandBlock[] = []
  let afterThin = false
  for (const block of blocks) {
    const thin = !block.live && block.widthPct < THIN
    if (thin && afterThin) joined.push(join(joined.pop()!, block))
    else joined.push(block)
    afterThin = thin
  }
  while (joined.length > MOST_BLOCKS) joinNarrowest(joined)

  const failures = deployments
    // One that failed only after it took over was live, and has a block.
    .filter((d) => d.status === "error" && !d.liveAt)
    .map((d) => ({ ids: [d.id], atPct: Math.min(pct(new Date(d.createdAt).getTime()), 100 - NARROWEST) }))
    .filter((f) => f.atPct >= 0)
    .sort((a, b) => a.atPct - b.atPct)
    .reduce<BandFailure[]>((groups, f) => {
      const last = groups.at(-1)
      if (last && f.atPct - last.atPct < NARROWEST) last.ids.push(...f.ids)
      else groups.push(f)
      return groups
    }, [])
  return { blocks: widen(joined), failures }
}

/** Join the two past neighbours that are narrowest together. */
function joinNarrowest(blocks: BandBlock[]): void {
  let at = 0
  const widthOf = (i: number) => blocks[i].widthPct + blocks[i + 1].widthPct
  for (let i = 1; i + 1 < blocks.length && !blocks[i + 1].live; i++) if (widthOf(i) < widthOf(at)) at = i
  blocks.splice(at, 2, join(blocks[at], blocks[at + 1]))
}

/** Give every block at least the narrowest width, taking the room from its neighbours. */
function widen(blocks: BandBlock[]): BandBlock[] {
  const starts = blocks.map((b) => b.startPct)
  for (let i = starts.length - 1, end = 100; i >= 0; i--) {
    starts[i] = Math.min(starts[i], end - NARROWEST)
    end = starts[i]
  }
  // That may have pushed the first ones out on the left.
  const fitted = starts.map((start, i) => Math.max(start, i * NARROWEST))
  return blocks.map((b, i) => ({ ...b, startPct: fitted[i], widthPct: (fitted[i + 1] ?? 100) - fitted[i] }))
}
