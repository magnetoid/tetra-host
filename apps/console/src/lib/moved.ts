/** Screens of this console that got another address. What comes after the ? goes along by itself. */
const MOVED: Record<string, string> = {
  "/projects/:project/logs": "/projects/:project/activity",
  "/projects/:project/settings/storage": "/projects/:project/storage",
  "/account/security": "/account/profile",
  "/account/api-keys": "/account/profile",
}

/** People have bookmarks, and mails hold links. */
export function movedRedirects(): { source: string; destination: string; permanent: boolean }[] {
  return Object.entries(MOVED).map(([source, destination]) => ({ source, destination, permanent: false }))
}
