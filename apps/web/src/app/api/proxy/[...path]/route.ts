import { cookies } from "next/headers"

import { proxyBackendRequest } from "@/lib/api"
import { SESSION_COOKIE_NAME } from "@/lib/env"
import { isSameOrigin, refuseOtherSites } from "@/lib/same-origin"
import { getSessionToken, sessionCookieOptions } from "@/lib/session"

type RouteContext = {
  params: Promise<{ path: string[] }>
}

async function handleProxy(request: Request, context: RouteContext) {
  if (request.method !== "GET" && !isSameOrigin(request)) return refuseOtherSites()
  const { path } = await context.params
  const token = await getSessionToken()
  const targetPath = path.join("/")
  const answer = await proxyBackendRequest(targetPath, request, token)
  return targetPath === "account/password" && answer.ok ? goOn(answer) : answer
}

/** A new password ends every sign-in. The one here goes on with a new token, which scripts never see. */
async function goOn(answer: Response): Promise<Response> {
  const { token, ...rest } = (await answer.json()) as { token?: string }
  if (token) (await cookies()).set(SESSION_COOKIE_NAME, token, sessionCookieOptions())
  return Response.json(rest)
}

export async function GET(request: Request, context: RouteContext) {
  return handleProxy(request, context)
}

export async function POST(request: Request, context: RouteContext) {
  return handleProxy(request, context)
}

export async function PUT(request: Request, context: RouteContext) {
  return handleProxy(request, context)
}

export async function PATCH(request: Request, context: RouteContext) {
  return handleProxy(request, context)
}

export async function DELETE(request: Request, context: RouteContext) {
  return handleProxy(request, context)
}
