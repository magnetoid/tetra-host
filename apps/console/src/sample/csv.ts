/** A table for a spreadsheet. No cell is taken for a formula. */
export function csv(rows: string[][]): string {
  const plain = (text: string) => (/^[=+\-@\t\r]/.test(text) ? `'${text}` : text)
  const cell = (text: string) => (/[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text)
  return rows.map((row) => `${row.map((text) => cell(plain(text))).join(",")}\r\n`).join("")
}
