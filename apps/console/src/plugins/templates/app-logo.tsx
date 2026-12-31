import { cn } from "@/lib/cn"

export function AppLogo({ app, large = false }: { app: { name: string; logo: string }; large?: boolean }) {
  const box = cn("grid shrink-0 place-items-center rounded-lg bg-muted font-semibold", large ? "size-12 text-xl" : "size-9")
  if (!app.logo) return <span aria-hidden className={box}>{app.name.slice(0, 1).toUpperCase()}</span>
  // It's decoration, so it has no text of its own.
  // eslint-disable-next-line @next/next/no-img-element
  return <img src={`/catalog/logos/${encodeURIComponent(app.logo)}`} alt="" loading="lazy" className={cn(box, "object-contain p-1")} />
}
