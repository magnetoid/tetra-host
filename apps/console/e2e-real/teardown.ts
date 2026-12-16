import { rmSync } from "node:fs"

export default function teardown() {
  rmSync(process.env.TETRA_TEST_FOLDER!, { recursive: true, force: true })
}
