import { redirect } from "next/navigation"

import { projectLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

/** Settings open at the part people come for. */
export function SettingsHome(): never {
  redirect("/settings/plugins")
}

export function ProjectSettingsHome({ project, app }: ProjectScreenProps): never {
  redirect(
    projectLink(project.slug, "settings/general", { env: project.environment.slug, app, mainApp: project.mainApp }),
  )
}
