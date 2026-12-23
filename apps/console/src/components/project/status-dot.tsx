import { cn } from "@/lib/cn"

const TONES = {
  ok: "bg-status-ok",
  error: "bg-status-err",
  live: "bg-primary",
  off: "bg-muted-foreground/60",
}

/** Only supports the words beside it, so screen readers skip it. `busy` sends out rings while something is under way. */
export function StatusDot({ tone, busy = false, className }: { tone: keyof typeof TONES; busy?: boolean; className?: string }) {
  return (
    <span
      aria-hidden="true"
      data-busy={busy || undefined}
      className={cn(
        "inline-block size-2 shrink-0 rounded-full",
        TONES[tone],
        busy && "relative after:absolute after:inset-0 after:animate-ping-soft after:rounded-full after:bg-inherit",
        className,
      )}
    />
  )
}
