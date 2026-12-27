import { screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { beforeEach, expect, it, vi } from "vitest"

import { openAdmin, setStage, stage } from "@/test/admin"
import { router } from "@/test/navigation"

vi.mock("next/navigation", async () => (await import("@/test/navigation")).mock)
const client = vi.hoisted(() => vi.fn())
const server = vi.hoisted(() => vi.fn())
vi.mock("@/lib/api-client", async (original) => ({ ...(await original<object>()), api: client }))
vi.mock("@/lib/api-server", async (original) => ({ ...(await original<object>()), api: server }))

beforeEach(() => {
  vi.clearAllMocks()
  setStage(client, server)
})

const setup = () => stage.store.panelMail.setup

it("shows what is set up and never a password", async () => {
  await openAdmin("email")
  expect(screen.getByRole("heading", { level: 2, name: "Email" })).toBeInTheDocument()
  expect(screen.getByLabelText("Server")).toHaveValue("smtp.northlight.example")
  expect(screen.getByLabelText("Port")).toHaveValue(587)
  expect(screen.getByLabelText("Security")).toHaveValue("starttls")
  expect(screen.getByLabelText("From address")).toHaveValue("no-reply@northlight.example")
  expect(screen.getByLabelText("Password")).toHaveValue("")
  expect(screen.getByLabelText("Password")).toHaveAttribute("type", "password")
  expect(screen.getByText("A password is kept. Type a new one to change it.")).toBeInTheDocument()
  expect(screen.getByRole("switch", { name: "Send email" })).toBeChecked()
  expect(screen.queryByRole("alert")).not.toBeInTheDocument()
})

it("saves without a password when none was typed", async () => {
  await openAdmin("email")
  await userEvent.clear(screen.getByLabelText("From name"))
  await userEvent.type(screen.getByLabelText("From name"), "Northlight")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(client).toHaveBeenLastCalledWith("/admin/mail", {
    method: "PUT",
    body: {
      host: "smtp.northlight.example", port: 587, security: "starttls", username: "no-reply@northlight.example", password: "",
      from_address: "no-reply@northlight.example", from_name: "Northlight", reply_to: "", enabled: true,
    },
  })
  expect(await screen.findByText("Saved")).toBeInTheDocument()
  expect(setup().from_name).toBe("Northlight")
})

it("sends a new password once, and forgets it", async () => {
  await openAdmin("email")
  await userEvent.type(screen.getByLabelText("Password"), "a-new-smtp-password")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  await waitFor(() => expect(router.refresh).toHaveBeenCalled())
  expect(client.mock.lastCall?.[1].body.password).toBe("a-new-smtp-password")
  expect(screen.getByLabelText("Password")).toHaveValue("")
})

it("moves the port along with the security, unless another was typed", async () => {
  await openAdmin("email")
  await userEvent.selectOptions(screen.getByLabelText("Security"), "tls")
  expect(screen.getByLabelText("Port")).toHaveValue(465)
  await userEvent.clear(screen.getByLabelText("Port"))
  await userEvent.type(screen.getByLabelText("Port"), "2525")
  await userEvent.selectOptions(screen.getByLabelText("Security"), "starttls")
  expect(screen.getByLabelText("Port")).toHaveValue(2525)
})

it("says why it wasn't saved", async () => {
  await openAdmin("email")
  await userEvent.selectOptions(screen.getByLabelText("Security"), "none")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Without encryption the panel sends only to a server on this machine.")
  expect(router.refresh).not.toHaveBeenCalled()
})

it("says where a test message went", async () => {
  await openAdmin("email")
  await userEvent.click(screen.getByRole("button", { name: "Send a test message" }))
  expect(client).toHaveBeenLastCalledWith("/admin/mail/test", { method: "POST" })
  expect(await screen.findByText("Sent to sam@northlight.example")).toBeInTheDocument()
})

it("says what the server said when a test fails", async () => {
  stage.answer = (path, body) => (path === "/admin/mail/test" ? { sent: false, answer: "535 authentication failed" } : body)
  await openAdmin("email")
  await userEvent.click(screen.getByRole("button", { name: "Send a test message" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("The test message wasn't sent: 535 authentication failed")
})

it("says that the password must be typed again", async () => {
  setup().password_readable = false
  setup().ready = false
  await openAdmin("email")
  expect(screen.getByRole("alert")).toHaveTextContent("The password can't be read any more. Type it again.")
  expect(screen.queryByText("A password is kept. Type a new one to change it.")).not.toBeInTheDocument()
})

it("says what links need", async () => {
  setup().console_url = ""
  setup().ready = false
  await openAdmin("email")
  expect(screen.getByText("Set CONSOLE_URL on the server. Without it, messages with a link aren't sent.")).toBeInTheDocument()
})

it("lists the last messages with the error of a failed one", async () => {
  await openAdmin("email")
  const rows = within(screen.getByRole("table", { name: "Last messages" })).getAllByRole("row").slice(1)
  expect(rows).toHaveLength(4)
  expect(within(rows[0]).getByText("kim@northlight.example")).toBeInTheDocument()
  expect(within(rows[0]).getByText("Invitation")).toBeInTheDocument()
  expect(within(rows[0]).getByText("Sent")).toBeInTheDocument()
  const failed = rows.find((row) => within(row).queryByText("Not sent"))!
  expect(within(failed).getByText("The server said: 550 5.1.1 No such user here")).toBeInTheDocument()
  const waiting = rows.find((row) => within(row).queryByText("Waits, tried once"))!
  expect(within(waiting).getByText("Password changed")).toBeInTheDocument()
})

it("says so when nothing was sent yet", async () => {
  stage.store.panelMail.messages = []
  await openAdmin("email")
  expect(screen.getByText("Nothing was sent yet.")).toBeInTheDocument()
  expect(screen.queryByRole("table", { name: "Last messages" })).not.toBeInTheDocument()
})

it("is for platform admins only", async () => {
  stage.role = "owner"
  await openAdmin("email")
  expect(screen.queryByLabelText("Server")).not.toBeInTheDocument()
  expect(server).not.toHaveBeenCalledWith("/admin/mail")
})

it("tests only what is saved", async () => {
  await openAdmin("email")
  const test = screen.getByRole("button", { name: "Send a test message" })
  expect(test).toBeEnabled()
  await userEvent.type(screen.getByLabelText("Password"), "x")
  expect(test).toBeDisabled()
  expect(screen.getByText("Save first, then test.")).toBeInTheDocument()
  await userEvent.clear(screen.getByLabelText("Password"))
  expect(test).toBeEnabled()
  await userEvent.type(screen.getByLabelText("From name"), "!")
  expect(test).toBeDisabled()
})

it("asks for the password again for another server", async () => {
  await openAdmin("email")
  await userEvent.clear(screen.getByLabelText("Server"))
  await userEvent.type(screen.getByLabelText("Server"), "smtp.elsewhere.example")
  await userEvent.click(screen.getByRole("button", { name: "Save" }))
  expect(await screen.findByRole("alert")).toHaveTextContent("Type the password again for another server.")
  expect(setup().host).toBe("smtp.northlight.example")
})
