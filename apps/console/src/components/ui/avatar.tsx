import { cn } from "@/lib/cn"

/** "Sam Reed" is SR. */
export function initialsOf(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean)
  const letters = words.length > 1 ? [words[0], words[words.length - 1]] : words
  return letters.map((word) => [...word][0].toUpperCase()).join("") || "?"
}

/** The person's photo, or their initials. Only stands beside a name, so screen readers skip it. */
export function Avatar({ name, photo, className }: { name: string; photo?: string; className?: string }) {
  if (photo) {
    // The picture is in the address itself, so there is nothing to load or to make smaller.
    // eslint-disable-next-line @next/next/no-img-element
    return <img src={photo} alt="" className={cn("size-8 shrink-0 rounded-full object-cover", className)} />
  }
  return (
    <span
      aria-hidden="true"
      className={cn("grid size-8 shrink-0 place-items-center rounded-full bg-status-live-soft text-[12px] font-semibold text-status-live", className)}
    >
      {initialsOf(name)}
    </span>
  )
}
