import { ShownOnce } from "@/components/ui/shown-once"
import type { OwnerLink } from "@/contract/accounts"

/** The link that makes its reader an owner. The backend doesn't know this console's address, so it is put in front here. */
export function OwnerLinkShown({ link, onDone }: { link: OwnerLink; onDone: () => void }) {
  return (
    <ShownOnce
      title={link.emailed ? `An invitation is on its way to ${link.email}` : `Send this link to ${link.email}`}
      what="Link" value={`${window.location.origin}${link.accept_url}`} onDone={onDone}
      text={`${link.emailed ? "You can also send this link yourself. " : ""}It works once, for 14 days, and isn't shown again. If it's lost, make a new one on the account's page.`}
    />
  )
}
