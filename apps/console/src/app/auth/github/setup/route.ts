import { send } from "@/lib/api-server"
import { backAfter, backWith } from "@/lib/github"

const PAGE = "/admin/github"

/** Where GitHub sends a platform admin after it made the panel's app. */
export async function GET(request: Request): Promise<Response> {
  const query = new URL(request.url).searchParams
  const body = { code: query.get("code") ?? "", state: query.get("state") ?? "" }
  if (!body.code || !body.state) return backWith("cancelled", PAGE)
  try {
    await send("/admin/github/setup/finish", { method: "POST", body })
    return backWith("set-up", PAGE)
  } catch (error) {
    return backAfter(error, PAGE)
  }
}
