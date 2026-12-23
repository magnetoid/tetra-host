/** Whether the menu on the left shows only icons. A cookie, so that the server draws it right the first time. */
export const MENU_COOKIE = "tetra-menu"

export const isNarrow = (raw: string | undefined) => raw === "narrow"

/** Client-only. */
export function rememberMenu(narrow: boolean): void {
  document.cookie = `${MENU_COOKIE}=${narrow ? "narrow" : "wide"}; path=/; max-age=${60 * 60 * 24 * 365}; samesite=lax`
}
