import { cn } from "@/lib/cn"

/** "Sam Reed" is SR. */
export function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  const letters = words.length > 1 ? [words[0], words[words.length - 1]] : words
  return letters.map((word) => [...word][0].toUpperCase()).join("") || "?"
}

/** Only stands beside a name, so screen readers skip it. */
export function Avatar({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn("grid size-8 shrink-0 place-items-center rounded-full bg-status-live-soft text-[12px] font-semibold text-status-live", className)}
    >
      {initialsOf(name)}
    </span>
  )
}
