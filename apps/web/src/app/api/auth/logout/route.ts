import { cookies } from "next/headers"

import { SIGN_IN } from "@/lib/base-path"
import { SESSION_COOKIE_NAME } from "@/lib/env"
import { ADMIN_PROFILE_COOKIE } from "@/lib/session"

export async function POST() {
  const jar = await cookies()
  jar.delete(SESSION_COOKIE_NAME)
  jar.delete(ADMIN_PROFILE_COOKIE)
  // Without a host: behind a proxy this server only knows its internal one.
  return new Response(null, { status: 303, headers: { Location: SIGN_IN } })
}
