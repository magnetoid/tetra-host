import Link from "next/link"
import { headers } from "next/headers"
import type { ReactNode } from "react"

import { AuthPage } from "@/components/auth/auth-page"
import { ConnectApp } from "@/components/connect/connect-app"
import { TeamClosed } from "@/components/shell/team-closed"
import { Toaster } from "@/components/ui/toaster"
import type { AiAppRequest } from "@/contract/ai-app-request"
import type { Capabilities } from "@/contract/plugins"
import { api } from "@/lib/api-server"
import { ApiError, isNotFound } from "@/lib/errors"
import { PATH_HEADER } from "@/lib/path-header"

/** Where AI apps send their person to let them in (OAuth's authorization endpoint). */
export default async function ConnectPage() {
  // As text, because an app that sends something twice is refused, and parsed parameters don't show that.
  const address = (await headers()).get(PATH_HEADER) ?? ""
  const query = address.includes("?") ? address.slice(address.indexOf("?") + 1) : ""
  const { team, person, plugins } = await api<Capabilities>("/meta/capabilities")
  if (person.role !== "platform_admin" && team.status !== "active") {
    return <><TeamClosed team={team} person={person} /><Toaster /></>
  }
  if (!plugins.includes("mcp")) return <CantConnect>AI apps are switched off for your team.</CantConnect>
  let asked: AiAppRequest
  try {
    asked = await api<AiAppRequest>(`/console/ai-apps/request?${query}`)
  } catch (error) {
    if (isNotFound(error)) return <CantConnect>{"AI apps can't sign in here yet. Connect them with a key, under AI apps in your account."}</CantConnect>
    if (error instanceof ApiError && error.status < 500) return <CantConnect>{error.message}</CantConnect>
    throw error
  }
  return <ConnectApp asked={asked} query={query} />
}

/** It isn't known who asks, so there is no way back to the app from here. */
function CantConnect({ children }: { children: ReactNode }) {
  return (
    <AuthPage title="This app can't connect">
      <p role="alert" className="mb-6 wrap-anywhere">{children}</p>
      <Link href="/projects" className="text-link hover:underline">Go to your projects</Link>
    </AuthPage>
  )
}
