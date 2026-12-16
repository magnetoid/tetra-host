import { cn } from "@/lib/cn"

const TONES = {
  ok: "bg-status-ok",
  error: "bg-status-err",
  live: "bg-primary",
  off: "bg-muted-foreground/60",
}

/** Only supports the words beside it, so screen readers skip it. */
export function StatusDot({ tone, className }: { tone: keyof typeof TONES; className?: string }) {
  return <span aria-hidden="true" className={cn("inline-block size-2 shrink-0 rounded-full", TONES[tone], className)} />
}
