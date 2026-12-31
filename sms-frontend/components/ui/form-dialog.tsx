"use client"

import { useCallback, useState, type ReactNode, type Ref } from "react"
import { createPortal } from "react-dom"
import { Button } from "@/components/ui/button"
import { Dialog, DialogTrigger } from "@/components/ui/dialog"
import { CustomDialogContent } from "@/components/ui/custom-dialog"

type Props = {
  title: string
  children: ReactNode
  trigger?: ReactNode
  feedback?: ReactNode
  feedbackRef?: Ref<HTMLDivElement>
  busy?: boolean
  defaultOpen?: boolean
  onDismiss?: () => void
}

export function FormDialog({title, children, trigger, feedback, feedbackRef, busy, defaultOpen, onDismiss}: Props) {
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
    {feedback !== undefined && <div role="status" aria-live="polite" aria-atomic="true"
      ref={feedbackRef} tabIndex={feedbackRef ? -1 : undefined}
      aria-label={feedbackRef && typeof feedback === "string" && feedback ? feedback : undefined}
      className={feedback ? "rounded-lg bg-secondary p-3 focus-visible:ring-2 focus-visible:ring-ring" : "sr-only"}>{feedback}</div>}
  </fieldset>
  return <Dialog open={open} onOpenChange={next => {
    if (!next && onDismiss) onDismiss()
    else setOpen(next)
  }}>
    {/* The portal has no target while closed. Let Radix supply the
        generated relationship only while the dialog is mounted. */}
    {!onDismiss && <DialogTrigger asChild {...(!open && {"aria-controls":undefined})}>
      <Button type="button" className="min-w-0 max-w-full">{trigger ?? title}</Button>
    </DialogTrigger>}
    <CustomDialogContent title={title} bodyClassName="form-workspace" preventOutsideDismiss>
      {onDismiss ? editor : <div ref={attach}/>}
    </CustomDialogContent>
    {!onDismiss && host && createPortal(editor,host)}
  </Dialog>
}
