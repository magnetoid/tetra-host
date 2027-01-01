import Link from "next/link"
import { redirect } from "next/navigation"

import { AuthPage } from "@/components/auth/auth-page"
import { SignInForm } from "@/components/auth/sign-in-form"
import { SsoForm } from "@/components/auth/sso-form"
import { Problem } from "@/components/ui/alert"
import type { SignInWays } from "@/contract/panel-mail"
import { askWithoutSession, usesSampleData } from "@/lib/api-server"
import { safeNext } from "@/lib/safe-next"
import { andThen, somewhere, ssoProblemText } from "@/lib/sso"

/** Whether the panel can mail a link for a new password. Without an answer the way isn't offered. */
async function canMailALink(): Promise<boolean> {
  try {
    const { status, body } = await askWithoutSession("/auth/ways")
    return status === 200 && (body as SignInWays | null)?.forgot === true
  } catch {
    return false
  }
}

type Props = { searchParams: Promise<{ next?: string | string[]; sso?: string | string[] }> }

export default async function SignInPage({ searchParams }: Props) {
  const { next, sso } = await searchParams
  // The sample has one invented person and no passwords.
  if (usesSampleData()) redirect("/projects")
  const problem = ssoProblemText(sso)
  const forgot = await canMailALink()
  return (
    <AuthPage title="Sign in">
      <Problem className="mb-5">{problem}</Problem>
      <SignInForm next={safeNext(next)} />
      {forgot && (
        <p className="mt-3"><Link href={andThen("/auth/forgot", somewhere(next))} className="text-link underline">Forgot your password?</Link></p>
      )}
      <div className="mt-3"><SsoForm next={somewhere(next)} /></div>
      <p className="mt-6">
        New here? <Link href="/auth/register" className="text-link underline">Create an account</Link>
      </p>
      <p className="mt-3 flex gap-4 text-[13px]">
        <Link href="/docs" className="text-link hover:underline">Docs</Link>
        <Link href="/status" className="text-link hover:underline">Status</Link>
      </p>
    </AuthPage>
  )
}
