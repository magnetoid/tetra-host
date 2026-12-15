import type { ReactNode } from "react"

import { Rail } from "@/components/shell/rail"
import { Toaster } from "@/components/ui/toaster"
import type { Capabilities } from "@/contract/plugins"
import { getCapabilities } from "@/lib/capabilities"
import { NotConnectedError } from "@/lib/errors"

export default async function ConsoleLayout({ children }: { children: ReactNode }) {
  let capabilities: Capabilities
  try {
    capabilities = await getCapabilities()
  } catch (error) {
    if (!(error instanceof NotConnectedError)) throw error
    return (
      <main className="p-8">
        <title>Not connected | Tetra</title>
        <h1 className="text-base font-medium">
          {error.message} Start it with TETRA_SAMPLE_DATA=1 to look around.
        </h1>
      </main>
    )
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
