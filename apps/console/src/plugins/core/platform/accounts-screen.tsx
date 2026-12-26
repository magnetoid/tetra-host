import { Users } from "lucide-react"

import { Empty } from "@/components/ui/empty"
import type { AccountRow } from "@/contract/accounts"
import type { Plan } from "@/contract/usage"
import { allPages } from "@/lib/all-pages"
import type { SettingsScreenProps } from "@/plugins/registry"

import { AccountList } from "./account-list"
import { AccountPage } from "./account-page"
import { answerTo } from "./answer-to"
import { NewAccount } from "./new-account"

/** Every account on the platform, or the one in the address. */
export async function AccountsScreen({ rest }: SettingsScreenProps) {
  return rest ? <AccountPage slug={rest} /> : <All />
}

/** The backend puts first those that wait for a yes. */
async function All() {
  // Without plans, as when Usage is switched off, the rest still works.
  const [accounts, plans] = await Promise.all([allPages<AccountRow>("/admin/accounts"), answerTo<Plan[]>("/plans")])
  return (
    <section>
      <div className="mb-5 flex flex-wrap items-start justify-between gap-x-4 gap-y-3">
        <div>
          <h2 className="mb-1.5 text-base font-semibold">Accounts</h2>
          <p className="text-muted-foreground">Every account on this platform. Those that signed up themselves wait here until you approve them.</p>
        </div>
        <NewAccount plans={plans ?? []} />
      </div>
      {accounts.length === 0 ? (
        <Empty icon={Users} title="No accounts yet">An account appears here when somebody signs up, or when you make one.</Empty>
      ) : (
        <AccountList accounts={accounts} plans={plans ?? []} />
      )}
    </section>
  )
}
