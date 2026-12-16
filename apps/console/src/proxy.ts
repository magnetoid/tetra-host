import { NextResponse, type NextRequest } from "next/server"

import { PATH_HEADER } from "@/lib/path-header"

/** Server components can't read the address of the page, and the way back from the sign-in needs it. */
export function proxy(request: NextRequest) {
  const address = new URL(request.url)
  address.searchParams.delete("_rsc")
  const headers = new Headers(request.headers)
  headers.set(PATH_HEADER, address.pathname + address.search)
  return NextResponse.next({ request: { headers } })
}

export const config = { matcher: ["/((?!api/|_next/|favicon).*)"] }
