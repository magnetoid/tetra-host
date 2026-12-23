import type { ComponentProps } from "react"

import { cn } from "@/lib/cn"

/*
 * Where there is no room for columns, such as on a phone, each row becomes a small block and the titles are only read
 * aloud. It goes by the room the table has, not by the screen. The roles are written out because a browser forgets them
 * when a table isn't laid out as one.
 */

export function Table({ label, columns, className, children, ...props }: ComponentProps<"table"> & { label: string; columns: string[] }) {
  return (
    <div className="@container min-w-0">
      <div className="rounded-2xl border border-border bg-card text-card-foreground">
        <table role="table" aria-label={label} className={cn("block w-full text-left @2xl:table", className)} {...props}>
          <thead role="rowgroup" className="sr-only @2xl:not-sr-only @2xl:table-header-group">
            <tr role="row">
              {columns.map((title) => (
                <th key={title} role="columnheader" scope="col" className="px-4 py-2.5 text-[13px] font-normal text-muted-foreground">
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody role="rowgroup" className="block divide-y divide-border @2xl:table-row-group @2xl:border-t @2xl:border-border">
            {children}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export function Row({ className, ...props }: ComponentProps<"tr">) {
  return <tr role="row" className={cn("flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 @2xl:table-row", className)} {...props} />
}

export function Cell({ className, ...props }: ComponentProps<"td">) {
  return <td role="cell" className={cn("min-w-0 wrap-anywhere @2xl:table-cell @2xl:px-4 @2xl:py-3", className)} {...props} />
}
