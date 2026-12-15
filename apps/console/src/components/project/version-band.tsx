"use client"

import type { CSSProperties } from "react"

import type { Deployment } from "@/contract/projects"
import { buildBand, type BandBlock } from "@/lib/band"
import { cn } from "@/lib/cn"
import { formatDay, versionName } from "@/lib/format"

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

  const styleOf = (block: BandBlock): CSSProperties =>
    block.live
      ? { right: 0, width: `${block.widthPct}%`, minWidth: 6 }
      : { left: `${block.startPct}%`, width: `calc(${block.widthPct}% - 2px)`, minWidth: 4 }
  const colour = (block: BandBlock) => (block.live ? "bg-primary" : "bg-muted-foreground/65")

  if (size === "small") {
    return (
      <div aria-hidden="true" className="relative h-3.5">
        {blocks.map((b) => (
          <span key={b.ids[0]} style={styleOf(b)} className={cn("absolute inset-y-0 rounded-sm", b.live ? "bg-primary" : "bg-muted-foreground/35")} />
        ))}
        {failures.map((f) => (
          <span key={f.id} style={{ left: `min(${f.atPct}%, 100% - 4px)` }} className="absolute -inset-y-1 w-1 rounded-sm bg-status-err" />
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
            colour(b),
          )}
        />
      ))}
      {/* Failures stick out on top and leave the version below them clickable. */}
      {failures.map((f) => {
        const d = byId.get(f.id)!
        return (
          <button
            key={f.id}
            type="button"
            aria-label={`${versionName(d)}, failed on ${formatDay(d.createdAt)}`}
            aria-pressed={selected === f.id}
            style={{ left: `min(${f.atPct}%, 100% - 8px)` }}
            onClick={() => onSelect?.([f.id])}
            className="absolute -top-3 z-10 h-7 w-2 cursor-pointer rounded-sm border border-background bg-status-err aria-pressed:z-20 aria-pressed:outline-2 aria-pressed:outline-foreground"
          />
        )
      })}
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
