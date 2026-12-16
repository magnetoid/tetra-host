import { redirect } from "next/navigation"

import { SignInForm } from "@/components/auth/sign-in-form"
import { usesSampleData } from "@/lib/api-server"
import { classicHref } from "@/lib/classic"
import { safeNext } from "@/lib/safe-next"

export default async function SignInPage({ searchParams }: { searchParams: Promise<{ next?: string | string[] }> }) {
  const { next } = await searchParams
  // The sample has one invented person and no passwords.
  if (usesSampleData()) redirect("/projects")
  // Single sign-on and new accounts are only there.
  const otherWays = classicHref("/auth/login")
  return (
    <main className="mx-auto max-w-[360px] px-4 pt-[18vh] pb-18">
      <title>Sign in | Tetra</title>
      <h1 className="mb-6 text-2xl leading-tight font-semibold tracking-[-0.015em]">Sign in</h1>
      <SignInForm next={safeNext(next)} />
      {otherWays && (
        <p className="mt-6">
          <a href={otherWays} className="text-link hover:underline">Other ways to sign in</a>
        </p>
      )}
    </main>
  )
}
