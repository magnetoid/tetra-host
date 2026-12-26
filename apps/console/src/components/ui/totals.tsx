export const number = new Intl.NumberFormat("en-GB")

/** A few large numbers in a row, each under its name. */
export function Totals({ label, values }: { label: string; values: [name: string, value: string][] }) {
  return (
    <ul aria-label={label} className="grid grid-cols-2 gap-x-6 gap-y-5 sm:grid-cols-4">
      {values.map(([name, value]) => (
        <li key={name}>
          <div className="text-[13px] text-muted-foreground">{name}</div>
          <div className="text-2xl font-semibold tabular-nums tracking-[-0.015em]">{value}</div>
        </li>
      ))}
    </ul>
  )
}
