/** Which build of the console this page came from, as far as it was told. */
let ours: string | undefined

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
    ours ??= build
    return build === ours || !inUse()
  } catch {
    return false
  }
}
