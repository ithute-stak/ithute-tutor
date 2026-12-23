"use client"

import { useRef, type ReactNode } from "react"
import { DialogHeroHeader } from "@/components/customUI/dialogHeader"
import { DialogContent } from "@/components/ui/dialog"
import { cn } from "@/lib/utils"

type Props = {
    title: string
    description?: string
    children: ReactNode
    className?: string
    bodyClassName?: string
    preventOutsideDismiss?: boolean
}

// Android Chrome can shrink and pan the visual viewport without resizing
// the layout viewport. Subscribe only while the dialog body is mounted.
function trackKeyboard(body: HTMLDivElement | null) {
    const viewport = window.visualViewport
    const dialog = body?.closest<HTMLElement>('[data-branded="true"]')
    if (!viewport || !body || !dialog) return

    let frame = 0
    const update = () => {
        cancelAnimationFrame(frame)
        frame = requestAnimationFrame(() => {
            // Leave pinch zoom and ordinary full-screen positioning to the browser.
            const reduced = viewport.scale === 1 && viewport.height < window.innerHeight - 1
            dialog.toggleAttribute("data-keyboard", reduced)
            if (!reduced) {
                dialog.style.removeProperty("--visible-height")
                dialog.style.removeProperty("--visible-center")
                return
            }
            dialog.style.setProperty("--visible-height", viewport.height + "px")
            dialog.style.setProperty("--visible-center", viewport.offsetTop + viewport.height / 2 + "px")

            const active = document.activeElement
            if (!active || !body.contains(active)) return
            const field = active.getBoundingClientRect()
            const area = body.getBoundingClientRect()
            if (field.top < area.top || field.height > area.height) {
                body.scrollTop += field.top - area.top - 8
            } else if (field.bottom > area.bottom) {
                body.scrollTop += field.bottom - area.bottom + 8
            }
        })
    }
    update()
    viewport.addEventListener("resize", update)
    viewport.addEventListener("scroll", update)
    body.addEventListener("focusin", update)
    return () => {
        cancelAnimationFrame(frame)
        viewport.removeEventListener("resize", update)
        viewport.removeEventListener("scroll", update)
        body.removeEventListener("focusin", update)
    }
}

// Keep the caller's Dialog root, trigger and form state, including nested dialogs.
export function CustomDialogContent({title,description,children,className,bodyClassName,preventOutsideDismiss}:Props) {
    const heading = useRef<HTMLHeadingElement>(null)
    return (
        <DialogContent
            data-branded="true"
            {...(!description && {"aria-describedby":undefined})}
            className={cn("grid-rows-[auto_minmax(0,1fr)] gap-0 overflow-hidden! rounded-[1.5rem] border border-white/15 bg-card p-0 text-card-foreground shadow-2xl sm:max-w-3xl",className)}
            onInteractOutside={event => {
                if (preventOutsideDismiss) event.preventDefault()
            }}
            onOpenAutoFocus={event => {
                if (heading.current && window.matchMedia("(pointer: coarse)").matches) {
                    event.preventDefault()
                    heading.current.focus({preventScroll:true})
                }
            }}
        >
            <DialogHeroHeader title={title} description={description} heading={heading} />
            <div ref={trackKeyboard} data-slot="dialog-body" className={cn("min-h-0 min-w-0 overflow-y-auto overscroll-contain p-4 sm:p-6 [&_input]:min-h-11 [&_button:not([role=switch])]:min-h-11",bodyClassName)}>
                {children}
            </div>
        </DialogContent>
    )
}
