import Link from "next/link"

import { AuthPage } from "@/components/auth/auth-page"
import { NewAccountForm } from "@/components/auth/new-account-form"
import { Button } from "@/components/ui/button"
import type { InvitePreview } from "@/contract/team"
import { askWithoutSession } from "@/lib/api-server"
import { ApiError } from "@/lib/errors"

const AS: Record<string, string> = { owner: "an owner", admin: "an admin" }

type Props = { searchParams: Promise<{ token?: string | string[] }> }

/** The invitation behind a link, or null when it was used, cancelled or is too old. */
async function find(token: unknown): Promise<InvitePreview | null> {
  if (typeof token !== "string" || !token) return null
  const { status, body } = await askWithoutSession(`/auth/invite?token=${encodeURIComponent(token)}`)
  if (status === 404) return null
  if (status >= 400) throw new ApiError(status, body)
  return body as InvitePreview
}

export default async function AcceptInvitePage({ searchParams }: Props) {
  const { token } = await searchParams
  const invite = await find(token)
  if (!invite) {
    return (
      <AuthPage title="This invitation can't be used">
        <p className="mb-6">
          It may have been used already, been cancelled, or be too old. Ask the person who invited you for a new link.
        </p>
        <Button asChild><Link href="/auth/login">Go to sign in</Link></Button>
      </AuthPage>
    )
  }
  return (
    <AuthPage title={`Join ${invite.tenant_name || "the team"}`}>
      <p className="mb-6 text-muted-foreground">
        {`You are invited as ${AS[invite.role] ?? "a member"}. Choose your name and a password.`}
      </p>
      <NewAccountForm
        address="/api/session/invite"
        button="Join the team"
        more={{ token: token as string }}
        fields={[
          { name: "email", label: "Email", type: "email", autoComplete: "username", value: invite.email },
          { name: "full_name", label: "Your name", autoComplete: "name" },
          { name: "password", label: "Password", type: "password", autoComplete: "new-password", help: "At least 10 characters." },
        ]}
      />
    </AuthPage>
  )
}
