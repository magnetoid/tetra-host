/** The same curve as `--ease-out` in globals.css: quick to start, soft to land. */
export const EASE_OUT = "cubic-bezier(0.16, 1, 0.3, 1)"

/** True where nothing should move: the person asked their system for less motion, or the browser can't animate. */
export function motionOff(): boolean {
  if (typeof Element === "undefined" || typeof Element.prototype.animate !== "function") return true
  return typeof matchMedia !== "function" || matchMedia("(prefers-reduced-motion: reduce)").matches
}

/** Plays keyframes once. Styles in CSS follow the rule in globals.css by themselves; what scripts move asks here. */
export function play(element: Element | null, keyframes: Keyframe[], ms: number): Animation | undefined {
  if (!element || motionOff()) return undefined
  return element.animate(keyframes, { duration: ms, easing: EASE_OUT })
}

const NUMBER = /\d[\d,]*(\.\d+)?/

/** `text` with its first number at `share` (0 to 1) of what it says, written the same way. */
export function countTo(text: string, share: number): string {
  const found = NUMBER.exec(text)
  if (!found) return text
  const decimals = found[1] ? found[1].length - 1 : 0
  const now = Number(found[0].replaceAll(",", "")) * Math.min(1, Math.max(0, share))
  const written = now.toLocaleString("en-US", {
    minimumFractionDigits: decimals, maximumFractionDigits: decimals, useGrouping: found[0].includes(","),
  })
  return text.slice(0, found.index) + written + text.slice(found.index + found[0].length)
}
