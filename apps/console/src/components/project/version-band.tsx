"use client"

import type { CSSProperties } from "react"

import type { Deployment } from "@/contract/projects"
import { buildBand, type BandBlock, type BandFailure } from "@/lib/band"
import { cn } from "@/lib/cn"
import { formatDay, versionName } from "@/lib/format"

/** The live version grows in from the right edge, which is now. */
const GROWS = "origin-right animate-grow-x"

/** The last 30 days: each block is a version, as wide as the time it was live. */
export function VersionBand({
  deployments,
  now,
  size,
  selected,
  onSelect,
}: {
  deployments: Deployment[]
  now: Date
  size: "small" | "large"
  /** Id of the chosen version or failure. */
  selected?: string
  onSelect?: (ids: string[]) => void
}) {
  const { blocks, failures } = buildBand(deployments, now)
  const byId = new Map(deployments.map((d) => [d.id, d]))

  function nameOf(block: BandBlock, next: BandBlock | undefined): string {
    const first = byId.get(block.ids[0])!
    const start = formatDay(first.liveAt!)
    if (block.live) return `${versionName(first)}, live since ${start}`
    const end = formatDay(byId.get(next!.ids[0])!.liveAt!)
    if (block.ids.length === 1) return `${versionName(first)}, live from ${start} to ${end}`
    return `${block.ids.length} versions, ${start === end ? start : `${start} to ${end}`}`
  }

  function nameOfFailure({ ids }: BandFailure): string {
    const days = [...new Set(ids.map((id) => formatDay(byId.get(id)!.createdAt)))]
    const when = days.length === 1 ? `on ${days[0]}` : `from ${days[0]} to ${days.at(-1)}`
    return `${ids.length === 1 ? versionName(byId.get(ids[0])!) : `${ids.length} deployments`}, failed ${when}`
  }

  const styleOf = (block: BandBlock): CSSProperties =>
    block.live
      ? { right: 0, width: `${block.widthPct}%` }
      : { left: `${block.startPct}%`, width: `calc(${block.widthPct}% - 2px)` }

  if (size === "small") {
    return (
      <div aria-hidden="true" className="relative h-3.5">
        {blocks.map((b) => (
          <span key={b.ids[0]} style={styleOf(b)} className={cn("absolute inset-y-0 rounded-sm", b.live ? `bg-primary ${GROWS}` : "bg-past-quiet")} />
        ))}
        {failures.map((f) => (
          <span key={f.ids[0]} style={{ left: `${f.atPct}%` }} className="absolute -inset-y-1 w-1 rounded-sm bg-status-err" />
        ))}
      </div>
    )
  }
  return (
    <div role="group" aria-label="Versions in the last 30 days" className="relative mt-3 h-11">
      {blocks.map((b, i) => (
        <button
          key={b.ids[0]}
          type="button"
          aria-label={nameOf(b, blocks[i + 1])}
          aria-pressed={selected !== undefined && b.ids.includes(selected)}
          style={styleOf(b)}
          onClick={() => onSelect?.(b.ids)}
          className={cn(
            "absolute inset-y-0 cursor-pointer rounded-sm hover:opacity-85 focus-visible:z-10 aria-pressed:z-10 aria-pressed:outline-2 aria-pressed:outline-offset-2 aria-pressed:outline-foreground",
            b.live ? `bg-primary ${GROWS}` : "bg-past",
          )}
        />
      ))}
      {/* Failures stick out on top and leave the version below them clickable. */}
      {failures.map((f) => (
        <button
          key={f.ids[0]}
          type="button"
          aria-label={nameOfFailure(f)}
          aria-pressed={selected !== undefined && f.ids.includes(selected)}
          style={{ left: `${f.atPct}%` }}
          onClick={() => onSelect?.(f.ids)}
          className="absolute -top-3 z-10 h-7 w-2 cursor-pointer rounded-sm border border-background bg-status-err aria-pressed:z-20 aria-pressed:outline-2 aria-pressed:outline-foreground"
        />
      ))}
    </div>
  )
}

/** The dates under a band. */
export function BandDates({ from }: { from: Date }) {
  return (
    <div className="flex justify-between text-[13px] text-muted-foreground">
      <span>{formatDay(from)}</span>
      <span>Today</span>
    </div>
  )
}
