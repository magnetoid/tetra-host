import { readFileSync } from "node:fs"
import path from "node:path"

/** The build that this server runs. A build in development has none. */
export const build = (() => {
  try {
    return readFileSync(path.join(process.cwd(), process.env.TETRA_NEXT_DIST_DIR || ".next", "BUILD_ID"), "utf8").trim()
  } catch {
    return ""
  }
})()
