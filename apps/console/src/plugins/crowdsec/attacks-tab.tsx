import { ShieldCheck } from "lucide-react"
import Link from "next/link"
import { Suspense } from "react"

import { Button } from "@/components/ui/button"
import { Empty } from "@/components/ui/empty"
import { LinkMenu } from "@/components/ui/link-menu"
import { PeriodNav } from "@/components/ui/period-nav"
import { Loading, Skeleton } from "@/components/ui/skeleton"
import { Cell, Row, Table } from "@/components/ui/table"
import { number } from "@/components/ui/totals"
import { periodOf } from "@/contract/analytics"
import type { Attack, Attacks, FromAddress } from "@/contract/attacks"
import type { ProjectSummary } from "@/contract/projects"
import { api } from "@/lib/api-server"
import { countryName } from "@/lib/country"
import { ApiError } from "@/lib/errors"
import { formatDayTime } from "@/lib/format"

import type { MenuScreenProps } from "../registry"
import { AddressDialog } from "./address-dialog"
import { SearchAttacks } from "./search-attacks"
import { answerWord, attacksLink, attacksWord, MEANS, targetName } from "./words"

const requests = (count: number) => `${number.format(count)} ${count === 1 ? "request" : "requests"}`

/** Every attack, with one address in a window over the list: `?from=`. */
export async function AttacksTab({ searchParams }: MenuScreenProps) {
  const period = periodOf(searchParams.period)
  const { project, tried, search, page, from } = searchParams
  const chosen = { project, tried, search, period: period === "7d" ? undefined : period }
  const query = new URLSearchParams({ period })
  for (const [key, value] of Object.entries({ project, tried, search, page })) if (value) query.set(key, value)
  const [found, projects] = await Promise.all([
    api<Attacks>(`/console/security/attacks?${query}`), api<ProjectSummary[]>("/console/projects"),
  ])
  const narrowed = !!(project || tried || search)
  const here = { ...chosen, page }
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-4">
      <div className="flex flex-wrap items-center gap-2.5">
        <SearchAttacks key={search} chosen={{ ...chosen, search: undefined }} search={search ?? ""} />
        <LinkMenu label="Project" none={project} options={[
          { label: "All projects", href: attacksLink({ ...chosen, project: undefined }), current: !project },
          ...projects.map((p) => ({ label: p.name, href: attacksLink({ ...chosen, project: p.slug }), current: p.slug === project })),
        ]} />
        <LinkMenu label="What they tried" none={tried} options={[
          { label: "Everything they tried", href: attacksLink({ ...chosen, tried: undefined }), current: !tried },
          ...found.tried.map((name) => ({ label: name, href: attacksLink({ ...chosen, tried: name }), current: name === tried })),
        ]} />
        <div className="wide:ml-auto"><PeriodNav href={attacksLink({ ...chosen, period: undefined })} period={period} /></div>
      </div>
      <p role="status" className="text-muted-foreground">{attacksWord(found.total)}</p>
      {found.attacks.length === 0 ? (
        <Empty
          icon={ShieldCheck} title={narrowed ? "No attacks match" : "No attacks in this time"}
          action={narrowed && <Button asChild><Link href={attacksLink({ period: chosen.period })}>Show all</Link></Button>}
        />
      ) : (
        <Table label="Attacks" columns={["When", "From", "What they tried", "Aimed at"]}>
          {found.attacks.map((attack) => (
            <Row key={attack.id}>
              <Cell className="whitespace-nowrap text-muted-foreground">{formatDayTime(attack.at)}</Cell>
              <Cell>
                <Link href={attacksLink({ ...here, from: attack.address })} scroll={false} className="font-mono text-[13px] text-link hover:underline">{attack.address}</Link>
                <span className="block text-[13px] text-muted-foreground">{attack.country ? countryName(attack.country) : "Unknown country"}</span>
              </Cell>
              <Cell>{attack.tried}<span className="block text-[13px] text-muted-foreground">{requests(attack.requests)}</span></Cell>
              <Cell><Target attack={attack} /></Cell>
            </Row>
          ))}
        </Table>
      )}
      {found.pages > 1 && (
        <nav aria-label="Pages" className="flex items-center gap-3">
          {found.page > 1 && <Button asChild><Link href={attacksLink({ ...chosen, page: String(found.page - 1) })}>Newer</Link></Button>}
          <span className="text-muted-foreground tabular-nums">{`Page ${number.format(found.page)} of ${number.format(found.pages)}`}</span>
          {found.page < found.pages && <Button asChild><Link href={attacksLink({ ...chosen, page: String(found.page + 1) })}>Older</Link></Button>}
        </nav>
      )}
      {from && (
        <AddressDialog key={from} address={from} back={attacksLink(here)}>
          <Suspense fallback={<Loading className="gap-3"><Skeleton className="w-3/4" /><Skeleton className="w-1/2" /><Skeleton className="w-2/3" /></Loading>}>
            <OneAddress address={from} />
          </Suspense>
        </AddressDialog>
      )}
    </div>
  )
}

function Target({ attack: { target } }: { attack: Attack }) {
  const name = targetName(target)
  const note = [target.host, target.account].filter((text) => text && text !== name).join(", ")
  return (
    <>
      {target.project ? <Link href={`/projects/${target.project}/security`} className="text-link hover:underline">{name}</Link> : name}
      {note && <span className="block text-[13px] text-muted-foreground">{note}</span>}
    </>
  )
}

async function OneAddress({ address }: { address: string }) {
  let found: FromAddress
  try {
    found = await api<FromAddress>(`/console/security/attacks/from/${encodeURIComponent(address)}`)
  } catch (error) {
    if (error instanceof ApiError && (error.status === 404 || error.status === 400)) return <p className="text-muted-foreground">{error.message}</p>
    throw error
  }
  const { country, total, firstAt, lastAt, attacks } = found
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-5">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-6 gap-y-1.5 [&_dt]:text-muted-foreground">
        <dt>Country</dt><dd>{country ? countryName(country) : "Unknown"}</dd>
        <dt>Attacks</dt><dd>{number.format(total)}</dd>
        <dt>First seen</dt><dd>{formatDayTime(firstAt)}</dd>
        <dt>Last seen</dt><dd>{formatDayTime(lastAt)}</dd>
      </dl>
      <section aria-labelledby="what-it-did" className="min-w-0">
        <h3 id="what-it-did" className="mb-2 font-semibold">What it did</h3>
        {total > attacks.length && <p className="mb-2 text-[13px] text-muted-foreground">{`The last ${attacks.length}.`}</p>}
        <ul className="divide-y divide-border border-y border-border">
          {attacks.map((attack) => (
            <li key={attack.id} className="py-3">
              <p className="flex flex-wrap justify-between gap-x-4">
                <span className="font-medium">{attack.tried}</span>
                <span className="text-[13px] text-muted-foreground">{formatDayTime(attack.at)}</span>
              </p>
              {MEANS[attack.tried] && <p className="text-[13px] text-muted-foreground">{MEANS[attack.tried]}</p>}
              <div><Target attack={attack} /></div>
              {attack.asked.length > 0 && (
                <ul aria-label="What it asked for" className="mt-2 grid gap-0.5 font-mono text-[12px] text-muted-foreground">
                  {attack.asked.map(({ method, path, status }, i) => (
                    <li key={i} className="flex flex-wrap justify-between gap-x-4">
                      <span className="min-w-0 wrap-anywhere">{`${method} ${path}`.trim()}</span>
                      {status && <span className="font-sans">{answerWord(status) || status}</span>}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ul>
      </section>
      <p className="text-[13px] text-muted-foreground">This address isn{"'"}t blocked. Watching only.</p>
    </div>
  )
}
