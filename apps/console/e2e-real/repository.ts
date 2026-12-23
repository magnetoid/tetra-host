import { execFileSync } from "node:child_process"
import { mkdirSync, rmSync, writeFileSync } from "node:fs"
import path from "node:path"

/** A repository on this machine, which the backend reaches as https://git.example/acme/{name}. */
export function repository(name: string) {
  const folder = path.join(process.env.TETRA_TEST_FOLDER!, "git", "acme", name)
  const git = (...args: string[]) =>
    execFileSync("git", ["-C", folder, "-c", "user.name=Ada Lind", "-c", "user.email=ada@git.example", ...args])
  mkdirSync(folder, { recursive: true })
  git("init", "--quiet", "--initial-branch=main")
  return {
    address: `https://git.example/acme/${name}`,
    commit(message: string, { add = [], remove = [] }: { add?: string[]; remove?: string[] } = {}) {
      writeFileSync(path.join(folder, "Dockerfile"), "FROM scratch\n")
      writeFileSync(path.join(folder, "hello.txt"), `${message} is running\n`)
      for (const file of add) writeFileSync(path.join(folder, file), "")
      for (const file of remove) rmSync(path.join(folder, file))
      git("add", "--all")
      git("commit", "--quiet", "--message", message)
    },
  }
}
