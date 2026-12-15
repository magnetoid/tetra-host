import type { Deployment } from "@/contract/projects"

export type BandBlock = { ids: string[]; startPct: number; widthPct: number; live: boolean }
export type Band = { blocks: BandBlock[]; failures: { id: string; atPct: number }[] }

export const BAND_DAYS = 30
const DAY = 24 * 60 * 60 * 1000
/** Narrower than this can't be told apart or clicked. */
const THIN = 1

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

  // First thin neighbours with each other, then what is still thin with the version before it.
  const runs: { block: BandBlock; thin: boolean }[] = []
  for (const block of blocks) {
    const thin = !block.live && block.widthPct < THIN
    const last = runs.at(-1)
    if (thin && last?.thin) last.block = join(last.block, block)
    else runs.push({ block, thin })
  }
  const joined: BandBlock[] = []
  for (const { block } of runs) {
    const last = joined.at(-1)
    if (!block.live && block.widthPct < THIN && last) joined[joined.length - 1] = join(last, block)
    else joined.push(block)
  }

  const failures = deployments
    .filter((d) => d.status === "error")
    .map((d) => ({ id: d.id, atPct: pct(new Date(d.createdAt).getTime()) }))
    .filter((f) => f.atPct >= 0)
    .sort((a, b) => a.atPct - b.atPct)
  return { blocks: joined, failures }
}
