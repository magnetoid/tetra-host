/** How a trip to GitHub ended, by the code in the address. The text itself is never taken from there. */
const NEWS = {
  "set-up": ["ok", "GitHub is set up. Teams can connect now."],
  connected: ["ok", "GitHub is connected."],
  cancelled: ["warn", "Nothing was changed: you came back from GitHub without finishing."],
  asked: ["info", "An owner of that account at GitHub has to agree first. When they have, connect again."],
  nothing: ["warn", "GitHub gave the panel no repository that you administer. Choose some there, or ask somebody who administers them to connect."],
  expired: ["error", "The trip to GitHub took too long, or was started in another sign-in. Start again."],
  "not-allowed": ["error", "You can't do this with your role."],
  away: ["error", "GitHub or the server didn't answer. Try again."],
  failed: ["error", "GitHub and the panel couldn't finish this. Try again."],
} as const
export type GitHubNews = keyof typeof NEWS

export function newsFromGitHub(code: string | null): { tone: "ok" | "info" | "warn" | "error"; text: string } | null {
  if (!code || !Object.hasOwn(NEWS, code)) return null
  const [tone, text] = NEWS[code as GitHubNews]
  return { tone, text }
}
