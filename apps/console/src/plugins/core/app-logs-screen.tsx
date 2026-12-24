import type { AppScreenProps } from "../registry"
import { AppLog } from "./app-log"

/** What one app writes, as it writes it. */
export function AppLogsScreen({ project, app, searchParams }: AppScreenProps) {
  return <AppLog project={project} app={app} level={searchParams.level === "error" ? "error" : "all"} />
}
