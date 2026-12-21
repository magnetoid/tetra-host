import type { TwoFactor } from "@/contract/account"
import { api } from "@/lib/api-server"

import { PasswordForm } from "./password-form"
import { TwoFactorManager } from "./two-factor-manager"

export async function SecurityScreen() {
  const twoFactor = await api<TwoFactor>("/account/2fa")
  return (
    <div className="grid gap-10">
      <section aria-labelledby="password">
        <h2 id="password" className="mb-[18px] text-base font-semibold">Password</h2>
        <PasswordForm />
      </section>
      <section aria-labelledby="two-step">
        <h2 id="two-step" className="mb-1.5 text-base font-semibold">Two-step sign-in</h2>
        <p className="mb-[18px] max-w-[560px] text-muted-foreground">
          After your password, the panel asks for a code from an authenticator app on your phone.
        </p>
        <TwoFactorManager status={twoFactor} />
      </section>
    </div>
  )
}
