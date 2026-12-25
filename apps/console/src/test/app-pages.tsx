import AppTabPage from "@/app/(console)/projects/[project]/apps/[app]/[tab]/page"
import AppSettingsPage from "@/app/(console)/projects/[project]/apps/[app]/settings/[section]/page"

type Asked = Record<string, string>

/** The page of an app at one of its tabs. `app` is "web" when it isn't given, as in most samples. */
export const appTab = (project: string, tab: string, { app = "web", ...search }: Asked = {}) =>
  AppTabPage({ params: Promise.resolve({ project, app, tab }), searchParams: Promise.resolve(search) })

export const appSettings = (project: string, section: string, { app = "web", ...search }: Asked = {}) =>
  AppSettingsPage({ params: Promise.resolve({ project, app, section }), searchParams: Promise.resolve(search) })
