import { Card } from "@/components/project/card"
import { StatusDot } from "@/components/project/status-dot"
import { CopyButton } from "@/components/ui/copy-button"
import type { ErrorsCard as Errors } from "@/contract/errors"
import { getCapabilities, isLimited } from "@/lib/capabilities"
import { formatDay } from "@/lib/format"

import type { AppScreenProps } from "../registry"
import { ExplainError } from "./explain-error"

export async function ErrorsCard({ project, app }: AppScreenProps) {
  const env = project.environment?.slug
  const canExplain = !isLimited(await getCapabilities())
  return (
    <Card<Errors> title="Errors" project={project} segment="errors" app={app}>
      {({ count, note, dsn, issues }) => {
        if (note) return <p className="text-muted-foreground">{note}</p>
        return (
          <>
            <p>
              <StatusDot tone={count ? "error" : "ok"} className="mr-2" />
              {count ? `${count} seen since the last deployment` : "None since the last deployment"}
            </p>
            {issues.length > 0 ? (
              <ul aria-label="Newest crashes" className="mt-3 grid gap-2.5 [&>*]:min-w-0">
                {issues.map((issue) => (
                  <li key={issue.id} className="rounded-lg border border-border px-3.5 py-2.5">
                    <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-medium">{issue.title}</p>
                        <div className="truncate text-[13px] text-muted-foreground">
                          {[issue.culprit, `${issue.count} ${issue.count === 1 ? "time" : "times"}`,
                            issue.lastSeen && `last ${formatDay(issue.lastSeen)}`].filter(Boolean).join(", ")}
                        </div>
                      </div>
                      {canExplain && <ExplainError project={project.slug} env={env} app={app} issue={issue.id} />}
                    </div>
                  </li>
                ))}
              </ul>
            ) : (
              dsn && (
                <div className="mt-2">
                  <p className="text-[13px] text-muted-foreground">
                    {"None yet. To collect them, point your app's Sentry SDK at this address:"}
                  </p>
                  <div className="mt-1.5 flex items-center gap-2">
                    <code className="min-w-0 flex-1 truncate rounded-md bg-muted px-2.5 py-1.5 font-mono text-[12px]">{dsn}</code>
                    <CopyButton text={dsn} what="crash address" />
                  </div>
                </div>
              )
            )}
          </>
        )
      }}
    </Card>
  )
}
