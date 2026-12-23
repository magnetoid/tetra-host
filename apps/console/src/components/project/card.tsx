import { unstable_rethrow } from "next/navigation"
import type { ReactNode } from "react"

import type { ProjectDetail } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import { NotBuiltError } from "@/lib/errors"

const frame = "border-b border-border pb-5 last:border-0"

/** One plugin's card on Overview. When its data can't be read, only this card says so. */
export async function Card<T>({
  title,
  project,
  segment,
  children,
}: {
  title: string
  project: ProjectDetail
  segment: string
  children: (data: T) => ReactNode
}) {
  let body: ReactNode
  try {
    const env = project.environment?.slug
    const query = env && env !== "production" ? `?${new URLSearchParams({ env })}` : ""
    body = children(await api<T>(`/console/projects/${encodeURIComponent(project.slug)}/cards/${segment}${query}`))
  } catch (error) {
    unstable_rethrow(error)
    if (error instanceof NotBuiltError) return null
    console.error(error)
    body = <p className="text-muted-foreground">{title} couldn't be loaded.</p>
  }
  return (
    <section className={frame}>
      <h3 className="mb-1.5 text-base font-semibold">{title}</h3>
      {body}
    </section>
  )
}

export function CardLoading({ title }: { title: string }) {
  return (
    <section className={frame}>
      <h3 className="mb-1.5 text-base font-semibold">{title}</h3>
      <Loading><Skeleton className="w-3/5" /><Skeleton className="w-2/5" /></Loading>
    </section>
  )
}
