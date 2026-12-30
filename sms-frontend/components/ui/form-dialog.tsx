"use client"

import { useCallback, useState, type ReactNode } from "react"
import { createPortal } from "react-dom"
import { Button } from "@/components/ui/button"
import { Dialog, DialogTrigger } from "@/components/ui/dialog"
import { CustomDialogContent } from "@/components/ui/custom-dialog"

type Props = {
  title: string
  children: ReactNode
  trigger?: ReactNode
  feedback?: ReactNode
  busy?: boolean
  defaultOpen?: boolean
  onDismiss?: () => void
}

export function FormDialog({title, children, trigger, feedback, busy, defaultOpen, onDismiss}: Props) {
  const [open, setOpen] = useState(Boolean(defaultOpen || onDismiss))
  // Keep uncontrolled fields and file selections in a detached node between visits.
  // Radix can still unmount the overlay, scroll lock and focus trap on every close.
  const [host, setHost] = useState<HTMLDivElement | null>(null)
  const attach = useCallback((slot: HTMLDivElement | null) => {
    if (!slot) return
    if (host) slot.appendChild(host)
    else setHost(document.createElement("div"))
  }, [host])

  const editor = <fieldset disabled={busy} className="min-w-0 space-y-4">
    {children}
    {/* Establish the live region before the first response arrives. */}
    {feedback !== undefined && <div role="status" aria-atomic="true"
      className={feedback ? "rounded-lg bg-secondary p-3" : "sr-only"}>{feedback}</div>}
  </fieldset>
  return <Dialog open={open} onOpenChange={next => {
    if (!next && onDismiss) onDismiss()
    else setOpen(next)
  }}>
    {!onDismiss && <DialogTrigger asChild>
      <Button type="button" className="min-w-0 max-w-full">{trigger ?? title}</Button>
    </DialogTrigger>}
    <CustomDialogContent title={title} bodyClassName="form-workspace" preventOutsideDismiss>
      {onDismiss ? editor : <div ref={attach}/>}
    </CustomDialogContent>
    {!onDismiss && host && createPortal(editor,host)}
  </Dialog>
}
