import { ConfirmDialog } from "@/components/ui/confirm-dialog"
import type { Service } from "@/contract/projects"

/** Asks before a service is stopped, with who notices it. */
export function StopQuestion({ service: { name, kind, origin }, onStop, onClose }: {
  service: Service
  onStop: () => void
  onClose: () => void
}) {
  const noticed = kind === "database"
    ? "Apps that use it stop working until it is started again."
    : "Nobody can open it until it is started again."
  return (
    <ConfirmDialog
      open
      title={`Stop ${name}?`}
      text={origin === "git" ? `${noticed} The next deployment or rollback starts it too.` : noticed}
      confirm="Stop"
      danger
      onConfirm={() => { onClose(); onStop() }}
      onClose={onClose}
    />
  )
}
