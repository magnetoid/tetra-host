import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import AccountPage from "@/app/(console)/account/page"
import AccountSectionPage from "@/app/(console)/account/[section]/page"
import SettingsPage from "@/app/(console)/settings/[section]/page"
import { Toaster } from "@/components/ui/toaster"
import type { ApiKey, Me, TwoFactor, Webhook } from "@/contract/account"
import { api as backend, resetSampleStore } from "@/lib/api-server"
import { SAMPLE_CODE } from "@/sample/account"
import { router } from "@/test/navigation"
import { renderServer } from "@/test/render-server"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const api = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api }))

const small = vi.hoisted(() => vi.fn())
vi.mock("@/lib/small-picture", () => ({ smallPicture: small }))
const PHOTO = "data:image/jpeg;base64,/9j/4AAQ"

beforeEach(() => {
  vi.stubEnv("TETRA_SAMPLE_DATA", "1")
  vi.clearAllMocks()
  resetSampleStore()
  api.mockImplementation(backend)
})
afterEach(() => vi.unstubAllEnvs())

const open = async (section: string) =>
  renderServer(<>{await AccountSectionPage({ params: Promise.resolve({ section }) })}<Toaster /></>)

const part = (name: string) => within(screen.getByRole("region", { name }))

it("leads to the profile", async () => {
  await expect(AccountPage()).rejects.toThrow(/REDIRECT|\/account\/profile/)
})

describe("Profile", () => {
  it("needs no list beside it when it is the only page", async () => {
    await backend("/plugins/mcp", { method: "PUT", body: { enabled: false } })
    await open("profile")
    expect(screen.getByRole("heading", { name: "Your profile", level: 1 })).toBeInTheDocument()
    expect(screen.queryByRole("navigation", { name: "Your account" })).not.toBeInTheDocument()
  })

  it("has everything about the person on one page", async () => {
    await open("profile")
    expect(screen.getByRole("heading", { name: "Your account", level: 1 })).toBeInTheDocument()
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent)).toEqual([
      "Your details", "Password", "Two-step sign-in", "API keys",
    ])
    expect(part("Your details").getByText("Northlight Studio")).toBeInTheDocument()
    expect(part("Your details").getByText("Platform staff")).toBeInTheDocument()
    expect(part("Your details").getByText(/^Last sign-in/)).toBeInTheDocument()
  })

  it("changes the name without asking for the password", async () => {
    await open("profile")
    const name = part("Your details").getByLabelText("Name")
    expect(screen.getByRole("button", { name: "Save changes" })).toBeDisabled()
    await userEvent.clear(name)
    await userEvent.type(name, "Sam Rivera")
    expect(screen.queryByLabelText("Your current password")).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Save changes" }))
    expect(api).toHaveBeenCalledWith("/account", { method: "PATCH", body: { full_name: "Sam Rivera", email: "sam@northlight.example" } })
    await waitFor(async () => expect((await backend<Me>("/auth/me")).full_name).toBe("Sam Rivera"))
    expect(router.refresh).toHaveBeenCalled()
  })

  it("asks for the password before changing the email", async () => {
    await open("profile")
    const email = screen.getByLabelText("Email")
    await userEvent.clear(email)
    await userEvent.type(email, "sam@new.example")
    const save = screen.getByRole("button", { name: "Save changes" })
    expect(save).toBeDisabled()
    await userEvent.type(screen.getByLabelText("Your current password"), "wrong")
    await userEvent.click(save)
    expect(await screen.findByRole("alert")).toHaveTextContent("Current password is incorrect.")
    expect((await backend<Me>("/auth/me")).email).toBe("sam@northlight.example")
    await userEvent.clear(screen.getByLabelText("Your current password"))
    await userEvent.type(screen.getByLabelText("Your current password"), "sample-password")
    await userEvent.click(save)
    await screen.findByText("Changes saved")
    expect((await backend<Me>("/auth/me")).email).toBe("sam@new.example")
    expect(screen.queryByLabelText("Your current password")).not.toBeInTheDocument()
  })

  it("sets a photo, made small first, and removes it", async () => {
    small.mockResolvedValue(PHOTO)
    await open("profile")
    const file = new File(["x"], "me.heic", { type: "image/heic" })
    await userEvent.upload(screen.getByLabelText("Choose a photo"), file, { applyAccept: false })
    await screen.findByText("Photo changed")
    expect(small).toHaveBeenCalledWith(file)
    expect((await backend<Me>("/auth/me")).photo).toBe(PHOTO)
    await userEvent.click(screen.getByRole("button", { name: "Remove photo" }))
    await screen.findByText("Photo removed")
    expect((await backend<Me>("/auth/me")).photo).toBe("")
  })

  it("says so when a file isn't a picture", async () => {
    small.mockRejectedValue(new Error("no"))
    await open("profile")
    await userEvent.upload(screen.getByLabelText("Choose a photo"), new File(["x"], "a.txt"), { applyAccept: false })
    expect(await screen.findByRole("alert")).toHaveTextContent("That file can't be read as a picture.")
    expect(api).not.toHaveBeenCalled()
  })
})

describe("Security", () => {
  it("changes the password, and says when the two don't match", async () => {
    await open("profile")
    expect(screen.getByText(/signs you out on every other device/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText("Current password"), "sample-password")
    await userEvent.type(screen.getByLabelText("New password"), "a-new-long-password")
    await userEvent.type(screen.getByLabelText("New password again"), "a-new-long-passwor")
    await userEvent.click(screen.getByRole("button", { name: "Change password" }))
    expect(screen.getByRole("alert")).toHaveTextContent("The new passwords are different.")
    expect(api).not.toHaveBeenCalled()
    await userEvent.type(screen.getByLabelText("New password again"), "d")
    await userEvent.click(screen.getByRole("button", { name: "Change password" }))
    await screen.findByText("Password changed")
    expect(screen.getByLabelText("Current password")).toHaveValue("")
  })

  it("turns two-step sign-in on with a code, and shows the backup codes once", async () => {
    await open("profile")
    await userEvent.click(screen.getByRole("button", { name: "Set up two-step sign-in" }))
    expect(await screen.findByText("JBSWY3DPEHPK3PXP")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "open it in the app" })).toHaveAttribute("href", expect.stringMatching(/^otpauth:\/\/totp\//))
    await userEvent.type(screen.getByLabelText("Type the 6 digits the app shows."), "000000")
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("That code is incorrect.")
    await userEvent.clear(screen.getByLabelText("Type the 6 digits the app shows."))
    await userEvent.type(screen.getByLabelText("Type the 6 digits the app shows."), SAMPLE_CODE)
    await userEvent.click(screen.getByRole("button", { name: "Turn on" }))
    const codes = await screen.findByRole("alertdialog", { name: "Keep these backup codes" })
    expect(within(codes).getByText(/sample-01/)).toBeInTheDocument()
    await userEvent.click(within(codes).getByRole("button", { name: "Done" }))
    expect(router.refresh).toHaveBeenCalled()
    expect(await backend<TwoFactor>("/account/2fa")).toEqual({ enabled: true, backup_codes_remaining: 10 })
  })

  it("turns it off with the password", async () => {
    await backend("/account/2fa/setup", { method: "POST" })
    await backend("/account/2fa/enable", { method: "POST", body: { code: SAMPLE_CODE } })
    await open("profile")
    expect(screen.getByText("10 backup codes left.")).toBeInTheDocument()
    await userEvent.click(screen.getByRole("button", { name: "Turn off" }))
    await userEvent.type(screen.getByLabelText("Your password"), "sample-password")
    await userEvent.click(screen.getByRole("button", { name: "Turn off two-step sign-in" }))
    await screen.findByText("Two-step sign-in is off")
    expect((await backend<TwoFactor>("/account/2fa")).enabled).toBe(false)
  })
})

describe("API keys", () => {
  it("makes a key that only looks, shows it once, and revokes one", async () => {
    await open("profile")
    const list = within(screen.getByRole("list", { name: "Your API keys" }))
    expect(list.getAllByRole("listitem")).toHaveLength(2)
    await userEvent.type(part("API keys").getByLabelText("Name"), "Status page")
    await userEvent.selectOptions(screen.getByLabelText("Expires"), "90 days")
    await userEvent.click(screen.getByLabelText(/Only looks/))
    await userEvent.click(screen.getByRole("button", { name: "Make key" }))
    expect(api).toHaveBeenCalledWith("/account/tokens", { method: "POST", body: { name: "Status page", read_only: true, expires_in_days: 90 } })
    const shown = await screen.findByRole("alertdialog", { name: "Your key Status page" })
    expect(within(shown).getByText(/_sample-secret$/)).toBeInTheDocument()

    await userEvent.click(within(shown).getByRole("button", { name: "Done" }))
    await userEvent.click(screen.getByRole("button", { name: "Revoke Deploys from CI" }))
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Revoke Deploys from CI?" })).getByRole("button", { name: "Revoke" }))
    await screen.findByText("Deploys from CI is revoked.")
    expect((await backend<ApiKey[]>("/account/tokens")).map((k) => k.name)).toEqual(["Status page", "Status board"])
  })
})

describe("Notifications", () => {
  it("adds a webhook for failed deployments, tests it, and deletes one", async () => {
    await renderServer(<>{await SettingsPage({ params: Promise.resolve({ section: "notifications" }) })}<Toaster /></>)
    expect(screen.getByText(/^A deployment failed, A site went down, A site came back\. Last sent .+, answered 200\.$/)).toBeInTheDocument()
    await userEvent.type(screen.getByLabelText("Address"), "https://hooks.example.com/ops")
    await userEvent.click(screen.getByLabelText("A deployment went live"))
    await userEvent.click(screen.getByRole("button", { name: "Add webhook" }))
    expect(api).toHaveBeenCalledWith("/account/notifications", {
      method: "POST", body: { name: "https://hooks.example.com/ops", url: "https://hooks.example.com/ops", events: "deploy.failed,app.down,app.up,backup.failed,backup.copy_late,security.attacks,security.unwatched" },
    })
    const secret = await screen.findByRole("alertdialog", { name: /signing secret/ })
    await userEvent.click(within(secret).getByRole("button", { name: "Done" }))

    await userEvent.click(screen.getByRole("button", { name: "Send a test to Team chat" }))
    await screen.findByText("Team chat answered 200.")
    await userEvent.click(screen.getByRole("button", { name: "Delete Team chat" }))
    await userEvent.click(within(await screen.findByRole("alertdialog", { name: "Delete Team chat?" })).getByRole("button", { name: "Delete" }))
    await screen.findByText("Team chat is deleted.")
    expect((await backend<Webhook[]>("/account/notifications")).map((w) => w.url)).toEqual(["https://hooks.example.com/ops"])
  })
})
