import type { ReactNode } from "react"

import type { ApiKey, Me, TwoFactor } from "@/contract/account"
import { api } from "@/lib/api-server"
import { getCapabilities } from "@/lib/capabilities"
import { formatExactTime } from "@/lib/format"
import { roleOf } from "@/lib/role-words"

import { ApiKeysManager } from "./api-keys-manager"
import { PasswordForm } from "./password-form"
import { PhotoPicker } from "./photo-picker"
import { ProfileForm } from "./profile-form"
import { TwoFactorManager } from "./two-factor-manager"

/** Everything about the signed-in person, on one page. */
export async function ProfileScreen() {
  const [me, twoFactor, keys, { team, person }] = await Promise.all([
    api<Me>("/auth/me"),
    api<TwoFactor>("/account/2fa"),
    api<ApiKey[]>("/account/tokens"),
    getCapabilities(),
  ])
  const facts = [
    ["Team", team.name],
    ["Role", roleOf(person.role)],
    ...(me.last_login_at ? [["Last sign-in", formatExactTime(me.last_login_at)]] : []),
  ]
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-10">
      <Part id="details" title="Your details">
        <div className="grid gap-6">
          <PhotoPicker name={me.full_name || me.email} photo={me.photo} />
          <dl className="flex flex-wrap gap-x-10 gap-y-3">
            {facts.map(([term, value]) => (
              <div key={term} className="min-w-0">
                <dt className="text-[13px] text-muted-foreground">{term}</dt>
                <dd className="truncate">{value}</dd>
              </div>
            ))}
          </dl>
          <ProfileForm name={me.full_name} email={me.email} />
        </div>
      </Part>
      <Part id="password" title="Password"><PasswordForm /></Part>
      <Part id="two-step" title="Two-step sign-in" about="After your password, the panel asks for a code from an authenticator app on your phone.">
        <TwoFactorManager status={twoFactor} />
      </Part>
      <Part id="api-keys" title="API keys" about="For the tetra command line, scripts and CI. A key can do what you can, or only look.">
        <ApiKeysManager keys={keys} />
      </Part>
    </div>
  )
}

function Part({ id, title, about, children }: { id: string; title: string; about?: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id} className="min-w-0">
      <h2 id={id} className="text-base font-semibold">{title}</h2>
      {about && <p className="mt-1.5 max-w-[560px] text-muted-foreground">{about}</p>}
      <div className="mt-[18px]">{children}</div>
    </section>
  )
}
