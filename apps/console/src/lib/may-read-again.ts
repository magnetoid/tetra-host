/** The build of the console that made this page. Read once, from the page itself: the first answer may already come from
 * the next build. */
const ours = typeof document === "undefined" ? undefined : document.documentElement.dataset.build

/** Somebody has typed something, or has a question open. */
const inUse = () =>
  document.querySelector("[role=dialog], [role=alertdialog]") !== null ||
  [...document.querySelectorAll<HTMLInputElement | HTMLTextAreaElement>("input, textarea")].some(
    (field) => !field.readOnly && !["hidden", "checkbox", "radio"].includes(field.type) && field.value !== "",
  )

/**
 * Whether a page may be read again by itself. When the console doesn't answer, Next would leave the page for the
 * browser's own error page, and when the backend doesn't, our error page would take the place of a good one. A new
 * build of the console loads the whole page, which waits until nothing would be lost.
 */
export async function mayReadAgain(): Promise<boolean> {
  if (!navigator.onLine) return false
  try {
    const answer = await fetch("/api/awake", { cache: "no-store", signal: AbortSignal.timeout(5000) })
    if (!answer.ok) return false
    const { build } = (await answer.json()) as { build: string }
    return build === ours || !inUse()
  } catch {
    return false
  }
}
