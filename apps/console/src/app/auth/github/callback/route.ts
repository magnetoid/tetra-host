import type { GitHubConnected } from "@/contract/github"
import { send } from "@/lib/api-server"
import { backAfter, backWith } from "@/lib/github"
import { goTo } from "@/lib/sso"

const PAGE = "/settings/github"

/** Where GitHub sends people back to. The backend knows which trip it was, and whether it is theirs. */
export async function GET(request: Request): Promise<Response> {
  const query = new URL(request.url).searchParams
  const body = { code: query.get("code") ?? "", state: query.get("state") ?? "" }
  if (query.get("setup_action") === "request") return backWith("asked", PAGE)
  if (!body.code || !body.state) return backWith("cancelled", PAGE)
  try {
    const { backTo, install, nothing } = await send<GitHubConnected>("/github/connect/finish", { method: "POST", body })
    if (install) return install.startsWith("https://github.com/") ? goTo(install) : backWith("failed", PAGE)
    return backWith(nothing ? "nothing" : "connected", backTo.length > 1 ? backTo : PAGE)
  } catch (error) {
    return backAfter(error, PAGE)
  }
}
