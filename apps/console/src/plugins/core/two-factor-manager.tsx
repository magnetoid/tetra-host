"use client"

import { useRouter } from "next/navigation"
import { useId, useState, type FormEvent } from "react"
import { toast } from "sonner"

import { Button } from "@/components/ui/button"
import { CopyButton } from "@/components/ui/copy-button"
import { Input } from "@/components/ui/input"
import { ShownOnce } from "@/components/ui/shown-once"
import type { BackupCodes, TwoFactor, TwoFactorSetup } from "@/contract/account"
import { api, reasonOf } from "@/lib/api-client"

/** Off, then a secret for the app and a code to prove it works, then on with backup codes. */
export function TwoFactorManager({ status }: { status: TwoFactor }) {
  const router = useRouter()
  const id = useId()
  const [setup, setSetup] = useState<TwoFactorSetup | null>(null)
  const [code, setCode] = useState("")
  const [password, setPassword] = useState("")
  const [turningOff, setTurningOff] = useState(false)
  const [codes, setCodes] = useState<string[] | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)

  async function run(work: () => Promise<void>) {
    if (busy) return
    setBusy(true)
    setProblem(null)
    try {
      await work()
    } catch (error) {
      setProblem(reasonOf(error))
    } finally {
      setBusy(false)
    }
  }

  const start = () => run(async () => setSetup(await api<TwoFactorSetup>("/account/2fa/setup", { method: "POST" })))
  const confirm = (event: FormEvent) => {
    event.preventDefault()
    return run(async () => {
      const made = await api<BackupCodes>("/account/2fa/enable", { method: "POST", body: { code: code.trim() } })
      setSetup(null)
      setCode("")
      setCodes(made.backup_codes)
    })
  }
  const turnOff = (event: FormEvent) => {
    event.preventDefault()
    return run(async () => {
      await api("/account/2fa/disable", { method: "POST", body: { password } })
      setPassword("")
      setTurningOff(false)
      toast("Two-step sign-in is off")
      router.refresh()
    })
  }

  const alert = problem && <p role="alert" className="text-status-err">{problem}</p>
  const shown = codes && (
    <ShownOnce
      title="Keep these backup codes"
      text={"Each one signs you in once without your phone. They aren't shown again, so store them somewhere safe."}
      value={codes.join("\n")}
      what="Backup codes"
      onDone={() => (setCodes(null), toast("Two-step sign-in is on"), router.refresh())}
    />
  )

  if (status.enabled) {
    return (
      <div className="grid max-w-[560px] gap-[18px]">
        <p>
          <span className="font-medium">On.</span>{" "}
          {status.backup_codes_remaining === 1 ? "1 backup code left." : `${status.backup_codes_remaining} backup codes left.`}
        </p>
        {turningOff ? (
          <form noValidate onSubmit={turnOff} className="grid gap-[18px]">
            <div className="grid gap-1.5">
              <label htmlFor={`${id}-password`} className="font-medium">Your password</label>
              <Input id={`${id}-password`} type="password" autoComplete="current-password" value={password}
                onChange={(event) => setPassword(event.target.value)} />
            </div>
            {alert}
            <div className="flex gap-2.5">
              <Button type="submit" variant="danger" disabled={busy || !password}>Turn off two-step sign-in</Button>
              <Button type="button" onClick={() => (setTurningOff(false), setProblem(null))}>Keep it on</Button>
            </div>
          </form>
        ) : (
          <div><Button onClick={() => setTurningOff(true)}>Turn off</Button></div>
        )}
        {shown}
      </div>
    )
  }

  if (setup) {
    return (
      <form noValidate onSubmit={confirm} className="grid max-w-[560px] gap-[18px]">
        <ol className="grid list-decimal gap-3 pl-5">
          <li>
            In your authenticator app, add an account with this key, or{" "}
            <a href={setup.otpauth_uri} className="underline underline-offset-2">open it in the app</a> on this device.
            <div className="mt-2 flex items-center gap-2 rounded-lg border border-border px-3 py-2">
              <code className="min-w-0 flex-1 font-mono text-[13px] tracking-wider wrap-anywhere">{setup.secret}</code>
              <CopyButton text={setup.secret} what="Key" />
            </div>
          </li>
          <li>
            <label htmlFor={`${id}-code`} className="block">Type the 6 digits the app shows.</label>
            <Input id={`${id}-code`} inputMode="numeric" autoComplete="one-time-code" className="mt-2 max-w-[200px]"
              value={code} onChange={(event) => setCode(event.target.value)} />
          </li>
        </ol>
        {alert}
        <div className="flex gap-2.5">
          <Button type="submit" variant="primary" disabled={busy || !code.trim()}>Turn on</Button>
          <Button type="button" onClick={() => (setSetup(null), setProblem(null))}>Cancel</Button>
        </div>
      </form>
    )
  }

  return (
    <div className="grid max-w-[560px] gap-[18px]">
      <p><span className="font-medium">Off.</span> Anyone with your password can sign in.</p>
      {alert}
      <div><Button variant="primary" onClick={start} disabled={busy}>Set up two-step sign-in</Button></div>
      {shown}
    </div>
  )
}
