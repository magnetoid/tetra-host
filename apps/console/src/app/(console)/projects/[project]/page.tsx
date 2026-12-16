import { redirect } from "next/navigation"

import type { Search } from "@/components/project/project-frame"
import { projectLink } from "@/lib/project-link"

type Props = { params: Promise<{ project: string }>; searchParams: Promise<Search> }

export default async function ProjectHome({ params, searchParams }: Props) {
  const [{ project }, { env, app }] = await Promise.all([params, searchParams])
  redirect(projectLink(decodeURIComponent(project), "overview", { env: env?.toString(), app: app?.toString() }))
}
