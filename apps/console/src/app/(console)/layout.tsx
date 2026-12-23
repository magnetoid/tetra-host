import type { ReactNode } from "react"

import { Rail } from "@/components/shell/rail"
import { TeamClosed } from "@/components/shell/team-closed"
import { Toaster } from "@/components/ui/toaster"
import { getCapabilities } from "@/lib/capabilities"

export default async function ConsoleLayout({ children }: { children: ReactNode }) {
  const capabilities = await getCapabilities()
  const { team, person } = capabilities
  if (person.role !== "platform_admin" && team.status !== "active") {
    return <><TeamClosed team={team} person={person} /><Toaster /></>
  }
  return (
    <div className="min-h-screen wide:grid wide:grid-cols-[212px_minmax(0,1fr)]">
      <a
        href="#content"
        className="sr-only z-50 rounded-md bg-background px-3 py-2 focus:not-sr-only focus:fixed focus:top-3 focus:left-3"
      >
        Skip to content
      </a>
      <Rail capabilities={capabilities} />
      <main id="content" tabIndex={-1} className="min-w-0 outline-none">
        {children}
      </main>
      <Toaster />
    </div>
  )
}
