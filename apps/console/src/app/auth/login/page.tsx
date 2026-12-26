import Link from "next/link"
import { redirect } from "next/navigation"

import { AuthPage } from "@/components/auth/auth-page"
import { SignInForm } from "@/components/auth/sign-in-form"
import { SsoForm } from "@/components/auth/sso-form"
import { usesSampleData } from "@/lib/api-server"
import { safeNext } from "@/lib/safe-next"
import { somewhere, ssoProblemText } from "@/lib/sso"

type Props = { searchParams: Promise<{ next?: string | string[]; sso?: string | string[] }> }

export default async function SignInPage({ searchParams }: Props) {
  const { next, sso } = await searchParams
  // The sample has one invented person and no passwords.
  if (usesSampleData()) redirect("/projects")
  const problem = ssoProblemText(sso)
  return (
    <AuthPage title="Sign in">
      {problem && <p role="alert" className="mb-5 text-status-err">{problem}</p>}
      <SignInForm next={safeNext(next)} />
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
