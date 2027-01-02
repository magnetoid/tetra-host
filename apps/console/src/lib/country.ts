const countries = new Intl.DisplayNames("en", { type: "region" })

/** Two letters that are no country's stay as they are. */
export function countryName(code: string): string {
  try {
    return countries.of(code) ?? code
  } catch {
    return code
  }
}
