/** Load another page from scratch, so that nothing of the previous session stays in memory. */
export function leaveFor(address: string): void {
  window.location.assign(address)
}

const ON_THIS_COMPUTER = new Set(["localhost", "127.0.0.1", "[::1]"])

/** The address to leave for, if a browser may go there: a website, a program on this computer, or a page of `here`. */
export function appAddress(address: string, here: string): string {
  const to = new URL(address, here)
  const page = to.protocol === "http:" || to.protocol === "https:"
  const local = page && ON_THIS_COMPUTER.has(to.hostname)
  if (to.protocol === "https:" || local || (page && to.origin === new URL(here).origin)) return to.href
  throw new Error("Not an address to leave for.")
}

/** Back to an AI app. Its address comes from outside, so it is checked once more: `javascript:` would run in this page. */
export function leaveForApp(address: string): void {
  leaveFor(appAddress(address, window.location.href))
}
