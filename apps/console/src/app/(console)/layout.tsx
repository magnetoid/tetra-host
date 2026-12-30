import { cookies } from "next/headers"
import type { ReactNode } from "react"

import { ShellFrame } from "@/components/shell/shell-frame"
import { TeamClosed } from "@/components/shell/team-closed"
import { Toaster } from "@/components/ui/toaster"
import { getCapabilities } from "@/lib/capabilities"
import { isNarrow, MENU_COOKIE } from "@/lib/menu-width"
import { iconFor } from "@/plugins/registry"

export default async function ConsoleLayout({ children, path }: { children: ReactNode; /** From `@path`. */ path?: ReactNode }) {
  const [capabilities, cookie] = await Promise.all([getCapabilities(), cookies()])
  const { team, person, items } = capabilities
  if (person.role !== "platform_admin" && team.status !== "active") {
    return <><TeamClosed team={team} person={person} /><Toaster /></>
  }
  const icons = Object.fromEntries([...items.menu, ...(person.role === "platform_admin" ? items.admin_sections : [])].map(({ id }) => {
    const Icon = iconFor(id)
    return [id, <Icon key={id} aria-hidden="true" />]
  }))
  return (
    <>
      <ShellFrame capabilities={capabilities} icons={icons} narrow={isNarrow(cookie.get(MENU_COOKIE)?.value)} path={path}>
        {children}
      </ShellFrame>
      <Toaster />
    </>
  )
}
