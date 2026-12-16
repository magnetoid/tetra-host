/** What a variable can be called. The backend asks for the same. */
export const VARIABLE_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/

/** Reads the lines of a .env file. `problem` names the first line that can't be read. */
export function parseVariables(text: string): { variables: { key: string; value: string }[]; problem: string | null } {
  const found = new Map<string, string>()
  const lines = text.replace(/\r\n?/g, "\n").split("\n")
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim()
    if (!line || line.startsWith("#")) continue
    const number = i + 1
    const refuse = (why: string) => ({ variables: [], problem: `Line ${number} ${why}` })
    const at = line.indexOf("=")
    const key = line.slice(0, at).replace(/^export\s+/, "").trim()
    if (at < 0) return refuse("has no = in it.")
    if (!VARIABLE_NAME.test(key)) return refuse("has a name that can't be used.")
    let value = line.slice(at + 1).trim()
    const quote = value[0]
    if (quote === '"' || quote === "'") {
      // A quoted value can go on over several lines, such as a key file.
      let rest = value.slice(1)
      let end = closing(rest, quote)
      while (end < 0 && i + 1 < lines.length) {
        rest += `\n${lines[++i]}`
        end = closing(rest, quote)
      }
      if (end < 0) return refuse(`starts with ${quote} but doesn't end with it.`)
      value = rest.slice(0, end)
      if (quote === '"') value = value.replace(/\\([nrt"\\$])/g, (_, c: string) => ({ n: "\n", r: "\r", t: "\t" })[c] ?? c)
    } else {
      value = value.replace(/(^|\s+)#.*$/, "")
    }
    found.set(key, value)
  }
  return { variables: [...found].map(([key, value]) => ({ key, value })), problem: null }
}

function closing(text: string, quote: string): number {
  for (let i = 0; i < text.length; i++) {
    if (quote === '"' && text[i] === "\\") i++
    else if (text[i] === quote) return i
  }
  return -1
}
