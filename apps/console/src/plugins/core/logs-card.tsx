import Link from "next/link"

import { Card } from "@/components/project/card"
import { StatusDot } from "@/components/project/status-dot"
import type { LogsCard as Newest } from "@/contract/projects"
import { cn } from "@/lib/cn"
import { appRows } from "@/lib/log-lines"
import { appLink } from "@/lib/project-link"

import type { ProjectScreenProps } from "../registry"

/** The last few lines of the main app. The whole log is one click away. */
export async function LogsCard({ project }: ProjectScreenProps) {
  const logs = (level?: "error") => appLink(project.slug, project.mainApp ?? "", "logs", { env: project.environment.slug, level })
  return (
    <Card<Newest> title="Latest log lines" project={project} segment="logs" ofMainApp>
      {({ note, lines, errors, checked }) => {
        if (lines.length === 0) return <p className="text-muted-foreground">{note}</p>
        return (
          <>
            <p>
              <StatusDot tone={errors ? "error" : "ok"} className="mr-2" />
              {errors ? (
                <Link href={logs("error")} className="text-link underline">
                  {`${errors} ${errors === 1 ? "error" : "errors"}`}
                </Link>
              ) : "No errors"}
              {` in the newest ${checked === 1 ? "line" : `${checked} lines`}`}
            </p>
            <ol aria-label="Newest lines" className="mt-3 rounded-lg bg-code px-3 py-2.5 font-mono text-[12px] leading-[1.7] text-code-foreground">
              {appRows(lines).map((row) => (
                <li key={row.key} className="flex gap-2.5">
                  <span className="shrink-0 text-code-muted">{row.mark || "–"}</span>
                  <span
                    title={row.text}
                    className={cn("min-w-0 truncate whitespace-pre", row.level === "error" && "text-code-error", row.level === "warning" && "text-code-warn")}
                  >
                    {row.text}
                  </span>
                </li>
              ))}
            </ol>
            <div className="mt-3 flex flex-wrap items-baseline justify-between gap-2">
              <Link href={logs()} className="text-link hover:underline">See all logs</Link>
              <span className="text-[13px] text-muted-foreground">Times in UTC</span>
            </div>
          </>
        )
      }}
    </Card>
  )
}
