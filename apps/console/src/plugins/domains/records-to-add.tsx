import { CopyButton } from "@/components/ui/copy-button"
import type { Address } from "@/contract/domains"

import { isTop } from "./rules"

/** The records an address needs at whoever keeps its DNS. */
export function RecordsToAdd({ address }: { address: Address }) {
  const { hostname, txt_name, txt_value, cname_target, status } = address
  return (
    <div className="grid gap-3">
      {status === "pending" && (
        <RecordToAdd type="TXT" why="Proves that it's yours" name={txt_name} value={txt_value} of={hostname} />
      )}
      <RecordToAdd type="CNAME" why="Leads visitors here" name={hostname} value={cname_target} of={hostname} />
      {isTop(hostname) && (
        <p className="text-[13px] text-muted-foreground">
          If your DNS provider refuses a CNAME here, use its ALIAS or ANAME record.
        </p>
      )}
    </div>
  )
}

function RecordToAdd({ type, why, name, value, of }: { type: string; why: string; name: string; value: string; of: string }) {
  return (
    <div role="group" aria-label={`${type} record for ${of}`} className="rounded-lg border border-border px-3.5 py-3">
      <p className="mb-2"><span className="font-medium">{type} record.</span> <span className="text-muted-foreground">{why}.</span></p>
      <dl className="grid gap-2">
        {[["Name", name], ["Value", value]].map(([label, text]) => (
          <div key={label} className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <dt className="w-12 text-[13px] text-muted-foreground">{label}</dt>
            <dd className="min-w-0 flex-[1_1_180px] font-mono text-[13px] wrap-anywhere">{text}</dd>
            <dd><CopyButton text={text} what={`${label.toLowerCase()} of the ${type} record for ${of}`} /></dd>
          </div>
        ))}
      </dl>
    </div>
  )
}
