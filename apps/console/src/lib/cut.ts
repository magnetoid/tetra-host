/** At most so many letters, for a text inside a sentence. It ends at a word where one ends nearby. */
export function cut(text: string, most: number): string {
  const letters = [...text]
  if (letters.length <= most) return text
  const start = letters.slice(0, most - 1).join("")
  const word = start.lastIndexOf(" ")
  return `${(word > start.length - 12 ? start.slice(0, word) : start).trimEnd()}…`
}
