import { redirect } from "next/navigation"

import { segmentOf } from "@/contract/plugins"
import { fitsApp, getCapabilities } from "@/lib/capabilities"
import { appLink, projectLink } from "@/lib/project-link"

import type { AppScreenProps, ProjectScreenProps } from "../registry"

/** Settings open at the part people come for. */
export function SettingsHome(): never {
  redirect("/settings/plugins")
}

export function ProjectSettingsHome({ project, app }: ProjectScreenProps): never {
  redirect(
    projectLink(project.slug, "settings/general", { env: project.environment.slug, app, mainApp: project.mainApp }),
  )
}

/** The first section that this app has. */
export async function AppSettingsHome({ project, service }: AppScreenProps): Promise<never> {
  const { items } = await getCapabilities()
  const first = items.app_settings.find((item) => fitsApp(item, service))
  redirect(appLink(project.slug, service.name, `settings/${first ? segmentOf(first) : "volumes"}`, { env: project.environment.slug }))
}
